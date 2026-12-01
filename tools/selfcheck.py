"""核心层自检：对快照跑一遍 collectors/detail/thermal/burn_plan，打印关键字段。

用法: .venv\\Scripts\\python.exe tools\\selfcheck.py probes\\v620
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toolbox.core import bench, hwinfo, parsers as P, thermal  # noqa: E402
from toolbox.core.sources import Source  # noqa: E402

fx = sys.argv[1] if len(sys.argv) > 1 else "probes/v620"
src = Source(fx)
rep = hwinfo.full_report(src)
c, m = rep["cpu"], rep["memory"]
print("== CPU")
print("  model      :", c.get("model"))
print("  freq min/max:", c.get("min_mhz"), c.get("max_mhz"), "| cur avg:", c.get("cur_freq_avg_mhz"),
      "range:", c.get("cur_freq_min_mhz"), "-", c.get("cur_freq_max_mhz"))
print("  fmt_mhz    :", P.fmt_mhz(c.get("raw", {}).get("cpu max mhz")))
print("  governor   :", c.get("gov"), "| driver:", c.get("freq_driver"), "| per-core rows:", len(c.get("per_core_mhz", [])))
print("  vulns      :", len(c.get("vulnerabilities") or {}), "项")
print("== MEM")
print("  total/avail :", m.get("total_gb"), "/", m.get("avail_gb"), "GB | sticks:", len(m.get("sticks", [])),
      "| swap:", m.get("swap_total_gb"))
print("== GPUs")
for g in rep["gpus"]:
    print(f"  {g['card']:6} {g['name']:22} vram={g.get('vram_gb')}GB busy={g.get('busy')} "
          f"edge={g.get('edge_c')} junc={g.get('junction_c')} mem={g.get('mem_c')} crit={g.get('temp_crit_min')} "
          f"link={g.get('link_cur_text')} / {g.get('link_max_text')} [{g.get('link_status_text')}]")
print("== DISKS")
for d in rep["disks"]:
    print(f"  {d['NAME']:12} {d.get('MODEL','?')[:28]:28} {d.get('SIZE'):8} smart={'有' if not d.get('smart_missing') else '无'} "
          f"health={d.get('healthy','-')} temp={d.get('temp_c','-')} life={d.get('life_used','-')} "
          f"parts={len(d.get('partitions',[]))} mounts={d.get('mounts')} sched={d.get('scheduler')}")
print("== PCIe 关键链路（总览页要显示的）")
for l in rep["pci_key_links"]:
    print(f"  {l['slot']:14} {l['kind']:7} {l['name'][:26]:26} {l['cur_text']:16} / {l['max_text']:16} {l['status_text']}")
print("== PCIe 被过滤掉的（桥/音频/无驱动）")
all_links = hwinfo._all_links(src)
shown = {l["slot"] for l in rep["pci_key_links"]}
for l in all_links:
    if l["slot"] not in shown:
        print(f"  {l['slot']:14} {l['kind']:7} {l['name'][:26]:26} {l['cur_text']:10} {l['status_text']}")
print("== 板卡/BIOS")
b = rep["board"]
print("  system:", b.get("system"), "\n  bios:", b.get("bios"), "| slots:", len(b.get("slots", [])))

print("== detail() 全部 kind")
for kind, ident in [("system", ""), ("cpu", ""), ("mem", ""),
                    ("gpu", rep["gpus"][0]["card"] if rep["gpus"] else ""),
                    ("disk", rep["disks"][0]["NAME"] if rep["disks"] else ""),
                    ("pci", ""), ("board", "")]:
    d = hwinfo.detail(kind, ident, src=src, rep=rep)
    print(f"  {kind:7} rows={len(d['rows']):2} tables={[t['name'] for t in d['tables']]} raw={len(d['raw'])}B")

print("== 烤机计划（勾选 CPU+内存+disk，GPU 走检测到的后端）")
plan = bench.burn_plan(["cpu", "mem50", "disk", "gpu"],
                       gpus=[{"card": g["card"], "index": i, "name": g["name"]}
                             for i, g in enumerate(rep["gpus"])],
                       seconds=60, nproc=32, workdir=".", src=src)
print("  desc    :", plan["desc"])
print("  backend :", plan["backend"])
for cm in plan["cmds"]:
    print("   -", cm["label"], "→", " ".join(cm["argv"])[:110], cm.get("env") or "")
for bl in plan["blocked"]:
    print("   ! blocked:", bl)
print("  场景兼容 :", {k: v["items"] for k, v in bench.BURN_SCENARIOS.items()})

print("== 过热保护")
g = thermal.ThermalGuard(True, 92.0, hold_s=0.0,
                         crit_map={"temp_amdgpu.hwmon3.temp3": 98.0, "temp_coretemp.Package id 0.temp1": 100.0})
print("  ", g.describe())
for row in ({"temp_coretemp.Package id 0.temp1": 88.0, "temp_amdgpu.hwmon3.temp3": 60.0},
            {"temp_coretemp.Package id 0.temp1": 99.0, "temp_amdgpu.hwmon3.temp3": 60.0},
            {"temp_nvme.hwmon0.temp1": 72.0}):
    print("   feed", row, "→", g.feed(row), "| 预警", g.warnings(row))
