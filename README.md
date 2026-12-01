# Linux Hardware Toolbox

**English** · [中文](#中文说明)

A self-contained Linux hardware toolbox: hardware inspection, stress testing with
live curves and thermal guard, benchmarks, and tool-dependency detection — in one
native Qt window, with a CLI twin. Pure local: no network access, no telemetry, no
root requirement for read-only inspection.

Built for Linux desktops (Wayland or X11). No cloud, no account, no telemetry.

## Highlights

- **Hardware overview** — adaptive bento cards for board / CPU / memory / disk /
  GPU / PCI. Click any card for full detail parsed from `/sys`, `smartctl`,
  `nvme-cli`, `lscpu`, `dmidecode`.
- **Stress test + live curves** — CPU (stress-ng), FPU, memory, disk (fio), GPU.
  Multi-source sampling (CPU %, per-sensor temperatures, GPU util, disk IO, free
  RAM) rendered as live curves; the whole run exports to CSV.
- **Thermal guard** — burn stops automatically when any sensor crosses its limit
  (sensor `crit − 2 °C`, fixed 92 °C cap for GPUs, per-class defaults for disks /
  CPUs / WLAN, sustained for 3 s). The guard is on by default; disabling it
  requires an explicit confirmation.
- **GPU backends picked by vendor** — `gpu-burn` on NVIDIA, `glmark2` on Mesa
  graphics cards, and a built-in HIP burn kernel (`tools/hip_burn.cu`, compiled
  on first use with `hipcc`) for AMD compute cards like MI210/MI50 that have no
  display pipeline. The default AMD path is an FP16 GEMM loop through rocBLAS
  (MFMA tensor cores) that doubles as a memory/compute correctness check.
- **Benchmarks** — CPU (sysbench matrixprod), memory bandwidth, disk
  IOPS/throughput, with a single-page report (JSON / HTML export).
- **Tool detection** — knows which of ~40 tools are required / recommended /
  optional per feature, and shows copy-paste install commands for your distro.
  Never installs anything by itself.
- **Offline mode** — point it at a directory of probe fixtures and the whole UI
  renders from the snapshot (used by its own test suite; handy for triaging a
  machine you cannot boot).
- **CLI twin** — `python -m toolbox.cli info|bench|burn|tools|report|snapshot`.

## Requirements

- Linux (developed and tested on Ubuntu 24.04, GNOME/Wayland; X11 works)
- Python ≥ 3.10 with `python3-venv`
- PySide6 (the core engine is standard-library only)
- Optional, per feature: `stress-ng`, `sysbench`, `fio`, `smartmontools`,
  `nvme-cli`, `glmark2` / `gpu-burn`, ROCm (`hipcc` + rocBLAS) for AMD burn

The toolbox only shells out to those tools for the features you start; the GUI
itself needs nothing but PySide6, and read-only inspection needs no root.

## Install & run

```bash
git clone https://github.com/xiaozuanmys/linux-hardware-toolbox.git
cd linux-hardware-toolbox
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m toolbox.gui.app          # GUI
.venv/bin/python -m toolbox.cli info         # CLI
```

Desktop icon (optional): point `Exec=` in `tools/linux-toolbox.desktop` at your
actual `.../tools/linux-toolbox.sh`, then copy the `.desktop` file to
`~/.local/share/applications/` (or `~/桌面` on Chinese locales) and allow launching.
The launcher script itself needs no editing — it finds its own directory.

## Packaging & unattended install

Build a `.deb` (needs `dpkg-deb` ≥ 1.20, no debhelper):

```bash
bash tools/mk_deb.sh                      # → /tmp/linux-hardware-toolbox_<version>_all.deb
scp /tmp/linux-hardware-toolbox_0.3.0_all.deb user@host:/tmp/
ssh user@host 'sudo dpkg -i /tmp/linux-hardware-toolbox_0.3.0_all.deb'
```

The deb installs to `/opt/linux-hardware-toolbox`, provides the
`linux-hardware-toolbox` command and an application-menu entry; the Python venv
is created per-user on first launch and self-heals if a previous attempt was
interrupted.

For headless/SSH provisioning use `tools/install.sh` instead:

```bash
bash tools/install.sh                     # user-level: ~/.local/share + app menu entry
bash tools/install.sh --system --pin      # /opt + /usr/bin + pin to GNOME dash (one-shot over SSH)
# --desktop additionally drops a launcher on the desktop and marks it trusted
```

`--system` run from a root SSH session auto-detects the desktop user
(`$SUDO_USER`, or `--user NAME`) so the menu entry, dash pin and desktop icon
land in the right account.

## Burn-in safety

Stress testing can legitimately push your hardware to its limits; a compute card
run at a raised power cap can get hot *fast* (the MI210 used during development
heats ~1 °C/s at a 300 W cap in a workstation chassis). Keep the thermal guard
on, watch the live curve, and do not raise power caps unless you have verified
cooling. This software is provided as-is, without warranty of any kind.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python tests_core.py            # core engine regression (12 cases)
.venv/bin/python tools/guard_test.py      # thermal guard + burn-plan contract
.venv/bin/python tools/ux_check.py        # copy/contract checks (28 items)
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/gui_smoke.py
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/gui_shots.py --page all
```

`tools/mk_changelog.py` regenerates `CHANGELOG.md` from `toolbox/version.py`.
Probe fixtures (`probes/`) used by the offline test paths are hardware snapshots
and are intentionally not published.

## License

MIT — see [LICENSE](LICENSE).

---

## 中文说明

一个自包含的 Linux 硬件工具箱：硬件检测、带实时曲线与过热保护的烤机、基准测试、
工具依赖探测——一个原生 Qt 窗口全装下，另配一个命令行版。全程本地运行：不联网、
无遥测，只读检测不需要 root。

### 亮点

- **硬件总览**：主板 / CPU / 内存 / 磁盘 / 显卡 / PCI 自适应卡片，点卡片看全量详情
  （数据来自 `/sys`、`smartctl`、`nvme-cli`、`lscpu`、`dmidecode`）。
- **烤机 + 实时曲线**：CPU（stress-ng）、FPU、内存、磁盘（fio）、显卡；多源采样
  （CPU 占用、各温度探头、GPU 占用、磁盘 IO、可用内存）实时成图，整轮曲线可导出 CSV。
- **过热保护**：任何探头越线即自动停烤（探头 `crit − 2 ℃`、显卡固定 92 ℃ 上限、
  硬盘/CPU/无线各有类别默认，连续 3 秒才触发）。默认开启，关闭需二次确认。
- **按厂商选 GPU 负载**：NVIDIA 用 `gpu-burn`，Mesa 图形卡用 `glmark2`，
  MI210/MI50 这类没有显示管线的 AMD 计算卡用自带 HIP 烤机核
  （`tools/hip_burn.cu`，首次使用 `hipcc` 自动编译）。AMD 默认档是 rocBLAS
  FP16 矩阵乘循环（走 MFMA 矩阵核心），烤机同时校验显存/算力正确性。
- **基准测试**：CPU（sysbench matrixprod）、内存带宽、磁盘 IOPS/吞吐，一页报告
  （可导出 JSON / HTML）。
- **工具探测**：约 40 个工具按功能标注必备 / 推荐 / 可选，给出对应发行版的安装
  命令（可复制）；本工具从不自行安装任何东西。
- **离线模式**：指向一个探针快照目录即可全界面离线渲染（测试套件靠它，也适合给
  开不了机的机器做诊断）。
- **命令行版**：`python -m toolbox.cli info|bench|burn|tools|report|snapshot`。

### 运行要求

- Linux（在 Ubuntu 24.04 GNOME/Wayland 开发实测；X11 可用）
- Python ≥ 3.10（含 `python3-venv`）、PySide6（core 引擎零第三方依赖）
- 按需安装：`stress-ng`、`sysbench`、`fio`、`smartmontools`、`nvme-cli`、
  `glmark2` / `gpu-burn`；AMD 烤机需 ROCm（`hipcc` + rocBLAS）

### 安装运行

与上文 Install & run 相同；桌面图标：把 `tools/linux-toolbox.desktop` 里的
`Exec=` 改成你的 `.../tools/linux-toolbox.sh` 实际路径，再把该 `.desktop` 文件拷到
`~/.local/share/applications/`（中文系统为 `~/桌面`）并允许启动。启动脚本本身
自动定位自身目录，无需修改。

### 打包与无人值守安装

`bash tools/mk_deb.sh` 直接产出 `.deb`（只需 dpkg-deb ≥ 1.20，不需要 debhelper）；
安装到 `/opt`，提供 `linux-hardware-toolbox` 命令与应用菜单入口，venv 按用户
首启自建、上次被打断也能自愈续装。SSH 远程一条龙用
`bash tools/install.sh --system --pin`（自动识别桌面用户，`--desktop` 可再往
桌面放图标并标记可信，免右键“允许启动”）。

### 烤机安全

烤机会把硬件推到极限；解除功耗限制的计算卡升温可以非常快（开发实测的 MI210 在
300 W 功耗墙下约每秒升温 1 ℃）。请保持过热保护开启、盯住实时曲线，没验证过散热
就不要抬功耗墙。本软件按“原样”提供，不含任何明示或暗示的担保。

### 开发

见上文 Development 一节；`CHANGELOG.md` 由 `tools/mk_changelog.py` 从
`toolbox/version.py` 生成。测试用的 `probes/` 硬件快照涉及真实机器信息，有意不随仓库发布。

### 许可

MIT，见 [LICENSE](LICENSE)。
