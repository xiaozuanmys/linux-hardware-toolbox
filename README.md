# Linux 硬件工具箱 · Linux Hardware Toolbox

**中文** · [English](#english-linux-hardware-toolbox)

> 硬件检测 / 烤机（实时曲线 + 过热保护）/ 基准测试 / 工具依赖探测 —— 一个原生 Qt 窗口，纯本地运行。
> Hardware inspection, stress testing with live curves & thermal guard, benchmarks, and tool detection — one native Qt window, fully local.

| 硬件总览 | 烤机 · 实时曲线 |
|---|---|
| ![硬件总览](docs/screenshots/overview.png) | ![烤机曲线](docs/screenshots/burn.png) |
| **基准测试** | **工具探测** |
| ![基准测试](docs/screenshots/bench.png) | ![工具探测](docs/screenshots/tools.png) |

---

## 中文说明

一个自包含的 Linux 硬件工具箱：像"图吧工具箱"那样把硬件检测、烤机、跑分、工具依赖检查装进一个窗口，但完全开源、纯本地——不联网、无遥测，只读检测不需要 root。GUI（Qt）与命令行双入口，同一套引擎。

> 以上截图来自离线快照模式（合成/演示数据），任何机器 clone 后都能用同样方式复现：`--fixtures probes-demo`。

### 亮点

- **硬件总览**：主板 / CPU / 内存 / 磁盘 / 显卡 / PCI 自适应卡片，点卡片看全量详情；数据来自 `/sys`、`smartctl`、`nvme-cli`、`lscpu`、`dmidecode`。还能看出 PCIe 链路是否插错槽（宽度/速率降级直接标警告）。
- **烤机 + 实时曲线**：CPU（stress-ng）、FPU、内存、磁盘（fio）、显卡可任意勾选组合；CPU 占用、各温度探头、GPU 占用、磁盘 IO、可用内存实时成图，整轮曲线一键导出 CSV。
- **过热保护**：任何探头越线自动停烤（探头 `crit − 2 ℃`、显卡固定 92 ℃ 上限、硬盘/CPU/无线各有类别默认，连续 3 秒才触发）。默认开启；关闭需二次确认。
- **按厂商选 GPU 负载**：NVIDIA 用 `gpu-burn`，Mesa 图形卡用 `glmark2`；MI210/MI50 这类**没有显示管线的 AMD 计算卡**用自带 HIP 烤机核（`tools/hip_burn.cu`，首用 `hipcc` 自动编译）——AMD 默认档是 rocBLAS FP16 矩阵乘（走 MFMA 矩阵核心），烤机同时校验显存/算力正确性。
- **基准测试**：CPU（sysbench matrixprod）、内存带宽、磁盘 IOPS/吞吐，一页报告，可导出 JSON / HTML。
- **工具探测**：约 40 个工具按功能标注必备/推荐/可选，给出对应发行版可直接复制的安装命令；本工具从不自行安装任何东西。
- **离线模式**：指向一个探针快照目录即可全界面离线渲染——测试套件靠它，给开不了机的机器做诊断也好用。
- **命令行版**：`python -m toolbox.cli info|bench|burn|tools|report|snapshot`。

### 运行要求

- Linux（Ubuntu 24.04 GNOME/Wayland 开发实测，X11 可用）
- Python ≥ 3.10（含 `python3-venv`）、PySide6（core 引擎零第三方依赖）
- 按需安装：`stress-ng`、`sysbench`、`fio`、`smartmontools`、`nvme-cli`、`glmark2` / `gpu-burn`；AMD 烤机需 ROCm（`hipcc` + rocBLAS）

### 安装运行

```bash
git clone https://github.com/xiaozuanmys/linux-hardware-toolbox.git
cd linux-hardware-toolbox
./tools/linux-toolbox.sh          # 首次自动建 venv、装 PySide6（约 1-2 分钟），之后秒开
.venv/bin/python -m toolbox.cli info    # 或直接命令行
```

桌面图标（可选）：把 `tools/linux-toolbox.desktop` 里的 `Exec=` 改成你的实际脚本路径，拷到 `~/桌面`（或 `~/.local/share/applications/`），右键允许启动。

### 打 deb 包 / SSH 无人值守安装

```bash
bash tools/mk_deb.sh            # → /tmp/linux-hardware-toolbox_0.3.0_all.deb（只需 dpkg-deb，不需要 debhelper）
sudo dpkg -i linux-hardware-toolbox_0.3.0_all.deb   # 装到 /opt，自动获得命令 + 应用菜单入口
```

SSH 远程给桌面机器装好后**自动出现图标**（应用菜单 + 可选固定到 dash / 桌面）：

```bash
sudo -E bash tools/install.sh --system --pin        # 自动识别桌面用户；--desktop 再放一份桌面图标（自动标记可信，免右键允许启动）
```

venv 按用户首启自建（`~/.local/state/linux-hardware-toolbox/venv`），上次被打断也能自愈续装。

### 烤机安全

烤机会把硬件推到极限；解除功耗限制的计算卡升温可以非常快（开发实测的 MI210 在 300 W 功耗墙下约每秒升温 1 ℃）。请保持过热保护开启、盯住实时曲线，没验证过散热就不要抬功耗墙。本软件按"原样"提供，不含任何明示或暗示的担保。

### 开发

```bash
.venv/bin/python tests_core.py            # core 引擎回归（12 例）
.venv/bin/python tools/guard_test.py      # 过热保护 + 烤机计划契约
.venv/bin/python tools/ux_check.py        # 文案/契约检查（28 项）
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/gui_shots.py --fixtures probes-demo --page all
```

`CHANGELOG.md` 由 `tools/mk_changelog.py` 从 `toolbox/version.py` 生成。仓库内附匿名化的演示快照（截屏同款数据），真实机器的探针快照有意不发布。

### 许可

MIT，见 [LICENSE](LICENSE)。

---

## English (Linux Hardware Toolbox)

A self-contained Linux hardware toolbox — hardware inspection, stress testing, benchmarks and tool-dependency checks in one window, fully open source and fully local. No network, no telemetry, no root needed for read-only inspection. Native Qt GUI with a CLI twin on the same engine.

> The screenshots above render from offline snapshots (synthetic/demo data) — reproducible on any machine via `--fixtures probes-demo`.

### Highlights

- **Hardware overview** — adaptive bento cards for board / CPU / memory / disk / GPU / PCI, parsed from `/sys`, `smartctl`, `nvme-cli`, `lscpu`, `dmidecode`. Mis-seated cards show up immediately as PCIe width/speed degradation warnings.
- **Stress test + live curves** — CPU (stress-ng), FPU, memory, disk (fio), GPU, in any combination. CPU %, per-sensor temperatures, GPU util, disk IO and free RAM stream into a live chart; the whole run exports to CSV.
- **Thermal guard** — burn stops automatically when any sensor crosses its limit (sensor `crit − 2 °C`, fixed 92 °C cap for GPUs, per-class defaults for disks/CPUs/WLAN, sustained 3 s). On by default; disabling requires confirmation.
- **GPU backends picked by vendor** — `gpu-burn` on NVIDIA, `glmark2` on Mesa graphics cards, and a built-in HIP burn kernel (`tools/hip_burn.cu`, compiled on first use with `hipcc`) for AMD compute cards like MI210/MI50 that have no display pipeline. The AMD default is an FP16 GEMM loop through rocBLAS (MFMA tensor cores) that doubles as a memory/compute correctness check.
- **Benchmarks** — CPU (sysbench matrixprod), memory bandwidth, disk IOPS/throughput; one-page report with JSON / HTML export.
- **Tool detection** — ~40 tools classified required/recommended/optional per feature, with copy-paste install commands for your distro. It never installs anything by itself.
- **Offline mode** — point it at a directory of probe fixtures and the whole UI renders from the snapshot (its own test suite runs this way; handy for triaging a machine that won't boot).
- **CLI twin** — `python -m toolbox.cli info|bench|burn|tools|report|snapshot`.

### Requirements

- Linux (developed/tested on Ubuntu 24.04 GNOME/Wayland; X11 works)
- Python ≥ 3.10 with `python3-venv`; PySide6 (the core engine is standard-library only)
- Per feature: `stress-ng`, `sysbench`, `fio`, `smartmontools`, `nvme-cli`, `glmark2` / `gpu-burn`; ROCm (`hipcc` + rocBLAS) for AMD compute-card burn-in

### Install & run

```bash
git clone https://github.com/xiaozuanmys/linux-hardware-toolbox.git
cd linux-hardware-toolbox
./tools/linux-toolbox.sh      # first run creates a venv & installs PySide6 (~1-2 min), instant after that
.venv/bin/python -m toolbox.cli info
```

Desktop icon (optional): point `Exec=` in `tools/linux-toolbox.desktop` at your actual `.../tools/linux-toolbox.sh`, copy the `.desktop` file to `~/.local/share/applications/` (or `~/桌面`) and allow launching. The launcher script itself finds its own directory.

### .deb packaging & unattended SSH install

```bash
bash tools/mk_deb.sh          # → /tmp/linux-hardware-toolbox_0.3.0_all.deb (dpkg-deb only, no debhelper)
sudo dpkg -i linux-hardware-toolbox_0.3.0_all.deb   # installs to /opt, adds command + app-menu entry
```

Provision a desktop machine over SSH and get an icon automatically:

```bash
sudo -E bash tools/install.sh --system --pin   # auto-detects the desktop user; --desktop adds a trusted desktop launcher too
```

The Python venv is created per-user on first launch (`~/.local/state/linux-hardware-toolbox/venv`) and self-heals if a previous attempt was interrupted.

### Burn-in safety

Stress testing pushes hardware to its limits; a compute card at a raised power cap can get hot *fast* (the MI210 used during development heats ~1 °C/s at a 300 W cap in a workstation chassis). Keep the thermal guard on, watch the live curve, and don't raise power caps without verified cooling. This software is provided as-is, without warranty of any kind.

### Development

```bash
.venv/bin/python tests_core.py            # core engine regression (12 cases)
.venv/bin/python tools/guard_test.py      # thermal guard + burn-plan contract
.venv/bin/python tools/ux_check.py        # copy/contract checks (28 items)
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/gui_shots.py --fixtures probes-demo --page all
```

`CHANGELOG.md` is generated from `toolbox/version.py` by `tools/mk_changelog.py`. The anonymized `probes-demo/` snapshot used by the screenshots is included; real-machine probe fixtures are intentionally not published.

### License

MIT — see [LICENSE](LICENSE).
