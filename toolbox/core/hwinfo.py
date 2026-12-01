"""硬件信息汇总：一个 collector 管一个对象，字段宁多勿缺。

live（Linux 真机）/ fixture（离线快照）都走 Source，解析全在 parsers。
detail(kind, ident, src, rep) = 总览页点卡片弹出的详情页数据。
"""
from __future__ import annotations

import re

from . import parsers as P

# hwmon 芯片名 → 传感器归属（过热保护按类给默认上限）
_TEMP_KIND = {"coretemp": "cpu", "k10temp": "cpu", "k8temp": "cpu", "zenpower": "cpu",
              "amdgpu": "gpu", "i915": "gpu", "nvme": "disk", "ahci": "disk",
              "acpitz": "soc", "iwlwifi_1": "wireless", "mt7615_wmac": "wireless",
              "uvcvideo": "other", "nvme_aspm": "disk"}


def temp_kind(chip_or_key: str) -> str:
    n = (chip_or_key or "").lower()
    for k, v in _TEMP_KIND.items():
        if n.startswith(k) or f".{k}" in n:
            return v
    return "other"


def _f(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- sysfs 采集命令（与 probe 脚本口径一致）
_PCI_LINK_CMD = (
    'for d in /sys/bus/pci/devices/*/; do [ -e "$d/current_link_speed" ] || continue; '
    's=$(basename "$d"); '
    'echo "$s|$(cat $d/class 2>/dev/null)|$(cat $d/vendor 2>/dev/null | sed s/0x//):'
    '$(cat $d/device 2>/dev/null | sed s/0x//)|$(lspci -s $s 2>/dev/null | cut -d\' \' -f2-)|'
    '$(cat $d/current_link_speed 2>/dev/null)|$(cat $d/current_link_width 2>/dev/null)|'
    '$(cat $d/max_link_speed 2>/dev/null)|$(cat $d/max_link_width 2>/dev/null)|'
    '$(basename $(readlink "$d/driver" 2>/dev/null) 2>/dev/null)|'
    '$(basename $(dirname $(readlink -f "$d")) 2>/dev/null)"; done')

_GPU_EXTRA_CMD = (
    'for c in /sys/class/drm/card[0-9]*; do case "$c" in *-*) continue;; esac; '
    'n=$(basename $c); echo "[ $n ]"; '
    'for f in vbios_version bios_date pp_dpm_sclk pp_dpm_mclk pp_force_powercap serial_number; do '
    '[ -e "$c/device/$f" ] && echo "  $f=$(cat "$c/device/$f" 2>/dev/null | tr \'\\n\' \' \' | cut -c1-150)"; done; done')

_HWMON_CMD = (
    'for h in /sys/class/hwmon/hwmon*; do [ -d "$h" ] || continue; '
    'echo; echo "### $(basename $h) name=$(cat $h/name 2>/dev/null) dev=$(readlink -f "$h/device" 2>/dev/null)"; '
    'for f in label temp*_input temp*_label temp*_max temp*_crit power*_input power*_max power*_cap '
    'energy*_input curr*_input in*_input fan*_input fan*_min fan*_max pwm1; do for g in "$h"/$f; do [ -e "$g" ] && '
    'echo "  $(basename "$g" | sed \'s/[0-9]*$//\')$( [[ "$g" =~ ([0-9]+)$ ]] && echo "${BASH_REMATCH[1]}")='
    '$(cat "$g" 2>/dev/null | tr -d \'\\n\')"; done; done; done')

_DRM_CMD = (
    'for c in /sys/class/drm/card[0-9]*; do case "$c" in *-*) continue;; esac; '
    'echo "[ $(basename $c) ] $(cat $c/device/uevent 2>/dev/null | tr \'\\n\' \' \')"; '
    'echo "  vram_total=$(cat $c/device/mem_info_vram_total 2>/dev/null) '
    'vram_used=$(cat $c/device/mem_info_vram_used 2>/dev/null) '
    'busy=$(cat $c/device/gpu_busy_percent 2>/dev/null) '
    'linkspeed=\\"$(cat $c/device/current_link_speed 2>/dev/null)\\" '
    'linkw=$(cat $c/device/current_link_width 2>/dev/null)"; done')

_CONN_CMD = (
    'for con in /sys/class/drm/card*-*/; do [ -d "$con" ] || continue; '
    'echo "$(basename $con) status=$(cat $con/status 2>/dev/null) enabled=$(cat $con/enabled 2>/dev/null) '
    'modes=[$(head -c 60 "$con/modes" 2>/dev/null | tr \'\\n\' \' \')]"; done')

_CPUFREQ_CMD = ('for f in /sys/devices/system/cpu/cpu0/cpufreq/*; do [ -f "$f" ] && '
                'echo "$(basename $f): $(cat $f 2>/dev/null | tr \'\\n\' \' \')"; done')

_CPUFREQ_CUR_CMD = ('for c in /sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq; do '
                    'echo "$(basename $(dirname $(dirname $c))) $(cat $c 2>/dev/null)"; done')

_VULN_CMD = ('for v in /sys/devices/system/cpu/vulnerabilities/*; do '
             'echo "$(basename $v) = $(cat $v 2>/dev/null)"; done')

_NVME_SYS_CMD = ('for n in /sys/class/nvme/nvme*; do [ -d "$n" ] || continue; '
                 'echo "[ $(basename $n) ] model=$(cat $n/model 2>/dev/null | tr -s \' \') '
                 'fw=$(cat $n/fw_rev 2>/dev/null) serial=$(cat $n/serial 2>/dev/null | tr -s \' \')"; done')

_QUEUE_CMD = ('for b in /sys/block/*/; do echo "$(basename $b) rot=$(cat $b/queue/rotational 2>/dev/null) '
              'nr_requests=$(cat $b/queue/nr_requests 2>/dev/null) '
              'read_ahead_kb=$(cat $b/queue/read_ahead_kb 2>/dev/null) '
              'sched=[$(cat $b/queue/scheduler 2>/dev/null)]"; done')

_SMART_CMD = ('for d in $(lsblk -dnpo NAME); do case "$d" in */nvme[0-9]n[0-9]|*/sd[a-z]|*/vd[a-z]) '
              'echo; echo "##### DISK $d"; smartctl -a -d auto "$d" 2>&1;; esac; done')

_NVME_CMD = ('command -v nvme >/dev/null || exit 0; for n in $(ls /dev/nvme[0-9]n[0-9] 2>/dev/null); do '
             'echo "##### $n"; nvme smart-log "$n" 2>&1; done')

_LSBLK_ARGV = ["lsblk", "-P", "-o", "NAME,PATH,SIZE,MODEL,SERIAL,ROTA,TYPE,MOUNTPOINT,TRAN"]
_DMI_ARGV = ["dmidecode", "-t", "bios", "-t", "system", "-t", "baseboard", "-t", "memory", "-t", "slot"]
_META_CMD = 'date -Is; uname -a; cat /etc/os-release 2>/dev/null; uptime; cat /proc/loadavg'


# ---------------------------------------------------------------- 系统
def collect_system(src) -> dict:
    meta = src.cmd("meta", ["bash", "-c", _META_CMD])
    d = {"snapshot": bool(src.fixture_dir), "snapshot_dir": str(src.fixture_dir or "")}
    lines = (meta or "").splitlines()
    if lines:
        d["captured_at"] = lines[0].strip()
    for ln in lines:
        if ln.startswith("Linux "):
            parts = ln.split()
            d["hostname"], d["kernel"] = parts[1], parts[2]
            d["arch"] = parts[-1]
        elif ln.startswith("PRETTY_NAME="):
            d["distro"] = ln.split("=", 1)[1].strip('"')
    d.update(P.parse_uptime(meta))
    if d.get("snapshot"):
        d["note"] = f"离线快照 {d.get('captured_at', '?')}"
    py = src.cmd("python_env", ["python3", "-V"])
    if py:
        d["python"] = py.strip().splitlines()[0]
    de = src.cmd("desktop_env", ["bash", "-c", 'echo "DISPLAY=[$DISPLAY] WAYLAND=[$WAYLAND_DISPLAY] XDG=[$XDG_SESSION_TYPE]"'])
    for ln in (de or "").splitlines():
        if ln.startswith("DISPLAY="):
            d["display"] = ln
            d["headless"] = "DISPLAY=[]" in ln and "WAYLAND=[]" in ln
    return d


# ---------------------------------------------------------------- CPU
def collect_cpu(src) -> dict:
    d = P.parse_lscpu(src.cmd("lscpu", ["lscpu"]))
    cf = P.parse_kv_lines(src.cmd("cpufreq", ["bash", "-c", _CPUFREQ_CMD]))
    d["gov"] = next(iter((cf.get("scaling_governor") or "").split()), "")  # 虚拟机可能无 cpufreq
    d["governors"] = cf.get("scaling_available_governors", "")
    d["freq_driver"] = cf.get("scaling_driver", "")
    d["cpuinfo_min_mhz"] = round(_f(cf.get("cpuinfo_min_freq"), 0) / 1000) or None
    d["cpuinfo_max_mhz"] = round(_f(cf.get("cpuinfo_max_freq"), 0) / 1000) or None
    d["scaling_max_mhz"] = round(_f(cf.get("scaling_max_freq"), 0) / 1000) or None
    d["scaling_min_mhz"] = round(_f(cf.get("scaling_min_freq"), 0) / 1000) or None
    pairs = []
    for ln in src.cmd("cpufreq_cur", ["bash", "-c", _CPUFREQ_CUR_CMD]).splitlines():
        p = ln.split()
        if len(p) == 2 and p[1].isdigit():
            pairs.append([p[0], round(int(p[1]) / 1000)])
    d["per_core_mhz"] = pairs
    if pairs:
        mhz = [v for _, v in pairs]
        d["cur_freq_avg_mhz"] = round(sum(mhz) / len(mhz))
        d["cur_freq_min_mhz"] = min(mhz)
        d["cur_freq_max_mhz"] = max(mhz)
        d["cur_freq_online"] = len(mhz)
    if not d.get("model"):
        for ln in src.cmd("cpuinfo_head", ["head", "-40", "/proc/cpuinfo"]).splitlines():
            if ln.lower().startswith("model name"):
                d["model"] = ln.split(":", 1)[1].strip()
                break
    vuln = P.parse_kv_lines(src.cmd("cpu_vuln", ["bash", "-c", _VULN_CMD]))
    if vuln:
        d["vulnerabilities"] = vuln
    dmi = P.parse_dmidecode_cpu(src.cmd("dmidecode_cpu", ["dmidecode", "-t", "processor"]))
    if dmi.get("model"):
        d["dmi"] = dmi
    d["cstate"] = src.cmd("cstate", ["bash", "-c",
                                     'for s in /sys/devices/system/cpu/cpu0/cpuidle/state*; do '
                                     '[ -d "$s" ] && echo "$(cat $s/name 2>/dev/null) lat=$(cat $s/latency 2>/dev/null)"; done'])
    return d


# ---------------------------------------------------------------- 内存
def collect_mem(src) -> dict:
    raw = src.cmd("meminfo", ["bash", "-c", "cat /proc/meminfo; free -h"])
    mi = P.parse_meminfo(raw)                     # 统一 kB
    fh = P.parse_free_h(raw)
    gb = lambda kb: round((kb or 0) / 1024 / 1024, 1)   # noqa: E731
    d = {"total_gb": gb(mi.get("MemTotal")), "avail_gb": gb(mi.get("MemAvailable")),
         "free_gb": gb(mi.get("MemFree")),
         "cached_gb": gb((mi.get("Cached") or 0) + (mi.get("SReclaimable") or 0)),
         "buffers_gb": gb(mi.get("Buffers")),
         "dirty_gb": round((mi.get("Dirty") or 0) / 1024 / 1024, 2),
         "swap_total_gb": gb(mi.get("SwapTotal")), "swap_free_gb": gb(mi.get("SwapFree")),
         "commit_limit_gb": gb(mi.get("CommitLimit")), "total_h": fh.get("total_h", ""),
         "slab_gb": gb(mi.get("Slab")), "hugepages_gb": round((mi.get("HugePages_Total") or 0) *
                                                             (mi.get("Hugepagesize") or 2048) / 1024 / 1024, 1)}
    d["used_gb"] = round(max(0.0, (d["total_gb"] or 0) - (d["avail_gb"] or 0)), 1)
    d["used_pct"] = round(100 * d["used_gb"] / d["total_gb"], 1) if d.get("total_gb") else None
    sw = src.cmd("swap", ["bash", "-c", "swapon --show; cat /proc/swaps"])
    d["swap_devices"] = [ln for ln in sw.splitlines() if ln and not ln.startswith(("NAME", "Filename"))]
    d["sticks"] = P.parse_dmidecode_memory(src.cmd("dmidecode", _DMI_ARGV))
    d["numa"] = P.parse_numa(src.cmd("numa", ["bash", "-c", "numactl -H 2>&1 | head -25"]))
    d["spd_needs_root"] = bool(src.live and not d["sticks"])
    return d


# ---------------------------------------------------------------- GPU
def _chip_for_slot(chips: list[dict], slot: str, idx: int) -> dict | None:
    """优先按 PCI 路径匹配 hwmon；匹配不上退回同名芯片顺序编号。"""
    for c in chips:
        if slot and f"/{slot}" in (c.get("dev") or ""):
            return c
    same = [c for c in chips if c["name"] in ("amdgpu", "i915", "xe", "nvidia", "nouveau")]
    if idx < len(same):
        return same[idx]
    return None


def collect_gpus(src) -> list[dict]:
    cards = P.parse_drm_cards(src.cmd("drm_cards", ["bash", "-c", _DRM_CMD]))
    chips = P.parse_hwmon_dump(src.cmd("hwmon_dump", ["bash", "-c", _HWMON_CMD]))
    links = {l["slot"]: l for l in P.parse_pci_links(src.cmd("pci_links", ["bash", "-c", _PCI_LINK_CMD]))}
    conn = P.parse_drm_connectors(src.cmd("drm_connectors", ["bash", "-c", _CONN_CMD]))
    extra = src.cmd("gpu_extra", ["bash", "-c", _GPU_EXTRA_CMD])
    out = []
    for i, g in enumerate(cards):
        slot = g.get("PCI_SLOT_NAME", "")
        chip = _chip_for_slot(chips, slot, i)
        s = (chip or {}).get("sensors", {})
        labels = (chip or {}).get("labels", {})
        temps = {}
        for k, v in s.items():
            if k.startswith("temp") and k.endswith("_input"):
                base = k[:-6]
                temps[base] = {"v": v, "label": labels.get(base, ""),
                               "crit": s.get(base + "_crit"), "max": s.get(base + "_max")}
        by_label = {(t["label"] or "").lower(): t["v"] for t in temps.values()}
        pick = lambda *c: next((temps[x]["v"] for x in c if x in temps), None)   # noqa: E731
        crits = [t["crit"] for t in temps.values() if t.get("crit")]
        L = links.get(slot, {})
        d = {"card": g["card"], "name": g.get("name") or P.gpu_name(g.get("PCI_ID", "")),
             "pci_id": g.get("PCI_ID", ""), "subsys": g.get("PCI_SUBSYS_ID", ""),
             "slot": slot, "driver": g.get("DRIVER", ""), "pci_class": g.get("PCI_CLASS", ""),
             "vram_gb": g.get("vram_gb"), "vram_used_gb": g.get("vram_used_gb"),
             "busy": g.get("busy"),
             "edge_c": by_label.get("edge", pick("temp1")),
             "junction_c": by_label.get("junction", pick("temp2")),
             "mem_c": by_label.get("mem") or by_label.get("memory") or pick("temp3"),
             "temps": temps, "temp_crit_min": min(crits) if crits else None,
             "power_w": next((v for k, v in s.items() if k.startswith("power") and k.endswith("_input")), None),
             "power_cap": next((v for k, v in s.items() if k.startswith("power") and k.endswith("_cap")), None),
             "power_cap_max": next((v for k, v in s.items() if k.startswith("power") and k.endswith("_cap_max")), None),
             "fans": {k[:-6]: v for k, v in s.items() if k.startswith("fan") and k.endswith("_input")},
             "sensors": s, "labels": labels, "hwmon": (chip or {}).get("hwmon", ""),
             "connectors": conn.get(g["card"], []),
             "link_cur_speed": L.get("cur_speed") or next((_f(x) for x in (g.get("linkspeed") or "").split()), None),  # 直通设备 LnkCap 读不到时空串
             "link_cur_width": L.get("cur_width") or g.get("linkw"),
             "link_max_speed": L.get("max_speed"), "link_max_width": L.get("max_width"),
             "link_status": L.get("status"), "link_gbs": L.get("cur_gbs")}
        d["link_cur_text"] = L.get("cur_text") or P.fmt_link(d["link_cur_speed"], d["link_cur_width"])
        d["link_max_text"] = L.get("max_text") or P.fmt_link(d["link_max_speed"], d["link_max_width"])
        st = d["link_status"] or ("unknown" if not d["link_max_width"] else None)
        d["link_status_text"], d["link_status_tone"] = P.PCI_STATUS_TEXT.get(st or "unknown", ("?", "dim"))
        d["link_status_hint"] = P.PCI_STATUS_HINT.get(st or "unknown", "")
        if d.get("vram_gb") and d.get("vram_used_gb") is not None:
            d["vram_pct"] = round(100 * d["vram_used_gb"] / max(d["vram_gb"], 0.001), 1)
        d["extra"] = P.parse_kv_lines(_slice_section(extra, g["card"]))
        out.append(d)
    return out


def _slice_section(text: str, tag: str) -> str:
    """`[ tag ] / k=v` 风格段里取一个对象的那一段（gpu_extra、nvme_sys 等）。"""
    cur, out = None, []
    for ln in (text or "").splitlines():
        if ln.startswith("["):
            cur = ln.strip("[ ]").strip()
            continue
        if cur == tag and ln.strip():
            out.append(ln.strip())
    return "\n".join(out)


def _slice_marker(text: str, marker: str, tag: str) -> str:
    """`##### DISK /dev/x` 风格段里取一段（smart_all / nvme_cli）。"""
    cur, out = None, []
    for ln in (text or "").splitlines():
        if ln.startswith(marker):
            cur = ln[len(marker):].strip()
            continue
        if cur == tag:
            out.append(ln)
    return "\n".join(out)


# ---------------------------------------------------------------- 磁盘
def collect_disks(src) -> list[dict]:
    lsblk_text = src.cmd("lsblk", _LSBLK_ARGV)
    rows = P.parse_lsblk(lsblk_text)
    smart = {d.get("dev", ""): d for d in
             P.parse_smart_all(src.cmd("smart_all", ["bash", "-c", _SMART_CMD]),
                               src.cmd("nvme_cli", ["bash", "-c", _NVME_CMD]))}
    nsys = P.parse_nvme_sys(src.cmd("nvme_sys", ["bash", "-c", _NVME_SYS_CMD]))
    queue = P.parse_block_queue(src.cmd("block_queue", ["bash", "-c", _QUEUE_CMD]))
    allb = P.parse_lsblk_all(lsblk_text)
    mounts = P.parse_mounts(src.cmd("mounts", ["df", "-hT"]))
    out = []
    for d0 in rows:
        name = d0["NAME"]
        path = d0.get("PATH") or f"/dev/{name}"
        sp = smart.get(path) or smart.get(f"/dev/{name}") or {}
        nv = nsys.get(re.sub(r"n\d+$", "", name)) or {}
        q = queue.get(name, {})
        item = dict(d0)
        item["partitions"] = [p for p in allb if p["NAME"] != name and p["NAME"].startswith(name)
                              and p.get("TYPE") in ("part", "crypt")]
        part_paths = {p.get("PATH", "\x00") for p in item["partitions"]}
        item["mounts"] = [m["mount"] for m in mounts
                          if m["fs"].startswith(path) or m["fs"] in part_paths]
        item["scheduler"] = q.get("scheduler", "")
        item["schedulers"] = q.get("available", [])
        item["nr_requests"] = q.get("nr_requests", "")
        item["read_ahead_kb"] = q.get("read_ahead_kb", "")
        item["smart"] = sp
        for k in ("healthy", "temp_c", "temp_max", "hours", "life_used", "spare_pct", "firmware",
                  "serial", "device_model", "media_errors", "host_writes_tb", "host_reads_tb",
                  "power_cycles", "unsafe", "error_log", "error_log_entries", "reallocated"):
            if sp.get(k) not in (None, ""):
                item[k] = sp[k]
        if nv.get("model") and not item.get("MODEL"):
            item["MODEL"] = nv["model"]
        if nv.get("fw") and not item.get("firmware"):
            item["firmware"] = nv["fw"]
        if nv.get("serial") and not item.get("SERIAL"):
            item["SERIAL"] = nv["serial"]
        item["smart_missing"] = not bool(sp)
        if not item.get("rotational") and item.get("TRAN") != "nvme":
            item["medium"] = "SSD"
        out.append(item)
    return out


# ---------------------------------------------------------------- PCIe
_KIND_ORDER = {"gpu": 0, "nvme": 1, "storage": 2, "nic": 3, "other": 4}


def _all_links(src) -> list[dict]:
    links = P.parse_pci_links(src.cmd("pci_links", ["bash", "-c", _PCI_LINK_CMD]))
    for l in links:
        l["status_text"], l["status_tone"] = P.PCI_STATUS_TEXT.get(l["status"], ("?", "dim"))
        l["status_hint"] = P.PCI_STATUS_HINT.get(l["status"], "")
    return links


def collect_pci(src, names: dict | None = None) -> list[dict]:
    """关键链路 = 终端设备（显卡/NVMe/网卡/存储控制器）。桥接口、显卡自带音频不进总览。"""
    links = _all_links(src)
    by_slot = {l["slot"]: l for l in links}
    names = names or {}
    keep = []
    for l in links:
        if l["kind"] in ("bridge", "audio"):
            continue
        if l["max_speed"] <= 0 and l["cur_speed"] <= 0:
            continue                       # sysfs 报 Unknown 的系统外设，纯噪声
        if not l["driver"] and l["kind"] == "other":
            continue                       # 没驱动又认不出类型 → 不展示
        item = dict(l)
        item["name"] = names.get(l["slot"]) or l["name"]
        par = by_slot.get(l["parent"], {})
        item["parent_name"] = par.get("name") or l["parent"] or "-"
        item["parent_link"] = par.get("max_text") or ""
        keep.append(item)
    keep.sort(key=lambda x: (_KIND_ORDER.get(x["kind"], 9), -(x["max_gbs"] or 0)))
    return keep


def link_names(src, gpus: list[dict], disks: list[dict]) -> dict:
    """给 PCIe 链路表换成看得懂的名字：显卡用型号+卡号，NVMe 用盘的型号（按 PCI 路径对上）。"""
    out = {}
    for g in gpus:
        if g.get("slot"):
            out[g["slot"]] = f"{g.get('name')} · {g.get('card')}"
    chips = P.parse_hwmon_dump(src.cmd("hwmon_dump", ["bash", "-c", _HWMON_CMD]))
    disk_by_ctrl = {}
    for d0 in disks:
        n = re.match(r"(nvme\d+)", d0.get("NAME", ""))
        if n:
            disk_by_ctrl[n.group(1)] = d0.get("MODEL") or d0.get("NAME")
    for c in chips:
        if c["name"] != "nvme":
            continue
        m = re.search(r"(nvme\d+)", c.get("dev", ""))
        slot = re.search(r"([0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-9a-f])", c.get("dev", ""))
        if m and slot and disk_by_ctrl.get(m.group(1)):
            out[slot.group(1)] = f"{disk_by_ctrl[m.group(1)]} · NVMe"
    return out


def collect_board(src) -> dict:
    return P.parse_dmidecode(src.cmd("dmidecode", _DMI_ARGV))


def collect_net(src) -> list[dict]:
    out = []
    for ln in src.cmd("net_if", ["bash", "-c",
                                 'for i in /sys/class/net/*/; do echo "$(basename $i) speed=$(cat $i/speed 2>/dev/null) '
                                 'state=$(cat $i/operstate 2>/dev/null) mac=$(cat $i/address 2>/dev/null)"; done']).splitlines():
        p = ln.split()
        if not p:
            continue
        d = {"if": p[0]}
        for kv in p[1:]:
            if "=" in kv:
                k, v = kv.split("=", 1)
                d[k] = v
        if d.get("state") == "up":
            out.append(d)
    return out


# ---------------------------------------------------------------- 汇总
def full_report(src) -> dict:
    gpus = collect_gpus(src)
    disks = collect_disks(src)
    return {"system": collect_system(src), "cpu": collect_cpu(src), "memory": collect_mem(src),
            "gpus": gpus, "disks": disks,
            "pci_key_links": collect_pci(src, link_names(src, gpus, disks)),
            "board": collect_board(src), "net": collect_net(src)}


# ---------------------------------------------------------------- 详情页
def _rows(pairs) -> list:
    return [[str(k), ("-" if v in (None, "") else str(v))] for k, v in pairs
            if v not in (None, "", [], {})]


def detail(kind: str, ident: str = "", src=None, rep: dict | None = None) -> dict:
    """kind: cpu|mem|gpu|disk|pci|board|system → {title, subtitle, rows, tables, raw}"""
    src = src or rep.get("_src") if rep else src
    rep = rep or full_report(src)
    if kind == "cpu":
        c = rep["cpu"]
        dmi = c.get("dmi", {})
        rows = _rows([
            ("型号", c.get("model")), ("厂商", c.get("vendor")), ("架构 / 位宽", f"{c.get('arch')} / {c.get('bitness')}"),
            ("路数 / 物理核 / 线程", f"{c.get('sockets')} · {c.get('physical_cores')} C · {c.get('cpus')} T"),
            ("每核线程", c.get("threads_per_core")),
            ("基频（BIOS 标称）", dmi.get("max_speed")),
            ("最低 / 最高频率", f"{P.fmt_mhz(c.get('min_mhz'))} / {P.fmt_mhz(c.get('max_mhz'))} MHz"),
            ("当前平均", f"{c.get('cur_freq_avg_mhz','-')} MHz"),
            ("当前最低 / 最高", f"{c.get('cur_freq_min_mhz','-')} / {c.get('cur_freq_max_mhz','-')} MHz"),
            ("调频驱动", c.get("freq_driver")), ("当前调度器", c.get("gov")),
            ("可用调度器", c.get("governors")),
            ("硬件支持范围", f"{P.fmt_mhz(c.get('cpuinfo_min_mhz'))} – {P.fmt_mhz(c.get('cpuinfo_max_mhz'))} MHz"),
            ("用户态限制范围", f"{P.fmt_mhz(c.get('scaling_min_mhz'))} – {P.fmt_mhz(c.get('scaling_max_mhz'))} MHz"),
            ("L1d / L2 / L3", f"{c.get('cache_l1d','-')} / {c.get('cache_l2','-')} / {c.get('cache_l3','-')}"),
            ("指令集（精选）", c.get("flags_wanted")), ("虚拟化", c.get("virt")),
            ("NUMA 节点", c.get("numa_nodes")), ("插槽", dmi.get("socket")), ("步进", c.get("raw", {}).get("stepping"))])
        tables = []
        if c.get("per_core_mhz"):
            tables.append({"name": f"每核心当前频率（{len(c['per_core_mhz'])} 线程，MHz）",
                           "headers": ["CPU", "MHz"], "rows": [[a, str(b)] for a, b in c["per_core_mhz"]]})
        if c.get("vulnerabilities"):
            tables.append({"name": "漏洞缓解", "headers": ["项", "状态"],
                           "rows": [[k, v] for k, v in c["vulnerabilities"].items()]})
        if c.get("flags_all"):
            fa = c["flags_all"]
            tables.append({"name": f"CPU flags（{len(fa)} 项）", "headers": ["flags"],
                           "rows": [[" ".join(fa[i:i + 9])] for i in range(0, len(fa), 9)]})
        if c.get("cstate"):
            tables.append({"name": "C-State / Idle 状态", "headers": ["状态"],
                           "rows": [[ln] for ln in c["cstate"].splitlines() if ln]})
        return {"title": "处理器详情", "subtitle": c.get("model", ""), "rows": rows,
                "tables": tables, "raw": src.cmd("lscpu", ["lscpu"]) if src else ""}

    if kind == "mem":
        m = rep["memory"]
        rows = _rows([("总容量", f"{m.get('total_gb')} GB（{m.get('total_h')}）"),
                      ("已用", f"{m.get('used_gb')} GB（{m.get('used_pct')}%）"),
                      ("可用", f"{m.get('avail_gb')} GB"), ("空闲", f"{m.get('free_gb')} GB"),
                      ("缓存/可回收", f"{m.get('cached_gb')} GB"), ("Buffers", f"{m.get('buffers_gb')} GB"),
                      ("Slab", f"{m.get('slab_gb')} GB"), ("Dirty", f"{m.get('dirty_gb')} GB"),
                      ("Swap 总量 / 空闲", f"{m.get('swap_total_gb')} / {m.get('swap_free_gb')} GB"),
                      ("提交上限", f"{m.get('commit_limit_gb')} GB"),
                      ("大页", f"{m.get('hugepages_gb')} GB"),
                      ("内存条", "SPD 读不到（dmidecode 需 root）" if m.get("spd_needs_root")
                       else f"{len(m.get('sticks') or [])} 根")])
        tables = []
        if m.get("sticks"):
            tables.append({"name": "内存条（dmidecode）",
                           "headers": ["插槽", "容量", "类型", "标称", "实跑", "厂牌", "型号", "位宽", "电压"],
                           "rows": [[s.get("locator"), s.get("size"), s.get("type"), s.get("speed"),
                                     s.get("cfg_speed"), s.get("vendor"), s.get("pn"), s.get("rank"),
                                     s.get("voltage")] for s in m["sticks"]]})
        if m.get("numa"):
            tables.append({"name": "NUMA", "headers": ["节点", "容量", "空闲", "CPU 列表"],
                           "rows": [[n.get("node", n.get("summary", "")), n.get("size", ""),
                                     n.get("free", ""), (n.get("cpus", "") or "")[:70]] for n in m["numa"]]})
        if m.get("swap_devices"):
            tables.append({"name": "Swap 设备", "headers": ["swapon / /proc/swaps"],
                           "rows": [[ln] for ln in m["swap_devices"]]})
        return {"title": "内存详情", "subtitle": f"{m.get('total_gb')} GB", "rows": rows,
                "tables": tables,
                "raw": src.cmd("meminfo", ["bash", "-c", "cat /proc/meminfo; free -h"]) if src else ""}

    if kind == "gpu":
        gs = rep["gpus"]
        g = next((x for x in gs if x["card"] == ident), gs[0] if gs else {})
        rows = _rows([("型号", g.get("name")), ("设备节点", g.get("card")), ("PCI 地址", g.get("slot")),
                      ("PCI ID", g.get("pci_id")), ("子系统 ID", g.get("subsys")), ("驱动", g.get("driver")),
                      ("显存", f"{g.get('vram_gb')} GB"),
                      ("显存占用", f"{g.get('vram_used_gb')} GB（{g.get('vram_pct','-')}%）"),
                      ("核心占用", f"{g.get('busy')}%"),
                      ("链路协商", f"{g.get('link_cur_text')}（{g.get('link_status_text')}）"),
                      ("链路上限", g.get("link_max_text")), ("链路说明", g.get("link_status_hint")),
                      ("实时功耗", f"{g.get('power_w')} W"), ("功耗墙", f"{g.get('power_cap')} W"),
                      ("功耗墙上限", f"{g.get('power_cap_max')} W"),
                      ("温度告警点 crit", g.get("temp_crit_min")),
                      ("VBIOS", (g.get("extra") or {}).get("vbios_version")),
                      ("hwmon", g.get("hwmon"))])
        tables = []
        if g.get("temps"):
            tables.append({"name": "温度探头", "headers": ["键", "名称", "当前℃", "max℃", "crit℃"],
                           "rows": [[k, v.get("label") or "", v.get("v"), v.get("max") or "", v.get("crit") or ""]
                                    for k, v in sorted(g["temps"].items())]})
        if g.get("sensors"):
            tables.append({"name": f"全部传感器（{g.get('hwmon')}）", "headers": ["传感器", "值"],
                           "rows": [[k, v] for k, v in sorted(g["sensors"].items())]})
        if g.get("connectors"):
            tables.append({"name": "显示输出", "headers": ["接口", "状态", "已启用", "最高分辨率", "模式数"],
                           "rows": [[c["connector"], c["status"], c["enabled"], c["max_mode"], len(c["modes"])]
                                    for c in g["connectors"]]})
        if g.get("fans"):
            tables.append({"name": "风扇", "headers": ["探头", "RPM"],
                           "rows": [[k, v] for k, v in g["fans"].items()]})
        raw = "\n".join(f"{k} = {v}" for k, v in (g.get("extra") or {}).items())
        return {"title": f"显卡详情 · {g.get('card')}", "subtitle": g.get("name", ""),
                "rows": rows, "tables": tables, "raw": raw}

    if kind == "disk":
        ds = rep["disks"]
        d = next((x for x in ds if x["NAME"] == ident), ds[0] if ds else {})
        rows = _rows([("设备", d.get("PATH") or f"/dev/{d.get('NAME')}"), ("型号", d.get("MODEL")),
                      ("容量", d.get("SIZE")), ("接口", d.get("TRAN")),
                      ("介质", "机械盘 (ROTA=1)" if d.get("rotational") else "固态硬盘"),
                      ("固件", d.get("firmware")), ("序列号", d.get("SERIAL") or d.get("serial")),
                      ("SMART 健康", d.get("healthy") or
                       ("读不到：smartctl/nvme-cli 需 root 或未安装" if d.get("smart_missing") else "")),
                      ("温度", d.get("temp_c")), ("温度上限", d.get("temp_max")),
                      ("寿命已用", d.get("life_used")), ("剩余备用块", d.get("spare_pct")),
                      ("通电小时", d.get("hours")), ("通电次数", d.get("power_cycles")),
                      ("异常断电", d.get("unsafe")), ("介质错误", d.get("media_errors")),
                      ("重映射扇区", d.get("reallocated")),
                      ("主机写入 / 读取", f"{d.get('host_writes_tb','-')} / {d.get('host_reads_tb','-')} TB"),
                      ("错误日志", d.get("error_log") or d.get("error_log_entries")),
                      ("IO 调度器", f"{d.get('scheduler')}（可选 {' '.join(d.get('schedulers') or [])}）"),
                      ("队列深度 / 预读", f"{d.get('nr_requests','-')} / {d.get('read_ahead_kb','-')} KB"),
                      ("挂载点", ", ".join(d.get("mounts") or []))])
        tables = []
        if d.get("partitions"):
            tables.append({"name": "分区", "headers": ["设备", "容量", "挂载点", "类型"],
                           "rows": [[p.get("PATH") or p.get("NAME"), p.get("SIZE"),
                                     p.get("MOUNTPOINT"), p.get("TYPE")] for p in d["partitions"]]})
        raw = ""
        if src:
            raw = _slice_marker(src.cmd("smart_all", ["bash", "-c", _SMART_CMD]),
                                "##### DISK ", f"/dev/{d.get('NAME')}")
        return {"title": f"存储详情 · {d.get('NAME')}", "subtitle": d.get("MODEL", ""),
                "rows": rows, "tables": tables, "raw": raw}

    if kind == "pci":
        gs, ds = rep.get("gpus") or [], rep.get("disks") or []
        links = collect_pci(src, link_names(src, gs, ds)) if src else rep.get("pci_key_links", [])
        alls = _all_links(src) if src else links
        bad = [l for l in alls if l["status"] == "width_down"]
        rows = _rows([("终端设备", len(links)), ("全部 PCIe 设备", len(alls)),
                      ("宽度降级", len(bad) or "无"),
                      ("判读", "协商低于上限但宽度一致 = 空闲省电降频，正常；宽度降级才要查插槽/接触。")])
        tables = [{"name": "关键链路（终端设备）",
                   "headers": ["地址", "类型", "设备", "协商", "上限", "状态", "驱动", "上行桥"],
                   "rows": [[l["slot"], l["class_name"] or l["kind"], l["name"], l["cur_text"],
                             l["max_text"], l["status_text"], l["driver"], l.get("parent_name", "")]
                            for l in links]},
                  {"name": "全部 PCIe 设备（含桥接口）",
                   "headers": ["地址", "类型", "设备", "协商", "上限", "状态"],
                   "rows": [[l["slot"], l["class_name"] or l["kind"], l["name"], l["cur_text"],
                             l["max_text"], l["status_text"]] for l in alls]}]
        slots = (rep.get("board") or {}).get("slots") or []
        if slots:
            tables.append({"name": "主板插槽（dmidecode，需 root）",
                           "headers": ["插槽", "类型", "长度", "总线宽度", "链路上限", "使用状态"],
                           "rows": [[s.get("slot"), s.get("type"), s.get("length"), s.get("bus_width"),
                                     s.get("max_link"), s.get("usage")] for s in slots]})
        return {"title": "PCIe 链路", "subtitle": "", "rows": rows, "tables": tables,
                "raw": src.cmd("lspci", ["lspci", "-nn"]) if src else ""}

    if kind == "board":
        b = rep.get("board") or {}
        sysd, bb, bios = b.get("system", {}), b.get("baseboard", {}), b.get("bios", {})
        rows = _rows([("整机", f"{sysd.get('manufacturer','')} {sysd.get('product','')}".strip()),
                      ("版本 / SKU", f"{sysd.get('version','-')} / {sysd.get('sku','-')}"),
                      ("序列号", sysd.get("serial")),
                      ("主板", f"{bb.get('manufacturer','')} {bb.get('product','')} {bb.get('version','')}".strip()),
                      ("BIOS", f"{bios.get('vendor','')} {bios.get('version','')}（{bios.get('release','')}）".strip()),
                      ("BIOS ROM", bios.get("rom")),
                      ("提示", "" if (sysd or bb) else "dmidecode 需 root：sudo python3 -m toolbox.cli info")])
        tables = []
        if b.get("slots"):
            tables.append({"name": "插槽", "headers": ["插槽", "类型", "总线宽度", "链路上限", "使用"],
                           "rows": [[s.get("slot"), s.get("type"), s.get("bus_width"),
                                     s.get("max_link"), s.get("usage")] for s in b["slots"]]})
        return {"title": "主板 / BIOS", "subtitle": sysd.get("product", ""), "rows": rows,
                "tables": tables, "raw": ""}

    s = rep["system"]
    rows = _rows([("主机名", s.get("hostname")), ("内核", s.get("kernel")), ("架构", s.get("arch")),
                  ("发行版", s.get("distro")), ("运行时间", s.get("uptime")),
                  ("负载 1/5/15", f"{s.get('load1','-')} / {s.get('load5','-')} / {s.get('load15','-')}"),
                  ("Python", s.get("python")), ("图形环境", s.get("display")),
                  ("数据采集", s.get("note") or "实时")])
    net = rep.get("net") or []
    tables = [{"name": "网卡（up）", "headers": ["接口", "速率 Mb/s", "MAC"],
               "rows": [[n.get("if"), n.get("speed", "-"), n.get("mac", "")] for n in net]}] if net else []
    return {"title": "系统详情", "subtitle": s.get("distro", ""), "rows": rows, "tables": tables,
            "raw": src.cmd("meta", ["bash", "-c", _META_CMD]) if src else ""}
