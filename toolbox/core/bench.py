"""跑分/烤机 profile + 执行器。

profile 是数据（命令模板+解析器），runner 负责执行、喂行回调、汇总。
解析全部基于工具的英文输出（Source 已强制 LC_ALL=C）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time


# ---------------- 解析器 ----------------

def parse_sysbench(text: str) -> dict:
    out = {}
    m = re.search(r"events per second:\s+([\d.]+)", text)
    if m:
        out["events_per_s"] = float(m.group(1))
    m = re.search(r"total number of events:\s+(\d+)", text)
    if m:
        out["total_events"] = int(m.group(1))
    m = re.search(r"executed,\s+([\d.]+)\s+events", text)
    if m:
        out["exec_events"] = float(m.group(1))
    m = re.search(r"average:\s+([\d.]+)", text)
    if m:
        out["lat_avg_ms"] = float(m.group(1))
    m = re.search(r"95th percentile:\s+([\d.]+)", text)
    if m:
        out["lat_p95_ms"] = float(m.group(1))
    m = re.search(r"total time:\s+([\d.]+)s", text)
    if m:
        out["wall_s"] = float(m.group(1))
    return out


def parse_sysbench_mem(text: str) -> dict:
    out = {}
    m = re.search(r"([\d.]+)\s+(GiB|MiB|KiB)\s+transferred\s*\(([\d.]+)\s+(GiB|MiB|KiB)/sec", text)
    if m:
        mult = {"GiB": 1024.0, "MiB": 1.0, "KiB": 1 / 1024}[m.group(4)]
        out["mb_per_s"] = round(float(m.group(3)) * mult, 1)
    # 兼容另一种 sysbench 变体格式
    m = re.search(r"bandwidth per second:\s+([\d.]+)\s+(GB|MB|KB)\s+per second", text)
    if m:
        mult = {"GB": 1024.0, "MB": 1.0, "KB": 1 / 1024}[m.group(2)]
        out["mb_per_s"] = round(float(m.group(1)) * mult, 1)
    m = re.search(r"total transferred:\s+([\d.]+)\s+(GB|MB)", text)
    if m:
        out["total_transferred"] = m.group(1) + m.group(2)
    m = re.search(r"total number of events:\s+(\d+)", text)
    if m:
        out["events"] = int(m.group(1))
    return out


def parse_stream(text: str) -> dict:
    out = {}
    for key in ("Copy", "Scale", "Add", "Triad"):
        m = re.search(rf"{key}:\s+([\d.]+)", text)
        if m:
            out[key.lower() + "_mb_s"] = float(m.group(1))
    return out


def parse_fio(text: str) -> dict:
    try:
        j = json.loads(text)
    except Exception:
        return {"error": "fio json 解析失败"}
    job = j["jobs"][0]
    out = {}
    for rw in ("read", "write"):
        d = job.get(rw, {})
        if d.get("io_bytes", 0) or d.get("bw", 0):
            bw_kib = d.get("bw_bytes", d.get("bw", 0) * 1024) / 1024  # 统一成 KiB/s
            out[f"{rw}_mb_s"] = round(bw_kib / 1024, 1)
            out[f"{rw}_iops"] = round(d.get("iops", 0), 1)
            clat = d.get("clat_ns") or d.get("lat_ns") or {}
            if isinstance(clat, dict):
                out[f"{rw}_lat_us"] = round(clat.get("mean", 0) / 1000, 1)
    return out


# ---------------- profile 表 ----------------

STREAM_SRC = r"""
#define _POSIX_C_SOURCE 199309L
#include <stdio.h>
#include <time.h>
#define N 20000000
static double a[N], b[N], c[N];
static double gett(void){struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);return ts.tv_sec+1e-9*ts.tv_nsec;}
int main(void){
  int i; double scalar=3.0, t, s=0, check=0;
  for(i=0;i<N;i++){a[i]=1.0;b[i]=2.0;c[i]=0.0;}
  t=gett(); for(i=0;i<N;i++)c[i]=a[i];        s+=c[N-1]; printf("Copy: %.1f\n",  (2.0*N*8.0)/(gett()-t)/1e6);
  t=gett(); for(i=0;i<N;i++)b[i]=scalar*c[i]; s+=b[N-1]; printf("Scale: %.1f\n", (2.0*N*8.0)/(gett()-t)/1e6);
  t=gett(); for(i=0;i<N;i++)a[i]=b[i]+scalar*c[i]; s+=a[N-1]; printf("Add: %.1f\n", (3.0*N*8.0)/(gett()-t)/1e6);
  t=gett(); for(i=0;i<N;i++)c[i]=a[i]+b[i]*scalar; s+=c[N-1]; printf("Triad: %.1f\n",(3.0*N*8.0)/(gett()-t)/1e6);
  if(s==12345.6789)printf("%f",check);
  return 0;
}
"""

PROFILES: dict[str, dict] = {
    "cpu-1thread": {
        "cn": "CPU 单核（sysbench 素数）", "group": "CPU",
        "cmd": lambda p, n: ["sysbench", "cpu", "--cpu-max-prime=20000", "--threads=1", f"--time={p['time']}", "run"],
        "parse": parse_sysbench, "headline": ("events_per_s", "events/s"),
    },
    "cpu-all": {
        "cn": "CPU 全核（sysbench 素数）", "group": "CPU",
        "cmd": lambda p, n: ["sysbench", "cpu", "--cpu-max-prime=20000", f"--threads={n}", f"--time={p['time']}", "run"],
        "parse": parse_sysbench, "headline": ("events_per_s", "events/s"),
    },
    "mem-bandwidth": {
        "cn": "内存带宽（sysbench 写）", "group": "内存",
        "cmd": lambda p, n: ["sysbench", "memory", "--memory-total-size=8G", "--memory-block-size=1M",
                             f"--threads={max(2, n // 2)}", "run"],
        "parse": parse_sysbench_mem, "headline": ("mb_per_s", "MiB/s"),
    },
    "mem-stream": {
        "cn": "内存带宽（STREAM Triad）", "group": "内存", "needs_gcc": True,
        "cmd": lambda p, n: ["bash", "-c", f"{p['stream_bin']}"],
        "parse": parse_stream, "headline": ("triad_mb_s", "MB/s"),
    },
    "disk-seq-read-1M": {
        "cn": "磁盘 顺序读 1M Q8T1", "group": "磁盘",
        "cmd": lambda p, n: _fio(p, rw="read", bs="1M", iodepth=8, numjobs=1),
        "parse": parse_fio, "headline": ("read_mb_s", "MB/s"),
    },
    "disk-seq-write-1M": {
        "cn": "磁盘 顺序写 1M Q8T1", "group": "磁盘",
        "cmd": lambda p, n: _fio(p, rw="write", bs="1M", iodepth=8, numjobs=1),
        "parse": parse_fio, "headline": ("write_mb_s", "MB/s"),
    },
    "disk-rand-read-4K": {
        "cn": "磁盘 4K 随机读 Q32T1", "group": "磁盘",
        "cmd": lambda p, n: _fio(p, rw="randread", bs="4K", iodepth=32, numjobs=1),
        "parse": parse_fio, "headline": ("read_iops", "IOPS"),
    },
    "disk-rand-write-4K": {
        "cn": "磁盘 4K 随机写 Q32T1", "group": "磁盘",
        "cmd": lambda p, n: _fio(p, rw="randwrite", bs="4K", iodepth=32, numjobs=1),
        "parse": parse_fio, "headline": ("write_iops", "IOPS"),
    },
}


def _fio(p, rw, bs, iodepth, numjobs):
    size = p.get("size", "1G")
    runtime = p.get("time", 15)
    f = os.path.join(p.get("dir", "."), "toolbox_fio_testfile")
    return ["fio", f"--name={rw}", f"--rw={rw}", f"--bs={bs}", f"--iodepth={iodepth}",
            f"--numjobs={numjobs}", f"--size={size}", f"--runtime={runtime}", "--time_based",
            "--direct=1", "--ioengine=libaio", "--group_reporting", f"--filename={f}",
            "--output-format=json"]


# ---------------- 执行器 ----------------

def run_profile(key: str, params: dict, nproc: int, on_line=None, timeout: int = 600) -> dict:
    prof = PROFILES[key]
    cmd = prof["cmd"](params, nproc)
    t0 = time.time()
    env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", env=env)
    except FileNotFoundError:
        return {"profile": key, "error": f"命令不存在: {cmd[0]}（先装包）"}
    lines = []
    for line in proc.stdout:
        lines.append(line)
        if on_line:
            on_line(line.rstrip())
    code = proc.wait(timeout=timeout)
    text = "".join(lines)
    metrics = prof["parse"](text) if code == 0 else {"error": f"exit={code}"}
    hk, hu = prof["headline"]
    result = {"profile": key, "cn": prof["cn"], "seconds": round(time.time() - t0, 1),
              "exit": code, "metrics": metrics,
              "headline": {"value": metrics.get(hk), "unit": hu} if metrics.get(hk) is not None else None}
    # 清理 fio 测试文件
    f = os.path.join(params.get("dir", "."), "toolbox_fio_testfile")
    if os.path.exists(f):
        try:
            os.remove(f)
        except OSError:
            pass
    return result


def prepare_stream(workdir: str):
    """首次编译 STREAM 并缓存 → (二进制路径, 错误文本)。"""
    binp = os.path.join(workdir, "toolbox_stream")
    if os.path.exists(binp):
        return binp, ""
    if not shutil.which("gcc"):
        return None, "缺 gcc（apt install gcc）"
    src = os.path.join(workdir, "toolbox_stream.c")
    open(src, "w").write(STREAM_SRC)
    r = subprocess.run(["gcc", "-O3", "-march=native", src, "-o", binp], capture_output=True, text=True)
    return (binp, "") if r.returncode == 0 else (None, r.stderr[-300:])


# ---------------- 烤机：可勾选的负载项 + GPU 后端 + 会话 ----------------
#
# GUI 的勾选框 = BURN_ITEMS 里的项 + 每张显卡一项；BURN_SCENARIOS 只是 CLI 的
# 老场景名 → 项组合（保持命令行 `burn cpu` 用法不变）。

BURN_ITEMS: dict[str, dict] = {
    "cpu": {
        "cn": "CPU 全核（stress-ng matrixprod）", "tool": "stress-ng", "group": "处理器",
        "cmd": lambda t, n: ["stress-ng", "--cpu", str(n), "--cpu-method", "matrixprod",
                             "--timeout", str(t)],
    },
    "cpu75": {
        "cn": "CPU 75% 线程（留核给系统）", "tool": "stress-ng", "group": "处理器",
        "cmd": lambda t, n: ["stress-ng", "--cpu", str(max(1, n * 3 // 4)), "--cpu-method",
                             "matrixprod", "--timeout", str(t)],
    },
    "fpu": {
        "cn": "FPU 极限（stress-ng 全方法轮转）", "tool": "stress-ng", "group": "处理器",
        "cmd": lambda t, n: ["stress-ng", "--cpu", str(n), "--cpu-method", "all",
                             "--timeout", str(t)],
    },
    "mem": {
        "cn": "内存读写（stress-ng vm 80%）", "tool": "stress-ng", "group": "内存",
        "cmd": lambda t, n: ["stress-ng", "--vm", str(max(4, n // 4)), "--vm-bytes", "80%",
                             "--vm-keep", "--timeout", str(t)],
    },
    "mem50": {
        "cn": "内存读写（stress-ng vm 50%，混跑更安全）", "tool": "stress-ng", "group": "内存",
        "cmd": lambda t, n: ["stress-ng", "--vm", str(max(4, n // 4)), "--vm-bytes", "50%",
                             "--vm-keep", "--timeout", str(t)],
    },
    "disk": {
        "cn": "磁盘 4K 随机 8:2 读写（fio）", "tool": "fio", "group": "磁盘",
        "cmd": lambda t, n: ["fio", "--name=burn", "--rw=randrw", "--rwmixwrite=80", "--bs=4K",
                             "--iodepth=32", "--numjobs=4", "--size=512M", f"--runtime={t}",
                             "--time_based", "--direct=1", "--filename=./toolbox_burn_file"],
    },
    "diskseq": {
        "cn": "磁盘顺序读 1M（fio）", "tool": "fio", "group": "磁盘",
        "cmd": lambda t, n: ["fio", "--name=burnseq", "--rw=read", "--bs=1M", "--iodepth=8",
                             "--numjobs=1", "--size=1G", f"--runtime={t}", "--time_based",
                             "--direct=1", "--filename=./toolbox_burn_file"],
    },
    "gpu": {"cn": "GPU（按勾选的卡）", "tool": None, "group": "显卡", "gpu": True},
}

# CLI 老场景名 → 负载项组合
BURN_SCENARIOS = {
    "cpu":  {"cn": "CPU 烤机 (stress-ng)", "items": ["cpu"]},
    "fpu":  {"cn": "FPU 烤机 (stress-ng)", "items": ["fpu"]},
    "mem":  {"cn": "内存烤机 (stress-ng vm)", "items": ["mem"]},
    "disk": {"cn": "磁盘烤机 (fio 4K 混写)", "items": ["disk"]},
    "gpu":  {"cn": "GPU 烤机", "items": ["gpu"]},
    "mix":  {"cn": "综合烤机 (CPU75%+内存+磁盘)", "items": ["cpu75", "mem50", "disk"]},
    "full": {"cn": "满载烤机 (CPU+内存+GPU)", "items": ["cpu", "mem50", "gpu"]},
}

# GPU 负载后端：不同厂商走不同工具，选卡方式也不同（都是上游文档里的真参数）
GPU_BACKENDS = [
    {"key": "gpu-burn", "cn": "gpu-burn（CUDA）", "tools": (("gpu-burn", "gpu_burn"), "nvidia-smi"),
     "select": "每张卡一个进程，-i N 指定第 N 张 CUDA 设备",
     "all": lambda t: ["gpu-burn", str(t)],
     "one": lambda t, i, env: (["gpu-burn", "-i", str(i), str(t)], {}),
     "vendor": "nvidia", "install": "sudo apt install -y gpu-burn（需要 NVIDIA 驱动/CUDA）"},
    {"key": "hip-burn", "cn": "hip-burn（HIP 矩阵核心烤机 · 工具箱自带）", "tools": ("hipcc",),
     "select": "每张卡一个进程，-i N 选卡；HGEMM 矩阵核心满功率（-m sgemm 可切 fp32 正确性烤机），首次运行用 hipcc 自动编译",
     "all": lambda t: ["hip-burn", "-t", str(t), "-m", "hgemm"],
     "one": lambda t, i, env: (["hip-burn", "-i", str(i), "-t", str(t), "-m", "hgemm"], env),
     "vendor": "amd",
     "install": "需 ROCm/HIP 编译器：sudo amdgpu-install --usecase=hip（或 apt install hipcc rocminfo）"},
    {"key": "glmark2", "cn": "glmark2（OpenGL / Mesa）", "tools": ("glmark2",),
     "select": "每张卡一个进程，DRI_PRIME=N 选卡（按 render 节点顺序）",
     "all": lambda t: ["glmark2", "--run-forever"],
     "one": lambda t, i, env: (["glmark2", "--run-forever", "-b", "shading", "-b", "effect",
                                "-b", "texturing", "-b", "buffering"],
                               {**env, "DRI_PRIME": str(i)}),
     "vendor": "amd/intel", "install": "sudo apt install -y glmark2 xvfb"},
]


def _names(tool) -> tuple:
    """工具名可以给别名元组：上游源码编译出来叫 gpu_burn，发行版包装成 gpu-burn。"""
    return (tool,) if isinstance(tool, str) else tuple(tool)


def tool_present(tool, src=None) -> bool:
    """live 查 PATH；fixture 查快照的 tools_matrix 段。"""
    names = _names(tool)
    if src is not None and not getattr(src, "live", True):
        from . import parsers as P
        m = P.parse_tools_matrix(src.cmd("tools_matrix", ["true"]))
        return bool(m) and any(m.get(n) for n in names)
    return any(shutil.which(n) for n in names)


def tool_binary(tool, src=None) -> str:
    """返回机器上真实存在的那个名字（都不存在就给首选名，让报错自然发生）。"""
    names = _names(tool)
    if src is not None and not getattr(src, "live", True):
        from . import parsers as P
        m = P.parse_tools_matrix(src.cmd("tools_matrix", ["true"])) or {}
        for n in names:
            if m.get(n):
                return n
        return names[0]
    for n in names:
        if shutil.which(n):
            return n
    return names[0]


def has_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


# ---------------- hip-burn（自带 HIP 烤机核，首用 hipcc 编译） ----------------
_HIP_LOCK = threading.Lock()


def _proj_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def hip_burn_bin() -> str:
    return os.path.join(_proj_root(), "tools", "bin", "hip-burn")


def hip_burn_src() -> str:
    return os.path.join(_proj_root(), "tools", "hip_burn.cu")


def amd_gpu_present(src=None) -> bool:
    """live：drm sysfs vendor 有 0x1002；fixture/未知环境不装懂（返回 False 由 tools 检查兜底）。"""
    try:
        import glob
        for f in glob.glob("/sys/class/drm/card[0-9]*/device/vendor"):
            if open(f).read().strip().lower() == "0x1002":
                return True
    except Exception:
        pass
    return False


def gpu_vendor_ids(src=None) -> set:
    """显卡厂商 PCI ID 集合（0x1002=AMD 0x10de=NVIDIA 0x8086=Intel）。
    live 读 drm sysfs；fixture 读快照 gpu_vendors 段；查不到返回空集 = 不做厂商判定。"""
    if src is not None and not getattr(src, "live", True):
        from .toolcheck import gpu_vendors as _gv
        try:
            return _gv(src)
        except Exception:
            return set()
    import glob
    v = set()
    for f in glob.glob("/sys/class/drm/card[0-9]*/device/vendor"):
        try:
            v.add(open(f).read().strip().lower())
        except OSError:
            pass
    return v


def ensure_hip_burn() -> tuple[bool, str]:
    """返回 (可用, 二进制路径或失败原因)。编译产物 tools/bin/hip-burn，全项目共享。"""
    p = hip_burn_bin()
    if os.path.exists(p):
        return True, p
    if not shutil.which("hipcc"):
        return False, "缺 HIP 编译器 hipcc（安装：sudo amdgpu-install --usecase=hip）"
    src = hip_burn_src()
    if not os.path.exists(src):
        return False, f"缺烤机源码 {src}"
    with _HIP_LOCK:
        if os.path.exists(p):
            return True, p
        tmp = p + ".tmp"
        os.makedirs(os.path.dirname(p), exist_ok=True)
        try:
            r = subprocess.run(["hipcc", "-O3", src, "-o", tmp],
                               capture_output=True, text=True, timeout=600)
        except Exception as exc:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return False, f"hip-burn 编译异常：{exc}"
        if r.returncode != 0:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return False, "hip-burn 编译失败：" + ((r.stderr or r.stdout).strip()[-300:])
        os.replace(tmp, p)
        return True, p


def detect_gpu_backends(src=None) -> list[dict]:
    """返回所有候选后端 + 可用性原因（GUI 显示用，绝不假装能跑）。"""
    out = []
    ven = gpu_vendor_ids(src)          # 厂商判定：机器上插着什么卡，决定哪条路线有意义
    for b in GPU_BACKENDS:
        if b["key"] == "hip-burn":
            # 探测阶段绝不编译（GUI 初始化也会走这里）；真编译在 BurnSession 构造时
            live = src is None or getattr(src, "live", True)
            have_bin = os.path.exists(hip_burn_bin())
            have_cc = tool_present("hipcc", src)
            if live and ven and "0x1002" not in ven:
                ok, reason = False, "本机无 AMD 显卡（hip-burn 用于 Radeon/Instinct）"
            elif have_bin:
                ok, reason = True, ""
            elif have_cc:
                ok, reason = True, "首次启动烤机时自动编译（约 20~40 秒）"
            else:
                ok, reason = False, "缺 HIP 编译器 hipcc（安装：sudo amdgpu-install --usecase=hip）"
            out.append({**{k: b[k] for k in ("key", "cn", "select", "install", "vendor", "all", "one")},
                        "ok": ok, "reason": reason, "missing": [] if ok else ["hipcc"]})
            continue
        missing = [_names(t)[0] for t in b["tools"] if not tool_present(t, src)]
        reason = ""
        ok = not missing
        if missing:
            reason = "缺工具：" + " ".join(missing) + f"　安装命令：{b['install']}"
        elif b["key"] == "glmark2" and not has_display():
            if tool_present("xvfb-run", src) or tool_present("Xvfb", src):
                reason = "无桌面，走 xvfb-run 虚拟显示"
            else:
                ok = False
                reason = "无桌面环境且缺少 xvfb-run　安装命令：sudo apt install -y xvfb"
        elif b["key"] == "gpu-burn":
            reason = "只支持 NVIDIA（CUDA）；本机有 nvidia-smi 才可用"
        if ok and b["key"] == "gpu-burn" and ven and "0x10de" not in ven:
            # 命令在 PATH 里也不许选：MI210 上就躺着一个烤不动的 CUDA gpu-burn（2026-12-01 实测）
            ok = False
            reason = "本机无 NVIDIA 显卡（gpu-burn 是 CUDA 专用；AMD 计算卡用 hip-burn）"
        out.append({**{k: b[k] for k in ("key", "cn", "select", "install", "vendor", "all", "one")},
                    "ok": ok, "reason": reason, "missing": missing})
    return out


def pick_gpu_backend(src=None) -> tuple[dict | None, str]:
    """挑一个能用的后端。返回 (backend|None, 说明)。"""
    cands = detect_gpu_backends(src)
    # NVIDIA 优先（gpu-burn 是真烤机器），其次 Mesa GL
    for b in cands:
        if b["ok"] and b["key"] == "gpu-burn" and tool_present("nvidia-smi", src):
            return b, b["reason"] or b["select"]
    for b in cands:
        if b["ok"]:
            return b, b["reason"] or b["select"]
    return None, "；".join(f"{b['cn']}：{b['reason']}" for b in cands) or "无可用 GPU 负载器"


def _xvfb_prefix(src=None) -> list[str]:
    if has_display():
        return []
    if tool_present("xvfb-run", src):
        return ["xvfb-run", "-a"]
    return []


def burn_plan(items: list[str], gpus: list | None = None, seconds: int = 600,
              nproc: int | None = None, workdir: str = ".", src=None,
              backend: dict | None = None) -> dict:
    """把勾选的负载项 + 勾选的显卡展开成可执行计划。

    items   BURN_ITEMS 的键（"gpu" 由 gpus + 后端展开）
    gpus    [{"card":"card0","index":0,"name":"..."}] 或 ["card0"]
    返回 {"cmds":[{"argv","label","env"}], "labels":[...], "blocked":[...], "backend":..., "desc":...}
    """
    nproc = nproc or os.cpu_count() or 4
    cmds, labels, blocked = [], [], []
    need_gpu = "gpu" in items or (gpus and "gpu" not in items)
    if need_gpu:
        if backend is None:
            backend, why = pick_gpu_backend(src)
        else:
            why = backend.get("reason", "")
        if backend is None:
            blocked.append("GPU 负载不可执行：" + why)
        elif not gpus:
            cmds.append({"argv": backend["all"](seconds), "label": f"GPU · 全部卡（{backend['cn']}）",
                         "env": {}})
            labels.append("GPU(全部)")
        else:
            for i, g in enumerate(gpus):
                idx = g.get("index", i) if isinstance(g, dict) else i
                name = g.get("name") if isinstance(g, dict) else str(g)
                card = g.get("card", "") if isinstance(g, dict) else str(g)
                argv, env = backend["one"](seconds, idx, {})
                if argv[0] == "gpu-burn":
                    argv = [tool_binary(("gpu-burn", "gpu_burn"), src)] + argv[1:]
                if backend["key"] == "glmark2":
                    argv = _xvfb_prefix(src) + argv
                lab = f"{card or name}（{backend['cn']}"
                lab += f" DRI_PRIME={idx}）" if backend["key"] == "glmark2" else f" -i {idx}）"
                cmds.append({"argv": argv, "label": lab, "env": env})
                labels.append(f"GPU {card or idx}")
    for key in items:
        if key == "gpu":
            continue
        it = BURN_ITEMS.get(key)
        if not it:
            blocked.append(f"未知负载项 {key}")
            continue
        tool = it.get("tool")
        if tool and not tool_present(tool, src):
            blocked.append(f"{it['cn']} 缺工具 {tool}")
            continue
        argv = it["cmd"](seconds, nproc)
        if argv[0] == "gpu_burn" or argv[0] == "gpu-burn":
            argv = [tool_binary(("gpu-burn", "gpu_burn"), src)] + argv[1:]
        if "fio" in argv[0]:
            argv = [a.replace("./toolbox_burn_file", os.path.join(workdir, "toolbox_burn_file"))
                    for a in argv]
        cmds.append({"argv": argv, "label": it["cn"], "env": {}})
        labels.append(it["cn"])
    desc = " + ".join(labels) if labels else "（没勾任何负载）"
    return {"cmds": cmds, "labels": labels, "blocked": blocked,
            "backend": (backend or {}).get("key"), "desc": desc, "seconds": seconds}


class BurnSession:
    """并行跑一组负载命令，随时 stop（杀整个进程组，不留孤儿 stress-ng）。

    既吃老用法 BurnSession("cpu", ...)，也吃新用法 BurnSession(plan) —— plan 来自 burn_plan()。
    """

    def __init__(self, plan_or_scenario, seconds: int = 600, nproc: int | None = None,
                 workdir: str = ".", src=None):
        self.workdir = workdir
        self.procs = []
        self.started = None
        self.stopped = None
        self.stop_reason = ""
        self._lock = threading.Lock()
        self.nproc = nproc or os.cpu_count() or 4
        if isinstance(plan_or_scenario, dict):
            self.plan = plan_or_scenario
        elif isinstance(plan_or_scenario, str):
            spec = BURN_SCENARIOS[plan_or_scenario]
            self.plan = burn_plan(spec["items"], gpus=[], seconds=seconds, nproc=self.nproc,
                                  workdir=workdir, src=src)
            self.plan["cn"] = spec.get("cn", plan_or_scenario)
        else:
            raise TypeError("BurnSession 需要 plan(dict) 或场景名(str)")
        self.seconds = self.plan.get("seconds", seconds)
        # hip-burn：真正触发首用编译只在 BurnSession 构造时（= 用户点了开始；GUI 预览不编译）
        if self.plan.get("backend") == "hip-burn":
            ok, p = ensure_hip_burn()
            if ok:
                for c in self.plan["cmds"]:
                    if c["argv"] and c["argv"][0] == "hip-burn":
                        c["argv"] = [p] + c["argv"][1:]
            else:
                self.plan.setdefault("blocked", []).append("hip-burn：" + p)
                self.plan["cmds"] = [c for c in self.plan["cmds"]
                                     if not (c["argv"] and c["argv"][0] == "hip-burn")]
        self.cmd_list = [c["argv"] for c in self.plan["cmds"]]
        self.desc = self.plan.get("desc", "")

    def missing_tools(self) -> list[str]:
        return list(self.plan.get("blocked") or [])

    # 老接口：返回第一个缺失工具名
    def missing_tool(self):
        b = self.missing_tools()
        return b[0] if b else None

    def start(self):
        env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
        self.procs = []
        for c in self.plan["cmds"]:
            e = {**env, **(c.get("env") or {})}
            self.procs.append({"proc": subprocess.Popen(
                c["argv"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=e,
                cwd=self.workdir if os.path.isdir(self.workdir) else None,
                start_new_session=True), "label": c.get("label", " ".join(c["argv"])[:40])})
        self.started = time.time()

    @staticmethod
    def _kill(entry, grace=10.0):
        pr = entry["proc"] if isinstance(entry, dict) else entry
        if pr.poll() is not None:
            return
        for sig, wait in ((15, grace), (9, 5.0)):          # SIGTERM → SIGKILL，整组
            try:
                os.killpg(os.getpgid(pr.pid), sig)         # POSIX：杀整个进程组
            except (OSError, AttributeError):
                # Windows 无 killpg / 进程组已没：回退单进程 terminate/kill
                try:
                    getattr(pr, "terminate" if sig == 15 else "kill")()
                except OSError:
                    pass
            t0 = time.time()
            while time.time() - t0 < wait:
                if pr.poll() is not None:
                    return
                time.sleep(0.2)

    def stop(self, reason: str = ""):
        # Ctrl-C 连按/转发会二次 SIGINT：清理期间必须屏蔽，否则 _kill 的 sleep
        # 被打断，fio/stress-ng 整组泄漏成孤儿（2026-12-01 MI210 实测）。
        import signal
        prev = None
        try:
            prev = signal.signal(signal.SIGINT, signal.SIG_IGN)
        except ValueError:      # 非主线程（GUI 的线程里 stop()）
            pass
        try:
            with self._lock:
                for e in self.procs:
                    self._kill(e)
        finally:
            if prev is not None:
                try:
                    signal.signal(signal.SIGINT, prev)
                except (ValueError, OSError):
                    pass
        self.stopped = time.time()
        if reason:
            self.stop_reason = reason

    @property
    def running(self) -> bool:
        return any((e["proc"] if isinstance(e, dict) else e).poll() is None for e in self.procs)

    @property
    def alive_count(self) -> int:
        return sum(1 for e in self.procs
                   if (e["proc"] if isinstance(e, dict) else e).poll() is None)

    def exited_labels(self) -> list[str]:
        """已经自己退出的负载（多半是工具报错或 --timeout 到点），GUI 用来提示。"""
        return [e.get("label", "") for e in self.procs
                if isinstance(e, dict) and e["proc"].poll() is not None]

    def cleanup(self):
        for name in ("toolbox_burn_file", "toolbox_burn_file.0.0", "toolbox_burn_file.1.0",
                     "toolbox_burn_file.2.0", "toolbox_burn_file.3.0"):
            f = os.path.join(self.workdir, name)
            if os.path.exists(f):
                try:
                    os.remove(f)
                except OSError:
                    pass
