// hip-burn：AMD GPU（HIP/ROCm）计算烤机核 —— gpu-burn 的 A 卡对位。
// 用法: hip-burn [-t 秒] [-i HIP设备号] [-n 矩阵边长(默认8192)] [-m sgemm|wmma]
//   sgemm（默认）: fp32 分块矩阵乘；hgemm: fp16（rocBLAS→Tensile MFMA 矩阵核心）满功率档。
//   MI210 实测 fp32 sgemm 顶不满功耗墙（254W/300W cap），hgemm 118 TFLOPS 可顶到 299W（wmma 为别名）。
//   hgemm 走 rocblas_hgemm（fp16 入/出，内部 fp32 累加）。ROCm 7 起 rocBLAS 枚举换代：
//   operation none=111/transpose=112（传旧值 1/2 会 invalid_value——真机踩过）。
//   输入 aint/64、bint/64：half 精确表示，落盘 half 舍入 ≤1 ulp，仍可精确校验。
// 行为: 无限重算 C=A*B，启动时与 CPU 精确参考核对，运行中每轮抽查 128×128 角块，
//       结果不符立即报错退出(exit 2)。wmma 输入取小整数，fp32 累加全程精确可核。
// 编译: hipcc -O3 hip_burn.cu -o hip-burn   （工具箱烤机页首用自动编译）
#include <hip/hip_runtime.h>
#include <hip/hip_fp16.h>
#include <dlfcn.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <vector>
#include <chrono>

#define TILE 32
#define WB   64             // hgemm 模式边长对齐
#define CHK  128            // 抽查角块边长

#define HIPCHK(x) do { hipError_t e = (x); if (e != hipSuccess) { \
    fprintf(stderr, "hip error %s @%d\n", hipGetErrorString(e), __LINE__); exit(1);} } while (0)

__global__ void sgemm(const float* __restrict__ A, const float* __restrict__ B,
                      float* __restrict__ C, int n) {
    int bx = blockIdx.x * TILE, by = blockIdx.y * TILE;
    __shared__ float sA[TILE][TILE], sB[TILE][TILE];
    int tx = threadIdx.x, ty = threadIdx.y;
    float acc = 0.f;
    for (int t = 0; t < n; t += TILE) {
        // 经典分块写法：A 取列方向（t+tx 是列），B 取行方向（t+ty 是行）。
        // B 若误用 t+tx，sB[i][tx] 与 i 无关，每个 B 项被乘 TILE 次——数值必错（真机踩过）。
        sA[ty][tx] = A[(size_t)(by + ty) * n + (t + tx)];
        sB[ty][tx] = B[(size_t)(t + ty) * n + (bx + tx)];
        __syncthreads();
#pragma unroll
        for (int i = 0; i < TILE; i++) acc = fmaf(sA[ty][i], sB[i][tx], acc);
        __syncthreads();
    }
    C[(size_t)(by + ty) * n + (bx + tx)] = acc;
}


// ---- HGEMM 满功率档：fp16 入 / fp32 累加，经 rocBLAS GemmEx（Tensile 自动选 MFMA 矩阵核心）----
// 新 ROCm（core-10 系）已删 hip_wmma.h，dlopen 调 rocBLAS 不依赖 dev 头包，最可靠。
// 行主序 C=A·B 化列主序恒等式：C^T = B^T·A^T —— 传 Bt 转置缓冲 opA=T、Ah 缓冲 opB=N，
// D_cm 即行主序 C。输入小整数保证 half 精确 + fp32 累加全程无舍入，能精确校验。
#include <dlfcn.h>
typedef void* rhandle;
typedef int (*rcreate_t)(rhandle*);
typedef int (*rhgemm_t)(rhandle, int ta, int tb, int m, int n, int k, const __half* alpha,
                        const __half* A, int lda, const __half* B, int ldb,
                        const __half* beta, __half* C, int ldc);
struct Rocblas { rcreate_t create = nullptr; rhgemm_t gemm = nullptr; rhandle h = nullptr; };
static Rocblas g_rb;
static bool rb_load(const char** why) {
    void* lib = dlopen("librocblas.so.5", RTLD_NOW | RTLD_GLOBAL);
    if (!lib) lib = dlopen("librocblas.so", RTLD_NOW | RTLD_GLOBAL);
    if (!lib) { *why = "载不动 librocblas.so（装 rocBLAS：sudo apt install -y rocblas）"; return false; }
    g_rb.create = (rcreate_t)dlsym(lib, "rocblas_create_handle");
    g_rb.gemm = (rhgemm_t)dlsym(lib, "rocblas_hgemm");
    if (!g_rb.create || !g_rb.gemm) { *why = "rocBLAS 缺 rocblas_hgemm 符号"; return false; }
    if (g_rb.create(&g_rb.h) != 0 || !g_rb.h) { *why = "rocBLAS handle 创建失败"; return false; }
    return true;
}

