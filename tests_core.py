#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core 引擎回归用例（零依赖，Windows/Linux 通用：python tests_core.py）。

注意：2026-11-28 首轮开发在 v620 上维护过 215 例全量套件，本文件是 2026-12-01
在 MI210 直通 VM 实测后重建的回归基线——先覆盖真机踩到的坑，此后每修一个 bug
补一例（见技能 linux-toolbox-builder）。v620 恢复后若找回全量套件，合并回本文件。
"""
import os
import sys

from toolbox.core.parsers import parse_drm_cards, gpu_name, parse_smart_all
from toolbox.core import hwinfo

# ---- MI210 直通 Hyper-V VM 真实输出（2026-12-01 采集，已去标识）----
# card0 是 hyperv_drm 合成设备：uevent 无 PCI_ID，mem_info_vram_* 不存在 cat 成空串。
# 旧 parse_drm_cards 把空串当数值除 → TypeError，info/GUI 显卡页全崩。
DRM_MI210_VM = """\
[ card0 ] DRIVER=hyperv_drm MODALIAS=vmbus:02780ada77e3ac4a8e770558eb1073f8 
  vram_total= vram_used=
  busy= link=
[ card1 ] DRIVER=amdgpu PCI_CLASS=38000 PCI_ID=1002:740F PCI_SUBSYS_ID=1002:0C34 PCI_SLOT_NAME=34bd:00:00.0 MODALIAS=pci:v00001002d0000740Fsv00001002sd00000C34bc03sc80i00 
  vram_total=68702699520 vram_used=34851762176
  busy= link=D0
"""

# v620 风格真实块（PCI_ID + 数值 vram 一直有，回归确保没被 VM 修复改坏）
DRM_BARE_METAL = """\
[ card0 ] DRIVER=amdgpu PCI_CLASS=100000 PCI_ID=1002:73A1 PCI_SUBSYS_ID=1002:07F0 PCI_SLOT_NAME=0000:2a:00.0 
  vram_total=34342912000 vram_used=1073741824
  busy= link=D0
[ card1 ] DRIVER=amdgpu PCI_CLASS=30000 PCI_ID=1002:6649 PCI_SUBSYS_ID=1028:05E8 PCI_SLOT_NAME=0000:2b:00.0 
  vram_total=2146435072 vram_used=0
  busy= link=D3hot
