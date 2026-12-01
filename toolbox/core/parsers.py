"""文本解析：把 /proc、/sys、lscpu、lsblk、smartctl 的输出转成结构化数据。纯标准库。

PCIe 链路（2026-11-28 重写）：新 probe 每行 10 字段
    slot|class|vendor:device|desc|cur_speed|cur_width|max_speed|max_width|driver|parent
旧快照（5 字段 `slot|desc|cur=.. xN|max=.. xN|drv=`）仍然能读，字段自动补齐。
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- 频率 / PCIe 格式化
def fmt_mhz(v) -> str:
    """MHz 一律取整显示（lscpu 的 1200.0000 → 1200）。"""
    try:
        return f"{float(v):,.0f}"
    except (TypeError, ValueError):
        return "-"


PCIE_PER_LANE_GBS = {2.5: 0.25, 5.0: 0.5, 8.0: 0.985, 16.0: 1.969, 32.0: 3.938, 64.0: 7.56}
PCIE_GEN = {2.5: "Gen1", 5.0: "Gen2", 8.0: "Gen3", 16.0: "Gen4", 32.0: "Gen5", 64.0: "Gen6"}


def pcie_gen(gts) -> str:
    try:
        f = float(gts)
    except (TypeError, ValueError):
        return "?"
    for k in (64.0, 32.0, 16.0, 8.0, 5.0, 2.5):
        if f >= k - 0.01:
            return PCIE_GEN[k]
    return "?"


def pcie_bw_gbs(gts, width):
    """近似带宽 GB/s = 每 lane 有效带宽 × 宽度。"""
    try:
        f, w = float(gts), int(width)
    except (TypeError, ValueError):
        return None
    per = next((PCIE_PER_LANE_GBS[k] for k in PCIE_PER_LANE_GBS if abs(f - k) < 0.01), None)
    if not per or w <= 0:
        return None
    return round(per * w, 2)


def fmt_link(gts, width) -> str:
    g, w = pcie_gen(gts), _to_i(width)
    if g == "?" or w <= 0:
        return "未知"
    bw = pcie_bw_gbs(gts, width)
    return f"{g} ×{w}" + (f" ≈{bw:.0f}GB/s" if bw and bw >= 1 else "")


PCI_CLASS_NAMES = {
    0x0604: "PCI 桥（插槽上行口）", 0x0600: "Host 桥（北桥）", 0x0601: "ISA 桥",
    0x0108: "NVMe 固态硬盘", 0x0107: "SAS/SATA 控制器", 0x0106: "SATA 控制器",
    0x0101: "IDE 控制器", 0x0100: "SCSI 控制器",
    0x0200: "有线网卡", 0x0207: "InfiniBand", 0x0280: "网络控制器",
    0x0300: "VGA 兼容显卡", 0x0301: "XGA 显卡", 0x0302: "3D 控制器", 0x0380: "显示控制器",
    0x0401: "多媒体/音频控制器", 0x0402: "通信音频", 0x0403: "显卡内置音频(HDMI/DP)",
    0x0500: "内存控制器", 0x0501: "闪存控制器",
    0x0607: "IPMI/卡片总线", 0x0780: "通信控制器", 0x0805: "SD 主控", 0x0880: "系统外设",
    0x0b40: "TBT 控制器", 0x0c03: "USB 控制器", 0x0c04: "FireWire", 0x0c05: "SMBus",
    0x0c09: "SATA/SMBus 混合", 0x0aff: "加密协处理器", 0x0ff00: "未分类",
}

_VENDOR_NOISE = (
    "Advanced Micro Devices, Inc. [AMD/ATI]", "Advanced Micro Devices, Inc. [AMD]",
    "NVIDIA Corporation", "SK海力士", "SK hynix", "Samsung Electronics",
    "KIOXIA Corporation", "Marvell Technology Group Ltd.", "Realtek Semiconductor Co., Ltd.",
    "Broadcom Inc. and/or its subsidiaries", "Lite-On Technology",
    "Intel Corporation Xeon E7 v3/Xeon E5 v3/Core i7", "Intel Corporation C610/X99 series chipset",
    "Intel Corporation 100 Series Chipset", "Intel Corporation",
    "C610/X99 series chipset", "100 Series Chipset",
)


_LSPCI_CLASS_CN = {
    "non-volatile memory controller": "NVMe 固态硬盘", "sata controller": "SATA 控制器",
    "raid bus controller": "RAID 控制器", "ide interface": "IDE 控制器",
    "vga compatible controller": "VGA 显卡", "display controller": "显示控制器",
    "3d controller": "3D 控制器", "audio device": "音频设备",
    "ethernet controller": "有线网卡", "network controller": "无线/网络设备",
    "usb controller": "USB 控制器", "smbus": "SMBus", "host bridge": "Host 桥",
    "pci bridge": "PCI 桥", "isa bridge": "ISA 桥", "system peripheral": "系统外设",
    "serial controller": "串口", "co-processors": "协处理器", "encryption controller": "加密协处理器",
    "communication controller": "通信控制器", "sd host controller": "SD 主控",
}


def short_desc(desc: str) -> str:
    """lspci 长串 → 能放进卡片的设备名。"""
    s = (desc or "").strip()
    head, tail = (s.split(":", 1) + [""])[:2] if ":" in s else (s, "")
    out = tail.strip()
    for v in _VENDOR_NOISE:
        out = out.replace(v, "")
    out = re.sub(r"\s+", " ", out).strip(" -:")
    out = re.sub(r"^(Device|rev|version)\s+\S+$", "", out).strip()
    if len(out) <= 3:                  # 尾部被厂商名/截断吃光了 → 用设备类别中文
        h = head.strip().lower()
        out = _LSPCI_CLASS_CN.get(h, "") or (head.strip() if len(head.strip()) <= 26 else "设备")
    return out or "设备"


def classify_pci(cls: int, desc: str = "", driver: str = "") -> str:
    """按 class 分类；老快照没有 class 时靠 lspci 描述 + 驱动兜底。"""
    base = (cls >> 8) & 0xFFFF if cls else 0
    d = desc or ""
    drv = driver or ""
    if base in (0x0604, 0x0600, 0x0601) or "bridge" in d.lower():
        return "bridge"
    if base in (0x0300, 0x0301, 0x0302, 0x0380) or drv in ("amdgpu", "i915", "xe", "nvidia", "nouveau") \
            or "VGA" in d or "Display controller" in d or "3D controller" in d:
        return "gpu"
    if base == 0x0108 or drv == "nvme" or "Non-Volatile" in d:
        return "nvme"
    if base in (0x0106, 0x0107, 0x0101, 0x0100) or "SATA" in d or "RAID bus" in d or "NVMe" in d:
        return "storage"
    if base in (0x0200, 0x0207, 0x0280) or "Ethernet" in d or "Network" in d:
        return "nic"
    if base in (0x0401, 0x0402, 0x0403) or drv.startswith("snd_") or "Audio device" in d:
        return "audio"
    return "other"


def _to_f(x):
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return 0.0


def _to_i(x):
    try:
        return int(str(x).strip())
    except (TypeError, ValueError):
        return 0


# 状态 → (中文, 语义色)
PCI_STATUS_TEXT = {
    "full": ("满速", "ok"),
    "speed_down": ("空闲降速", "dim"),
    "width_down": ("宽度降级", "bad"),
    "idle": ("未训练", "dim"),
    "unknown": ("未知", "dim"),
}
PCI_STATUS_HINT = {
    "full": "协商到设备上限，链路满速。",
    "speed_down": "速率低于设备上限：空闲省电降频属正常，烤机满载时复测才准。",
    "width_down": "通道数低于设备上限：多为插槽实际布线/接触/降规格，需要检查。",
    "idle": "链路未训练（桥接口或设备未上电）。",
    "unknown": "sysfs 未给出上限信息。",
}


def parse_pci_links(text: str) -> list[dict]:
    """sysfs PCIe 链路表（新旧两种格式都吃）。"""
    out = []
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if not ln or "|" not in ln:
            continue
        parts = ln.split("|")
        if len(parts) >= 10:
            slot, cls_s, pci_id, desc = parts[0], parts[1], parts[2], parts[3]
            nums, driver, parent = parts[4:8], parts[8], parts[9]
            try:
                cls = int(cls_s, 16)
            except ValueError:
                cls = 0
        elif len(parts) >= 5:                       # 旧快照
            def grab(s, pat):
                m = re.search(pat, s or "")
                return m.group(1) if m else ""
            nums = [grab(parts[2], r"([\d.]+)\s*GT/s"), grab(parts[2], r"x(\d+)"),
                    grab(parts[3], r"([\d.]+)\s*GT/s"), grab(parts[3], r"x(\d+)")]
            slot, cls, pci_id, desc = parts[0], 0, "", parts[1] or ""
            driver, parent = (parts[4] or "").replace("drv=", "").strip(), ""
        else:
            continue
        d = {"slot": slot.strip(), "class": cls, "pci_id": pci_id.strip(),
             "desc": desc.strip(), "driver": driver.strip(), "parent": parent.strip(),
             "cur_speed": _to_f(nums[0]), "cur_width": _to_i(nums[1]),
             "max_speed": _to_f(nums[2]), "max_width": _to_i(nums[3])}
        d["cur_gbs"] = pcie_bw_gbs(d["cur_speed"], d["cur_width"])
        d["max_gbs"] = pcie_bw_gbs(d["max_speed"], d["max_width"])
        d["cur_text"] = fmt_link(d["cur_speed"], d["cur_width"])
        d["max_text"] = fmt_link(d["max_speed"], d["max_width"])
        d["base_class"] = (cls >> 8) & 0xFFFF if cls else 0
        d["class_name"] = PCI_CLASS_NAMES.get(d["base_class"], "")
        d["kind"] = classify_pci(cls, d["desc"], d["driver"])
        # 宽度降级=布线/接触问题；只是速率低=空闲省电降频（正常，别报红）
        if d["max_speed"] <= 0 or d["max_width"] <= 0:
            d["status"] = "unknown"
        elif d["cur_width"] <= 0 or d["cur_speed"] <= 0:
            d["status"] = "idle"
        elif 0 < d["cur_width"] < d["max_width"]:
            d["status"] = "width_down"
        elif d["cur_speed"] < d["max_speed"] - 0.01:
            d["status"] = "speed_down"
        else:
            d["status"] = "full"
        d["name"] = short_desc(d["desc"])
        out.append(d)
    return out


# ---------------------------------------------------------------- CPU
def parse_lscpu(text: str) -> dict:
    """lscpu → dict。未识别的键全部留在 raw 里给详情页用。

    注意：lscpu 的键带空格/括号（"Core(s) per socket"、"CPU max MHz"），
    统一把空格换成下划线再匹配，否则整表都读不出来。
    """
    d: dict = {"raw": {}}
    for ln in (text or "").splitlines():
        if ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        k = re.sub(r"\s+", "_", k.strip().lower())
        v = v.strip()
        d["raw"][k] = v
        try:
            if k == "model_name":
                d["model"] = v
            elif k == "vendor_id":
                d["vendor"] = v
            elif k == "architecture":
                d["arch"] = v
            elif k in ("cpu(s)", "cpus"):
                d["cpus"] = int(v)
            elif k in ("thread(s)_per_core", "threads_per_core"):
                d["threads_per_core"] = int(v)
            elif k in ("core(s)_per_socket", "cores_per_socket"):
                d["cores_per_socket"] = int(v)
            elif k in ("socket(s)", "sockets"):
                d["sockets"] = int(v)
            elif k in ("cpu_max_mhz", "cpu_max_hz"):
                d["max_mhz"] = round(float(v))
            elif k in ("cpu_min_mhz", "cpu_min_hz"):
                d["min_mhz"] = round(float(v))
            elif k == "cpu_op_mode":
                d["bitness"] = v
            elif k == "l1d_cache":
                d["cache_l1d"] = v
            elif k == "l1i_cache":
                d["cache_l1i"] = v
            elif k == "l2_cache":
                d["cache_l2"] = v
            elif k == "l3_cache":
                d["cache_l3"] = v
            elif k == "virtualization":
                d["virt"] = v
            elif k in ("numa_node(s)", "numa_nodes"):
                d["numa"] = _to_i(v)
                d["numa_nodes"] = v
            elif k.startswith("vulnerabilit"):
                d.setdefault("vulnerabilities", {})[k.replace("_", " ").title().replace("Vulnerability", "漏洞")] = v
            elif k == "flags":
                want = {"avx": "avx", "avx2": "avx2", "avx512f": "avx512", "aes": "aes",
                        "sse4_2": "sse4.2", "fma3": "fma", "vmx": "vt-x", "svm": "amd-v",
                        "sgx": "sgx", "amx_tile": "amx", "avx512_vnni": "vnni"}
                d["flags_wanted"] = " ".join(sorted({want[t] for t in v.split() if t in want}))
                d["flags_all"] = v.split()
        except ValueError:
            pass
    d.setdefault("sockets", 1)
    d["physical_cores"] = (d.get("sockets") or 1) * (d.get("cores_per_socket") or 0)
    return d


def parse_lscpu_e(text: str) -> list[dict]:
    """lscpu -e=CPU,CORE,SOCKET,NODE → 拓扑表（数物理核/查 NUMA 用）。"""
    rows, header = [], []
    for ln in (text or "").splitlines():
        parts = ln.split()
        if not parts:
            continue
        if parts[0].upper() == "CPU":
            header = [p.upper() for p in parts]
            continue
        if not parts[0].isdigit():
            continue
        row = {"cpu": int(parts[0])}
        for i, name in enumerate(header):
            if i < len(parts) and parts[i].isdigit():
                row[name.lower()] = int(parts[i])
        rows.append(row)
    return rows


def parse_kv_lines(text: str) -> dict:
    """`k: v` / `k = v` 混排（cpufreq、cpu_vuln 等段）。"""
    out = {}
    for ln in (text or "").splitlines():
        m = re.match(r"([^=:\n]+?)\s*[=:]\s*(.*)$", ln.strip())
        if m and m.group(1).strip():
            out[m.group(1).strip()] = m.group(2).strip()
    return out


def parse_cpufreq_cur(text: str) -> list[int]:
    """cpufreq_cur 段：`cpu0 1200000` → [kHz]。"""
    out = []
    for ln in (text or "").splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].isdigit():
            out.append(int(parts[1]))
    return out


# ---------------------------------------------------------------- 内存
def parse_meminfo(text: str) -> dict:
    """`cat /proc/meminfo; free -b` 混合段：统一按 kB 记（free -b 的行名不冲突时忽略）。"""
    d = {}
    for ln in (text or "").splitlines():
        m = re.match(r"(\w+):\s+(\d+)", ln)
        if m:
            d[m.group(1)] = int(m.group(2))    # kB
    return d


def parse_free_h(text: str) -> dict:
    d = {}
    for ln in (text or "").splitlines():
        parts = ln.split()
        if not parts:
            continue
        if parts[0].startswith("Mem"):
            d["total_h"] = parts[1]
            d["avail_h"] = parts[6] if len(parts) > 6 else "?"
        elif parts[0].startswith("Swap"):
            d["swap_total_h"] = parts[1]
            d["swap_used_h"] = parts[2] if len(parts) > 2 else "?"
    return d


def parse_dmidecode(text: str) -> dict:
    """dmidecode（memory / bios / system / baseboard / slot 段）。

    块的类型名在 `Handle ...` 的**下一行**，别拿首行判断。
    """
    out = {"mem_sticks": [], "bios": {}, "system": {}, "baseboard": {}, "slots": []}
    for b in re.split(r"\n(?=Handle )", text or ""):
        kv = {}
        for ln in b.splitlines():
            if ":" in ln and not ln.startswith("Handle "):
                k, v = ln.split(":", 1)
                if v.strip():
                    kv[k.strip()] = v.strip()
        lines = b.split("\n", 2)
        btype = lines[1].strip() if len(lines) > 1 else ""
        if btype == "Memory Device" or kv.get("Memory Technology"):
            size = kv.get("Size", "")
            if not size or "No Module" in size:
                continue
            out["mem_sticks"].append({
                "size": size, "type": kv.get("Type", ""),
                "speed": kv.get("Speed", ""),
                "cfg_speed": kv.get("Configured Memory Speed", kv.get("Configured Clock Speed", "")),
                "vendor": kv.get("Manufacturer", ""), "pn": kv.get("Part Number", ""),
                "rank": kv.get("Total Width", ""), "locator": kv.get("Locator", ""),
                "bank": kv.get("Bank Locator", ""), "form": kv.get("Form Factor", ""),
                "voltage": kv.get("Configured Voltage", ""),
                "manufacturer": kv.get("Manufacturer", "")})   # 老字段名兼容
        elif "BIOS Information" in btype:
            out["bios"] = {"vendor": kv.get("Vendor", ""), "version": kv.get("Version", ""),
                           "release": kv.get("Release Date", ""), "rom": kv.get("ROM Size", "")}
        elif "System Information" in btype:
            out["system"] = {"manufacturer": kv.get("Manufacturer", ""),
                             "product": kv.get("Product Name", ""), "version": kv.get("Version", ""),
                             "serial": kv.get("Serial Number", ""), "sku": kv.get("SKU Number", "")}
        elif "Base Board Information" in btype:
            out["baseboard"] = {"manufacturer": kv.get("Manufacturer", ""),
                                "product": kv.get("Product Name", ""), "version": kv.get("Version", "")}
        elif "System Slot Information" in btype:
            w, s = kv.get("Maximum Link Width", ""), kv.get("Maximum Link Speed", "")
            out["slots"].append({"slot": kv.get("Slot Designation", kv.get("Slot Identifier", "")),
                                 "type": kv.get("Slot Type", ""), "length": kv.get("Slot Length", ""),
                                 "bus_width": kv.get("Data Bus Width", ""),
                                 "usage": kv.get("Current Usage", ""),
                                 "max_link": f"{w} / {s}" if w and s else (w or "")})
    return out


def parse_dmidecode_memory(text: str) -> list[dict]:
    """旧接口名：只要内存条列表。"""
    return parse_dmidecode(text)["mem_sticks"]


def parse_dmidecode_cpu(text: str) -> dict:
    kv = {}
    for ln in (text or "").splitlines():
        if ":" in ln and not ln.startswith("Handle "):
            k, v = ln.split(":", 1)
            if v.strip():
                kv[k.strip()] = v.strip()
    return {"manufacturer": kv.get("Manufacturer", ""),
            "model": re.sub(r"\(C\)|\(R\)", "", kv.get("Version", "")).strip(),
            "socket": kv.get("Socket Designation", ""), "family": kv.get("Family", ""),
            "core_count": kv.get("Core Count", ""), "thread_count": kv.get("Thread Count", ""),
            "max_speed": kv.get("Max Speed", ""), "current_speed": kv.get("Current Speed", ""),
            "l1": kv.get("L1 Cache", ""), "l2": kv.get("L2 Cache", ""), "l3": kv.get("L3 Cache", ""),
            "upgrade": kv.get("Upgrade", ""), "flags": kv.get("Flag", "")}


# ---------------------------------------------------------------- GPU
GPU_NAME_BY_ID = {
    "1002:73A1": "Radeon PRO V620", "1002:6649": "FirePro W5100",
    "1002:67CF": "Radeon Pro WX 8200", "1002:740E": "RX 6800/6900",
    "1002:744C": "RX 7900 系", "1002:755F": "RX 9070 XT",    "1002:66A1": "Instinct MI50/60", "1002:740F": "Instinct MI210/250",
    "10DE:2204": "RTX A5000", "10DE:2B85": "RTX 50 系",
}


def gpu_name(pci_id: str) -> str:
    return GPU_NAME_BY_ID.get((pci_id or "").upper(), pci_id or "未知显卡")


def parse_drm_cards(text: str) -> list[dict]:
    """drm_cards 段：`[ card0 ] uevent...` + 缩进 vram/busy/link 行。

    只保留真实 PCI 显卡：VM 合成显示设备（hyperv_drm/virtio-gpu 等）uevent 没有
    PCI_ID、vram 文件 cat 出来是空串（2026-12-01 MI210 直通 VM 实测 TypeError）。
    """
    cards, cur = [], None
    for ln in (text or "").splitlines():
        m = re.match(r"\[\s*(card\d+)\s*\]\s*(.*)", ln)
        if m:
            cur = {"card": m.group(1)}
            for kv in re.finditer(r"(\w+)=([^\s]+)", m.group(2)):
                cur[kv.group(1)] = kv.group(2)
            cards.append(cur)
            continue
        if cur is not None and ln.strip().startswith(("vram_total", "busy", "link")):
            for kv in re.finditer(r'(\w+)=("?)([^"\s]*)\2', ln):
                v = kv.group(3)
                cur[kv.group(1)] = int(v) if v.lstrip("-").isdigit() else v
    out = []
    for c in cards:
        vram_total, vram_used = c.get("vram_total"), c.get("vram_used")
        if not c.get("PCI_ID") and not isinstance(vram_total, int):
            continue
        c["name"] = gpu_name(c.get("PCI_ID", ""))
        if isinstance(vram_total, int):
            c["vram_gb"] = round(vram_total / 1024 ** 3, 1)
        if isinstance(vram_used, int):
            c["vram_used_gb"] = round(vram_used / 1024 ** 3, 1)
        out.append(c)
    return out


def parse_drm_connectors(text: str) -> dict:
    out: dict[str, list[dict]] = {}
    for ln in (text or "").splitlines():
        m = re.match(r"(\S+?)\s+status=(\S+)\s+enabled=(\S+)\s+modes=\[(.*?)\]", ln.strip())
        if not m:
            continue
        card, conn = m.group(1).split("-", 1)
        modes = [x for x in m.group(4).split() if x]

        def _area(s):
            try:
                w, h = s.split("x")[:2]
                return int(w) * int(h)
            except ValueError:
                return 0
        out.setdefault(card, []).append({"connector": conn, "status": m.group(2),
                                         "enabled": m.group(3), "modes": modes,
                                         "max_mode": max(modes, key=_area) if modes else ""})
    return out


def parse_hwmon_dump(text: str) -> list[dict]:
    """hwmon_dump 段 → [{"hwmon","name","idx","dev","sensors","labels"}]

    同名芯片（多张 amdgpu）按出现顺序编号 idx=0/1/...，与 monitor 实时枚举顺序一致。
    单位换算：temp→℃，power/energy→W/J，curr/in→A/V，fan→RPM；max/crit/cap 同规则。
    """
    out, seen = [], {}
    for chunk in re.split(r"\n(?=### )", text or ""):
        m = re.match(r"### (\S+) name=(\S+)(?: dev=(\S+))?", chunk)
        if not m:
            continue
        name, dev = m.group(2), (m.group(3) or "")
        idx = seen.get(name, -1) + 1
        seen[name] = idx
        raw, labels = {}, {}
        for ln in chunk.splitlines():
            mm = re.match(r"\s+([a-z_0-9]+)=(\d+)\s*$", ln)
            if not mm:
                continue
            k, v = mm.group(1), int(mm.group(2))
            if k.endswith("_label"):
                labels[k[:-6]] = v
                continue
            raw[k] = v
        nice = {}
        for k, v in raw.items():
            kind = k.rsplit("_", 1)[0]
            if kind.startswith(("power", "energy")):
                nice[k] = round(v / 1e6, 3)
            elif kind.startswith(("temp", "curr", "in")):
                nice[k] = round(v / 1000.0, 3)
            else:
                nice[k] = float(v)
        out.append({"hwmon": m.group(1), "name": name, "idx": idx, "dev": dev,
                    "sensors": nice, "labels": labels})
    return out


# ---------------------------------------------------------------- 杂项
def parse_block_queue(text: str) -> dict:
    """block_queue 段：`nvme0n1 rot=0 sched=[none] mq-deadline` → {dev: {...}}"""
    out = {}
    for ln in (text or "").splitlines():
        m = re.match(r"(\S+)\s+rot=(\d)\s+sched=(.*)$", ln.strip())
        if not m:
            continue
        raw = m.group(3).strip()
        cur = re.search(r"\[([\w-]+)\]", raw)
        out[m.group(1)] = {"rotational": m.group(2) == "1",
                           "scheduler": cur.group(1) if cur else "",
                           "available": re.sub(r"[\[\]]", "", raw).split()}
    return out


def parse_thermal(text: str) -> dict:
    """thermal 段：`x86_pkg_temp=39000` → {name: ℃}"""
    out = {}
    for ln in (text or "").splitlines():
        m = re.match(r"(\S+?)=([\d.]+)", ln.strip())
        if m:
            out[m.group(1)] = float(m.group(2)) / 1000.0
    return out


def parse_nvme_sys(text: str) -> dict:
    """nvme_sys 段：`[ nvme0 ] model=... fw=... serial=...`（免 root 可读）"""
    out = {}
    for m in re.finditer(r"\[\s*(nvme\d+)\s*\]\s*(.*)", text or ""):
        info = {kv.group(1): kv.group(2) for kv in re.finditer(r"(\w+)=([^\s]*)", m.group(2))}
        if info:
            out[m.group(1)] = info
    return out


def parse_powercap(text: str) -> list[dict]:
    out = []
    for ln in (text or "").splitlines():
        m = re.match(r"(\S+)\s+(.*)", ln.strip())
        if not m:
            continue
        info = {"zone": m.group(1)}
        for kv in re.finditer(r"(\w+)=([^\s]*)", m.group(2)):
            info[kv.group(1)] = kv.group(2)
        if info.get("name"):
            out.append(info)
    return out


def parse_numa(text: str) -> list[dict]:
    nodes = []
    for ln in (text or "").splitlines():
        m = re.match(r"node\s+(\d+)\s+(cpus|size|free)\s*:\s*(.*)", ln.strip())
        if not m:
            m2 = re.match(r"available:\s*(.*)", ln.strip())
            if m2:
                nodes.append({"summary": m2.group(1)})
            continue
        idx = int(m.group(1))
        while len(nodes) <= idx:
            nodes.append({"node": len(nodes)})
        nodes[idx][m.group(2)] = m.group(3).strip()
    return [n for n in nodes if n]


def parse_uptime(text: str) -> dict:
    d = {}
    m = re.search(r"up\s+(.+?),\s+\d+:\d+", text or "")
    if m:
        d["uptime"] = m.group(1).strip()
    m = re.search(r"load average:\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)", text or "")
    if m:
        d["load1"], d["load5"], d["load15"] = m.group(1), m.group(2), m.group(3)
    return d


def parse_sensors_cmd(text: str) -> dict:
    """`sensors -u` → {chip: {label: 值}}（fallback 通道）"""
    out, chip = {}, None
    for ln in (text or "").splitlines():
        if ln and not ln[0].isspace() and ln.rstrip().endswith(":"):
            chip = ln.strip().rstrip(":")
            out[chip] = {}
            continue
        if chip is None:
            continue
        m = re.match(r"\s+([\w.]+):\s+([\d.]+)", ln)
        if m:
            out[chip][m.group(1)] = float(m.group(2))
    return out


def parse_tools_matrix(text: str) -> dict:
    d = {}
    for ln in (text or "").splitlines():
        m = re.match(r"(OK|MISS)\s+(\S+)", ln.strip())
        if m:
            d[m.group(2)] = m.group(1) == "OK"
    return d


def parse_os_release(text: str) -> dict:
    d = {}
    for ln in (text or "").splitlines():
        m = re.match(r"(\w+)=\"?([^\"\n]*)\"?", ln)
        if m:
            d[m.group(1)] = m.group(2)
    return d


# ---------------------------------------------------------------- 磁盘
def parse_smart(body: str) -> dict:
    """一段 smartctl 输出 → 关键项。**解析不到就返回空 dict，绝不编造健康值。**"""
    d: dict = {}
    if not body or "command not found" in body or "未找到命令" in body:
        return {}
    pats = {
        "model_family": r"Model Family:\s*(.+)",
        "device_model": r"Device Model:\s*(.+)|Product:\s*(.+)|Model Number:\s*(.+)",
        "serial": r"Serial [Nn]umber:\s*(\S+)",
        "firmware": r"Firmware Version:\s*(\S+)|Firmware Rev:\s*(\S+)",
        "smart_status": r"SMART overall-health[^\n:]*:\s*(\w+)",
        "temp_c": r"Temperature_Celsius\s+\S+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+(\d+)"
                  r"|Temperature[^\n]*?:\s*(\d+)\s*C",
        "temp_max": r"Temperature_Celsius.*?\(Min/Max\s+(\d+)/",
        "hours": r"Power_On_Hours\s+\S+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+([\d,]+)"
                 r"|Power On Hours:\s*([\d,]+)",
        "power_cycles": r"Power_Cycle_Count\s+\S+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+([\d,]+)"
                        r"|Power Cycles:\s*([\d,]+)",
        "wear": r"Percentage Used:\s*(\d+)%?|Percent Used:\s*(\d+)",
        "media_errors": r"Media and Data Integrity Errors:\s*([\d,]+)",
        "reallocated": r"Reallocated_Sector_Ct\s+\S+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+([\d,]+)",
        "unsafe": r"Unsafe Shutdowns:\s*([\d,]+)",
        "spare_pct": r"Available_Spare\s+\S+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+[\d-]+\s+([\d,]+)",
    }
    for key, pat in pats.items():
        m = re.search(pat, body)
        if m:
            val = next((g for g in m.groups() if g), "")
            d[key] = val.strip().replace(",", "")
    if d.get("wear"):
        d["life_used"] = d["wear"]
    st = (d.get("smart_status") or "").upper()
    if st:
        d["healthy"] = "PASSED" if st.startswith(("PASSED", "YES", "OK")) else "FAILED"
    d.pop("smart_status", None)
    if "No Errors Logged" in body:
        d["error_log"] = "无错误日志"
    return d


def parse_smart_all(text_smart_all: str, text_nvme_cli: str = "") -> list[dict]:
    """smart_all + nvme_cli 两段合并 → [{"dev":"/dev/nvme0n1", ...}]。没真数据的盘不进表。"""
    disks: dict[str, dict] = {}
    for chunk in re.split(r"\n(?=##### DISK )", text_smart_all or ""):
        m = re.match(r"##### DISK (\S+)", chunk)
        if not m:
            continue
        p = parse_smart(chunk)
        if p:
            disks.setdefault(m.group(1), {}).update(p)
    for chunk in re.split(r"\n(?=##### /dev/)", text_nvme_cli or ""):
        m = re.match(r"##### (\S+)", chunk)
        if not m:
            continue
        if "command not found" in chunk or "未找到命令" in chunk:
            continue                    # nvme-cli 没装/没权限：别把报错文本当字段解析
        kv = {}
        for ln in chunk.splitlines():
            mm = re.match(r"\s*([A-Za-z][\w .()+/-]*?)\s*:\s*(.+)", ln)
            if mm:
                kv[mm.group(1).strip().lower().replace(" ", "_")] = mm.group(2).strip()
        if not kv:
            continue
        p = {}

        def digits(key):
            return re.sub(r"[^0-9.]", "", kv.get(key, ""))
        if "critical_warning" in kv:
            parts = kv["critical_warning"].split()
            if parts:  # nvme 字段存在但值为空时不许炸（2026-12-01 MI210 VM 同类坑预防）
                p["healthy"] = "PASSED" if parts[0] == "0" else f"警告({kv['critical_warning']})"
        if digits("temperature"):
            p["temp_c"] = int(float(digits("temperature")))
        if digits("available_spare"):
            p["spare_pct"] = int(float(digits("available_spare")))
        if digits("percentage_used"):
            p["life_used"] = digits("percentage_used").split(".")[0]
            p.setdefault("spare_pct", max(0, 100 - int(p["life_used"] or 0)))
        for src, dst in (("power_on_hours", "hours"), ("media_errors", "media_errors"),
                         ("unsafe_shutdowns", "unsafe"), ("num_error_log_entries", "error_log_entries")):
            if digits(src):
                p[dst] = digits(src).split(".")[0]
        for src, dst in (("firmware", "firmware"), ("model_number", "device_model"),
                         ("serial_number", "serial")):
            if kv.get(src):
                p[dst] = kv[src]
        for src, dst in (("data_units_read", "host_reads_tb"), ("data_units_written", "host_writes_tb")):
            if digits(src):
                p[dst] = round(float(digits(src)) * 1000 * 512 / 1e12, 2)
        if p:
            disks.setdefault(m.group(1), {}).update(p)
    for dev, d in disks.items():
        d["dev"] = dev
    return list(disks.values())


def parse_lsblk_all(text: str) -> list[dict]:
    """lsblk -P 全部行（含分区/loop）。"""
    rows = []
    for ln in (text or "").splitlines():
        if 'NAME="' not in ln:
            continue
        d = {m.group(1): m.group(2) for m in re.finditer(r'(\w+)="([^"]*)"', ln)}
        if d:
            d["rotational"] = d.get("ROTA") == "1"
            rows.append(d)
    return rows


def parse_lsblk(text: str) -> list[dict]:
    """只要 TYPE=disk 的整盘。"""
    disks = [d for d in parse_lsblk_all(text) if d.get("TYPE") == "disk"]
    disks.sort(key=lambda x: x.get("NAME", ""))
    return disks


def parse_mounts(text: str) -> list[dict]:
    out = []
    for ln in (text or "").splitlines():
        parts = ln.split()
        if len(parts) < 7 or parts[0] == "Filesystem":
            continue
        out.append({"fs": parts[0], "type": parts[1], "size": parts[2], "used": parts[3],
                    "avail": parts[4], "pct": parts[5], "mount": " ".join(parts[6:])})
    return out


def _int(v, default=0):
    try:
        return int(str(v).replace(",", "").strip())
    except Exception:
        return default