static int aint(size_t i, size_t j) { return (int)((i * 3 + j * 5) % 17) - 8; }   // wmma 输入
static int bint(size_t i, size_t j) { return (int)((i * 7 + j * 11) % 13) - 6; }  // wmma 输入

static float val(size_t i, size_t j, size_t n) {   // A 的元素（确定性输入）
    // 注意：% 在 size_t 上做，-125 必须先转有符号，否则无符号回环出 1e19 级垃圾
    int m = (int)((i * 7 + j * 13) % 251) - 125;
    return (float)m / 125.0f + 0.001f * (float)((i * n + j) % 97) / 97.0f;
}

static float val2(size_t i, size_t j, size_t n) {  // B 的元素（与 A 不同，能抓住行列转置错位）
    int m = (int)((i * 11 + j * 29) % 241) - 120;
    return (float)m / 120.0f + 0.002f * (float)((i * 13 + j * 7) % 89) / 89.0f;
}

int main(int argc, char** argv) {
    setvbuf(stdout, nullptr, _IOLBF, 0);
    int secs = 300, dev = 0, n = 8192;
    const char* mode = "sgemm";
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-t") && i + 1 < argc) secs = atoi(argv[++i]);
        else if (!strcmp(argv[i], "-i") && i + 1 < argc) dev = atoi(argv[++i]);
        else if (!strcmp(argv[i], "-n") && i + 1 < argc) n = atoi(argv[++i]);
        else if (!strcmp(argv[i], "-m") && i + 1 < argc) mode = argv[++i];
    }
    bool isw = !strcmp(mode, "hgemm") || !strcmp(mode, "wmma");   // wmma=旧别名
    n = isw ? (n / WB) * WB : (n / TILE) * TILE;
    if (n <= 0) n = isw ? WB : TILE;
    int ndev = 0;
    HIPCHK(hipGetDeviceCount(&ndev));
    if (ndev <= 0) { fprintf(stderr, "no HIP device\n"); return 1; }
    HIPCHK(hipSetDevice(dev));
    hipDeviceProp_t prop{};
    HIPCHK(hipGetDeviceProperties(&prop, dev));
    size_t bytes = (size_t)n * n * sizeof(float);
    printf("hip-burn: device %d = %s (%d SMs), n=%d, mode=%s, %ds\n",
           dev, prop.name, prop.multiProcessorCount, n, isw ? "hgemm" : "sgemm", secs);

    (void)bytes;
    size_t hb = (size_t)n * n * sizeof(__half);
    float *C = nullptr, *Af = nullptr, *Bf = nullptr;
    __half *Ah = nullptr, *Bth = nullptr, *Ch = nullptr;
    if (isw) HIPCHK(hipMalloc(&Ch, hb)); else HIPCHK(hipMalloc(&C, bytes));
    static const __half H1 = __float2half_rn(1.f), H0 = __float2half_rn(0.f);
    auto launch = [&]() -> int {                 // 返回非 0 = 本次启动失败
        if (isw) {
            // opA=T(112) opB=N(111)：D_cm = Btᵀ·Aᵀ = (A·B)ᵀ → 行主序即 C（探针实测对号）
            return g_rb.gemm(g_rb.h, 112, 111, n, n, n, &H1, Bth, n, Ah, n, &H0, Ch, n);
        }
        dim3 blk(TILE, TILE), grd(n / TILE, n / TILE);
        sgemm<<<grd, blk>>>(Af, Bf, C, n);
        return 0;
    };
    {
        std::vector<float> hA(bytes / 4), hB(bytes / 4);
        std::vector<__half> hAh(hb / 2), hBth(hb / 2);
        for (size_t i = 0; i < (size_t)n * n; i++) {
            if (isw) {
                // i 视作 (k=i/n, c=i%n)：A 直接存；B 以转置存 Bt[c][k]
                hAh[i] = __float2half_rn((float)aint(i / n, i % n) / 64.f);
                hBth[(size_t)(i % n) * n + i / n] = __float2half_rn((float)bint(i / n, i % n) / 64.f);
            } else {
                hA[i] = val(i / n, i % n, n); hB[i] = val2(i / n, i % n, n);
            }
        }
        if (isw) {
            HIPCHK(hipMalloc(&Ah, hb)); HIPCHK(hipMalloc(&Bth, hb));
            HIPCHK(hipMemcpy(Ah, hAh.data(), hb, hipMemcpyHostToDevice));
            HIPCHK(hipMemcpy(Bth, hBth.data(), hb, hipMemcpyHostToDevice));
        } else {
            HIPCHK(hipMalloc(&Af, bytes)); HIPCHK(hipMalloc(&Bf, bytes));
            HIPCHK(hipMemcpy(Af, hA.data(), bytes, hipMemcpyHostToDevice));
            HIPCHK(hipMemcpy(Bf, hB.data(), bytes, hipMemcpyHostToDevice));
        }
    }

    // ---- 抽查角块的 CPU 精确参考（fp64 累加；容差按 fp32 长累加放宽）----
    const int chk = n < CHK ? n : CHK;   // 小矩阵时抽查块收缩，防 memcpy2D 越界
    std::vector<double> ref((size_t)chk * chk, 0.0);
    for (int r = 0; r < chk; r++)
        for (int c = 0; c < chk; c++) {
            double s = 0.0;
            if (isw) { long long q = 0; for (int k = 0; k < n; k++) q += (long long)aint((size_t)r, (size_t)k) * bint((size_t)k, (size_t)c); s = (double)q / 4096.0; }
            else     { for (int k = 0; k < n; k++) s += (double)val(r, k, n) * (double)val2(k, c, n); }
            ref[(size_t)r * chk + c] = s;
        }
    std::vector<float> hC((size_t)chk * chk);
    const double tol = isw ? 0.07 : 0.02 * (double)n / 8192.0;   // hgemm 落盘 half：≤1 ulp（|C|≤96 时 ulp=0.0625）

    auto check = [&]() -> bool {
        if (isw) {
            std::vector<__half> hH((size_t)chk * chk);
            HIPCHK(hipMemcpy2D(hH.data(), chk * sizeof(__half), Ch, n * sizeof(__half),
                               chk * sizeof(__half), chk, hipMemcpyDeviceToHost));
            for (int r = 0; r < chk; r++)
                for (int c = 0; c < chk; c++)
                    if (fabs(__half2float(hH[(size_t)r * chk + c]) - ref[(size_t)r * chk + c]) > tol) {
                        fprintf(stderr, "hip-burn: MISMATCH at (%d,%d) gpu=%f ref=%f\n", r, c,
                                __half2float(hH[(size_t)r * chk + c]), ref[(size_t)r * chk + c]);
                        return false;
                    }
            return true;
        }
        HIPCHK(hipMemcpy2D(hC.data(), chk * sizeof(float), C, n * sizeof(float),
                           chk * sizeof(float), chk, hipMemcpyDeviceToHost));
        for (int r = 0; r < chk; r++)
            for (int c = 0; c < chk; c++)
                if (fabs((double)hC[(size_t)r * chk + c] - ref[(size_t)r * chk + c]) > tol) {
                    fprintf(stderr, "hip-burn: MISMATCH at (%d,%d) gpu=%f ref=%f\n",
                            r, c, hC[(size_t)r * chk + c], ref[(size_t)r * chk + c]);
                    return false;
                }
        return true;
    };

    if (isw) {
        const char* why = nullptr;
        if (!rb_load(&why)) { fprintf(stderr, "hip-burn: %s\n", why); return 1; }
    }
    {
        int st = launch();
        HIPCHK(hipDeviceSynchronize());
        if (st != 0) { fprintf(stderr, "hip-burn: gemm 调用失败 status=%d\n", st); return 1; }
        if (!check()) { fprintf(stderr, "hip-burn: initial verify failed\n"); return 2; }
    }
    printf("hip-burn: initial verify OK\n");

    auto t0 = std::chrono::steady_clock::now();
    long long iters = 0;
    auto lastPrint = t0;
    while (true) {
        // 每次启动后立刻同步并查时限：大矩阵单次可达 0.2s+，攒批会严重超时（真机踩过）
        for (int rep = 0; rep < 50; rep++) {
            int st = launch(); if (st) { fprintf(stderr, "hip-burn: gemm failed %d @iter %lld\n", st, iters); return 1; }
            iters++;
            HIPCHK(hipDeviceSynchronize());
            auto now = std::chrono::steady_clock::now();
            double el = std::chrono::duration<double>(now - t0).count();
            if (std::chrono::duration<double>(now - lastPrint).count() >= 5.0) {
                double gf = 2.0 * (double)n * n * n * (double)iters / el / 1e9;
                printf("hip-burn: %.0fs elapsed, %lld iters, %.1f GFLOPS\n", el, iters, gf);
                lastPrint = now;
            }
            if (el >= secs) break;
        }
        if (!check()) { fprintf(stderr, "hip-burn: verify failed @iter %lld\n", iters); return 2; }
        if (std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() >= secs) break;
    }
    double el = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    printf("hip-burn: OK done %lld iters in %.1fs (%.1f GFLOPS sustained), verify clean\n",
           iters, el, 2.0 * (double)n * n * n * (double)iters / el / 1e9);
    hipFree(C); hipFree(Ch); hipFree(Af); hipFree(Bf); hipFree(Ah); hipFree(Bth);
    return 0;
}
