"""过热保护 + 烤机勾选计划的逻辑自检（不弹真窗，纯核心层）。

用法: .venv/Scripts/python.exe tools/guard_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toolbox.core import bench as B, thermal      # noqa: E402
from toolbox.core.sources import Source           # noqa: E402

fail = 0


def check(name, cond, extra=""):
    global fail
    print(("  OK   " if cond else "  FAIL ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        fail += 1


print("① 阈值取三者最小")
g = thermal.ThermalGuard(True, 92.0, 3.0, {"temp_coretemp.package": 80.0,
                                           "temp_nvme.composite": 95.0,
                                           "temp_amdgpu.junction": 110.0})
check("探头 crit 更低 → 用探头值-2℃", g.limit_for("temp_coretemp.package") == 78.0,
      str(g.limit_for("temp_coretemp.package")))
check("硬盘类别上限 70 更低 → 用 70", g.limit_for("temp_nvme.composite") == 70.0,
      str(g.limit_for("temp_nvme.composite")))
check("用户上限最低 → 用用户值", g.limit_for("temp_amdgpu.junction") == 92.0,
      str(g.limit_for("temp_amdgpu.junction")))

print("\n② 连续越线才触发（防毛刺）；now 由调用方给，方便测时序")
g.reset()
check("第 1 秒越线不触发", g.feed({"temp_coretemp.package": 79.0}, now=100.0) is None)
check("第 2 秒越线不触发", g.feed({"temp_coretemp.package": 79.0}, now=101.0) is None)
check("中途回落清表", g.feed({"temp_coretemp.package": 50.0}, now=101.5) is None)
check("重新升温 102s 不触发", g.feed({"temp_coretemp.package": 79.0}, now=102.0) is None)
check("差 2s 不触发", g.feed({"temp_coretemp.package": 79.0}, now=104.0) is None)
trig = g.feed({"temp_coretemp.package": 79.0}, now=105.5)
check("持续 3s 后触发", trig is not None, str(trig))
check("触发的 key/名字对", bool(trig) and trig["key"] == "temp_coretemp.package"
      and "CPU" in trig["name"], trig and trig["name"])
check("阈值记的是生效值 78", bool(trig) and trig["limit"] == 78.0, trig and str(trig["limit"]))
check("持续越线继续报", g.feed({"temp_coretemp.package": 79.5}, now=106.5) is not None)
check("降温后解除", g.feed({"temp_coretemp.package": 60.0}, now=107.0) is None)
check("重新升温需要再攒 3s", g.feed({"temp_coretemp.package": 79.0}, now=108.0) is None)

print("\n③ 关掉后完全不触发")
g2 = thermal.ThermalGuard(False, 92.0, 3.0, {"temp_x.a": 80.0})
out = None
for i in range(10):
    out = g2.feed({"temp_x.a": 99.0}, now=100.0 + i)
check("enabled=False 永不触发", out is None)
check("关掉时 describe 说明风险", "关闭" in g2.describe(), g2.describe())

print("\n④ 预警与最差余量")
g3 = thermal.ThermalGuard(True, 92.0, 3.0, {})
check("88℃ 给出预警", len(g3.warnings({"temp_amdgpu.edge": 88.0})) == 1)
check("70℃ 不预警", len(g3.warnings({"temp_amdgpu.edge": 70.0})) == 0)
worst = g3.worst({"temp_amdgpu.edge": 88.0, "temp_coretemp.pkg": 60.0})
check("worst 指向更接近阈值的探头", bool(worst) and "显卡" in worst[0], str(worst))

print("\n⑤ 勾选计划：多卡 + 项目")
src = Source("probes/v620")
gpus = [{"card": "card0", "index": 0, "name": "V620"}, {"card": "card1", "index": 1, "name": "V620"}]
plan = B.burn_plan(["cpu", "mem", "gpu"], gpus=gpus, seconds=120, nproc=8, src=src)
for c in plan["cmds"]:
    print("     -", c["label"], "→", " ".join(c["argv"])[:90])
print("   blocked:", plan["blocked"])
allargs = " ".join(" ".join(c["argv"]) for c in plan["cmds"])
check("CPU 项在计划里", "stress-ng" in allargs)
check("时长透传 --timeout 120", "--timeout 120" in allargs or "-t 120" in allargs, allargs[:80])
labs = " ".join(c["label"] for c in plan["cmds"])   # burn_plan 把卡名放 label（没有 cwd 字段——旧断言锚错了键，只在 blocked 分支才可能过）
check("每勾一张卡一份 GPU 任务（或明确报缺工具）",
      bool(plan["blocked"]) or ("card0" in labs and "card1" in labs), labs[:120])
p2 = B.burn_plan([], gpus=[], seconds=60, src=src)
check("什么都不勾 → 空计划 + 提示", not p2["cmds"], str(p2["blocked"]))
p3 = B.burn_plan(["cpu"], gpus=[], seconds=60, src=src)
check("不勾显卡就不该有 GPU 任务", not any("GPU" in c["label"] for c in p3["cmds"]))

print("\n⑥ 场景兼容（CLI 老写法）")
for k in B.BURN_SCENARIOS:
    sp = B.burn_plan(B.BURN_SCENARIOS[k]["items"], seconds=60, src=src)
    check(f"场景 {k} 可生成计划", bool(sp["cmds"]) or bool(sp["blocked"]), str(sp["blocked"])[:50])

print("\n" + ("ALL PASS" if not fail else f"{fail} 项 FAIL"))
sys.exit(1 if fail else 0)