"""


def t_drm_vm_synthetic_filtered():
    cards = parse_drm_cards(DRM_MI210_VM)
    assert len(cards) == 1, f"合成显卡未被过滤: {[c['card'] for c in cards]}"
    c = cards[0]
    assert c["card"] == "card1"
    assert c["name"] == "Instinct MI210/250", c["name"]
    assert c["vram_gb"] == 64.0, c.get("vram_gb")
    assert abs(c["vram_used_gb"] - 32.5) < 0.05, c.get("vram_used_gb")


def t_drm_bare_metal_ok():
    cards = parse_drm_cards(DRM_BARE_METAL)
    assert len(cards) == 2
    assert cards[0]["name"] == "Radeon PRO V620"
    assert cards[0]["vram_gb"] == 32.0
    assert cards[1]["vram_used_gb"] == 0.0


def t_drm_pci_card_empty_vram_no_crash():
    """有 PCI_ID 但 vram 读空的卡：保留但不产出 vram_gb，不许炸。"""
    cards = parse_drm_cards("[ card9 ] DRIVER=amdgpu PCI_ID=1002:740F \n  vram_total= vram_used=\n")
    assert len(cards) == 1
    assert "vram_gb" not in cards[0]
    assert cards[0]["name"] == "Instinct MI210/250"


def t_gpu_name_by_id():
    assert gpu_name("1002:740F") == "Instinct MI210/250"
    assert gpu_name("1002:66A1") == "Instinct MI50/60"
    assert gpu_name("10DE:FFFF") == "10DE:FFFF"  # 未知回退原 id
    assert gpu_name("") == "未知显卡"


def t_drm_empty_input():
    assert parse_drm_cards("") == []
    assert parse_drm_cards(None) == []


class _Src:
    """最小探针源：按段名喂固定文本（等价离线模式）。"""

    def __init__(self, data):
        self.data = data

    def cmd(self, key, argv):
        return self.data.get(key, "")


def t_collect_cpu_no_cpufreq():
    """虚拟机没有 cpufreq 目录：gov 得是空串而不是 IndexError（2026-12-01 Hyper-V VM）。"""
    d = hwinfo.collect_cpu(_Src({"lscpu": "CPU(s):              8\nModel name:          Virtual CPU\n",
                                 "cpufreq": ""}))
    assert d["gov"] == ""
    assert d["freq_driver"] == ""


def t_parse_smart_all_no_data():
    assert parse_smart_all("", "") == []
    rows = parse_smart_all("", "##### /dev/nvme0n1\ncritical_warning: 0\ntemperature: 41 C\navailable_spare: 100%\n")
    assert rows and rows[0].get("healthy") == "PASSED", rows


def t_snapshot_mi210_e2e():
    """MI210 直通 VM 全量快照端到端：离线模式不许有任何段抛异常，关键识别不许退化。"""
    from pathlib import Path
    from toolbox.core.sources import Source
    from toolbox.core import hwinfo
    d = Path(__file__).parent / "probes" / "mi210"
    if not d.exists():
        return
    rep = hwinfo.full_report(Source(str(d)))
    assert rep["system"]["snapshot"] is True
    assert rep["system"]["snapshot_dir"].endswith("mi210")
    assert rep["cpu"]["cpus"] == 8 and "9950X3D" in rep["cpu"]["model"]
    g = rep["gpus"][0]
    assert len(rep["gpus"]) == 1, "hyperv_drm 必须被过滤"
    assert g["name"] == "Instinct MI210/250"
    assert g["vram_gb"] == 64.0
    assert g["junction_c"] and g["junction_c"] < 90
    assert rep["net"] and rep["net"][0]["state"] == "up"
    assert rep["disks"] and "KIOXIA" in rep["disks"][0]["MODEL"]


def t_burn_stop_kills_all():
    """BurnSession.stop 必须杀光全部负载进程（跨平台走 terminate/kill 回退）。
    真机血案 2026-12-01：SIGINT 打断 _kill 轮询 → fio 5 进程成孤儿。"""
    import sys as _sys, time as _time
    from toolbox.core.bench import BurnSession
    dummy = [_sys.executable, "-c", "import time; time.sleep(30)"]
    plan = {"cmds": [{"argv": dummy, "label": "dummy"} for _ in range(2)],
            "blocked": []}
    s = BurnSession(plan)
    s.start()
    _time.sleep(0.4)
    assert all(e["proc"].poll() is None for e in s.procs), "负载应正在跑"
    s.stop("test")
    for e in s.procs:
        assert e["proc"].poll() is not None, "stop 后仍有存活负载进程（泄漏）"


def t_install_cmd_mgr_apt_get():
    """detect() 给的是 'apt-get'，install_cmd 必须认（真机 bug 2026-12-01：安装命令永远为空）。"""
    from toolbox.core import toolcheck
    cmd = toolcheck.install_cmd("apt-get", ["sysbench", "fio"])
    assert cmd.startswith("sudo apt-get update && sudo apt-get install -y "), cmd
    assert "sysbench" in cmd and "fio" in cmd
    assert toolcheck.install_cmd("apt", ["sysbench"]) == toolcheck.install_cmd("apt-get", ["sysbench"])
    assert toolcheck.install_cmd("?", ["sysbench"]) == ""


def t_gpu_burn_vendor_gate():
    """gpu-burn 只在 NVIDIA 机器上算启动必需（AMD MI210 VM 实测被误报缺失）。"""
    from toolbox.core import toolcheck
    amd, nv = {"0x1002"}, {"0x1002", "0x10de"}
    assert not toolcheck.key_tool_relevant("gpu-burn", amd)
    assert toolcheck.key_tool_relevant("gpu-burn", nv)
    assert toolcheck.key_tool_relevant("fio", set())      # 非厂商门槛工具永远相关


def t_hip_burn_backend_registered():
    """hip-burn（A 卡计算烤机）注册在 gpu-burn 与 glmark2 之间；可用性判定要自洽。"""
    import shutil
    from toolbox.core import bench
    keys = [b["key"] for b in bench.GPU_BACKENDS]
    assert keys.index("hip-burn") == 1, keys
    dets = bench.detect_gpu_backends()
    hip = [d for d in dets if d["key"] == "hip-burn"][0]
    assert hip["vendor"] == "amd"
    ven = bench.gpu_vendor_ids()
    have = os.path.exists(bench.hip_burn_bin()) or bool(shutil.which("hipcc"))
    if (ven and "0x1002" not in ven) or not have:
        assert not hip["ok"], f"无 AMD 卡或无 hipcc 却报可用：{hip}"
    else:
        assert hip["ok"], f"有卡有编译器却报不可用：{hip}"
    # gpu-burn 厂商 gate：插着非 NVIDIA 卡的机器上不许 ok（MI210 实测踩过残留二进制坑）
    gb = [d for d in dets if d["key"] == "gpu-burn"][0]
    if ven and "0x10de" not in ven:
        assert not gb["ok"], "非 NVIDIA 机器 gpu-burn 必须不可用"
    if os.name == "posix":
        plan = bench.burn_plan(["gpu"], gpus=[], seconds=5)
        if plan.get("backend") == "hip-burn":
            s = bench.BurnSession(plan)
            assert s.cmd_list and os.path.isabs(s.cmd_list[0][0]), "hip-burn 必须替换为绝对路径"


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("t_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"[OK ] {t.__name__}")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] {t.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} 用例通过")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
