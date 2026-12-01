"""工具探测 + 安装映射：工具箱的「缺什么装什么」。"""
from __future__ import annotations

# name -> (probe, 中文名, {pkg mgr: 包名}, 分组)
TOOL_DB = {
    "stress-ng":  ("stress-ng",  "CPU/内存烤机",      {"apt": "stress-ng", "dnf": "stress-ng", "pacman": "stress-ng"}, "烤机"),
    "sysbench":   ("sysbench",   "CPU 基准测试",          {"apt": "sysbench", "dnf": "sysbench", "pacman": "sysbench"}, "基准测试"),
    "fio":        ("fio",        "磁盘基准测试",          {"apt": "fio", "dnf": "fio", "pacman": "fio"}, "基准测试"),
    "smartctl":   ("smartctl",   "磁盘健康 SMART",    {"apt": "smartmontools", "dnf": "smartmontools", "pacman": "smartmontools"}, "信息"),
    "nvme":       ("nvme",       "NVMe 命令",         {"apt": "nvme-cli", "dnf": "nvme-cli", "pacman": "nvme-cli"}, "信息"),
    "memtester":  ("memtester",  "内存稳定性",        {"apt": "memtester", "dnf": "memtester", "pacman": "memtester"}, "烤机"),
    "iperf3":     ("iperf3",     "网络带宽",          {"apt": "iperf3", "dnf": "iperf3", "pacman": "iperf3"}, "网络"),
    "glmark2":    ("glmark2",    "OpenGL 基准测试",       {"apt": "glmark2", "dnf": "glmark2", "pacman": "glmark2"}, "GPU"),
    "vkmark":     ("vkmark",     "Vulkan 基准测试",       {"apt": "vkmark", "dnf": "vkmark", "pacman": "vkmark"}, "GPU"),
    "radeontop":  ("radeontop",  "AMD GPU 占用",      {"apt": "radeontop", "dnf": "radeontop", "pacman": "radeontop"}, "GPU"),
    "sensors":    ("sensors",    "lm-sensors",        {"apt": "lm-sensors", "dnf": "lm_sensors", "pacman": "lm_sensors"}, "信息"),
    "dmidecode":  ("dmidecode",  "主板/SPD 信息",     {"apt": "dmidecode", "dnf": "dmidecode", "pacman": "dmidecode"}, "信息"),
    "turbostat":  ("turbostat",  "Intel 功耗频率",    {"apt": "linux-tools-common", "dnf": "kernel-tools", "pacman": None}, "信息"),
    "cpupower":   ("cpupower",   "调频工具",          {"apt": "linux-cpupower", "dnf": "kernel-tools", "pacman": "cpupower"}, "信息"),
    "gpu-burn":   ("gpu-burn",   "GPU 烤机",          {"apt": "gpu-burn", "dnf": "gpu-burn", "pacman": "gpu-burn"}, "烤机"),
    "gcc":        ("gcc",        "编译 STREAM 基准",    {"apt": "gcc", "dnf": "gcc", "pacman": "gcc"}, "基准测试"),
    "vulkaninfo": ("vulkaninfo", "Vulkan GPU 枚举",    {"apt": "vulkan-tools", "dnf": "vulkan-tools", "pacman": "vulkan-tools"}, "GPU"),
}


def detect(src) -> dict:
    mgr = None
    for m in ("apt-get", "dnf", "pacman"):
        if src.has(m):
            mgr = m
            break
    rows = []
    for name, (probe, cn, pkgs, group) in TOOL_DB.items():
        present = src.has(probe)
        rows.append({"tool": name, "cn": cn, "group": group, "present": present,
                     "package": pkgs.get(mgr, "") if mgr else ""})
    return {"pkg_manager": mgr or "?", "tools": rows}


def install_cmd(mgr: str, missing: list[str]) -> str:
    mgr = (mgr or "").replace("-get", "").replace("-y", "")  # detect() 给的是 "apt-get"，这里统一短名
    names = [TOOL_DB[t][2].get(mgr) for t in missing if TOOL_DB[t][2].get(mgr)]
    if mgr == "apt":
        return "sudo apt-get update && sudo apt-get install -y " + " ".join(names)
    if mgr == "dnf":
        return "sudo dnf install -y " + " ".join(names)
    if mgr == "pacman":
        return "sudo pacman -S --noconfirm " + " ".join(names)
    return ""


# 按显卡厂商才算「本机相关」的工具：不相关时不进启动缺失清单
# （2026-12-01 MI210 直通 VM：AMD 机器被启动弹窗逼着装 NVIDIA 的 gpu-burn）
VENDOR_GATED_TOOLS = {
    "gpu-burn": lambda vendors: "0x10de" in vendors,
}


def gpu_vendors(src) -> set[str]:
    txt = src.cmd("gpu_vendors", ["bash", "-c", "cat /sys/class/drm/card*/device/vendor 2>/dev/null"])
    return {t.strip().lower() for t in (txt or "").split() if t.strip()}


def key_tool_relevant(tool: str, vendors: set[str]) -> bool:
    fn = VENDOR_GATED_TOOLS.get(tool)
    return True if fn is None else bool(fn(vendors))
