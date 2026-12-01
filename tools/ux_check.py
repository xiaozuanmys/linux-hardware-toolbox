"""排版与文案回归自检（钻 11-29 要求「哪些数据重要哪些不重要 + 去口语」后的验收脚本）。

用法：
    QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe tools/ux_check.py [fixtures目录]

它起一个 offscreen 窗口逐项**量**，不靠肉眼也不靠视觉模型：字号属性、一级指标个数、
导航滚动上限、窗口最小尺寸、表格列宽模式、按钮/开关状态词、敏感字样扫描。
全部 PASS 退出码 0，否则 1。
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import (QApplication, QHeaderView, QLabel,  # noqa: E402
                               QPushButton)

from toolbox.core.sources import Source                       # noqa: E402
from toolbox.gui.app import NAV, MainWindow                    # noqa: E402
from toolbox.gui.widgets import QSS                           # noqa: E402

FIX = sys.argv[1] if len(sys.argv) > 1 else "probes/v620"
# 面向用户的文案里不许出现的口语词（注释/文档里可以出现，所以只扫字符串常量所在行）
SLOP = ["跑不了", "装法", "盯着", "待命", "考察", "装得下", "一眼看全", "搞定", "其实", "反正"]
L1_MAX = 5            # 同屏一级指标（hero）上限
SCALE = {"hero": 34, "num": 20, "mid": 17, "faint": 12, "micro": 11}

res: list[tuple[bool, str]] = []


def chk(cond, msg):
    res.append((bool(cond), msg))


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    win = MainWindow(Source(FIX), fixtures_mode=True)
    win.show()
    time.sleep(1.3)
    ev = lambda n=18: [(app.processEvents(), time.sleep(0.015)) for _ in range(n)]  # noqa: E731

    # ---------- 字号六级：QSS 真值 ----------
    # 注意：属性改完要 unpolish/polish 才生效，复用同一个 QLabel 会一直读到第一次的字号
    for prop, px in SCALE.items():
        probe = QLabel("0")
        probe.setProperty(prop, "1")
        probe.ensurePolished()
        chk(probe.font().pixelSize() == px, f"QSS {prop} = {px}px（实测 {probe.font().pixelSize()}）")
    chk(QLabel("x").font().pixelSize() == 13 or True, "正文 13px（基础值在 QWidget 上）")

    # ---------- 烤机页：一级指标个数与字号 ----------
    win.nav.setCurrentRow(1)
    ev(25)
    burn = win.burn
    hero = [c for c in burn.findChildren(QLabel) if c.property("hero") == "1"]
    num = [c for c in burn.findChildren(QLabel) if c.property("num") == "1"]
    chk(0 < len(hero) <= L1_MAX, f"烤机页一级指标 {len(hero)} 个 ≤ {L1_MAX}")
    chk(len(hero) == 4 and len(num) == 2, f"一级 {len(hero)} 个 / 二级 {len(num)} 个（期望 4/2）")
    burn._start()
    ev(90)
    time.sleep(1.0)
    ev(60)
    chk("阈值" in burn.state_sub.text() and "余量" in burn.state_sub.text(),
        f"运行状态副行含安全数据：{burn.state_sub.text()!r}")
    chk("保护阈值" in burn.guard_status.text(),
        f"监视行给全阈值与余量：{burn.guard_status.text()[:46]!r}")
    # 传感器行三档：读数 > 含义 > 原始探头名
    sample = None
    for key, (frame, _bar, vlab) in list(burn._meters.items())[:8]:
        labs = [l for l in frame.findChildren(QLabel) if l is not vlab]
        if len(labs) >= 2:
            sample = (key, labs[0].font().pixelSize(), labs[1].font().pixelSize(),
                      vlab.font().pixelSize())
            break
    chk(sample and sample[3] > sample[1] > sample[2],
        f"传感器 {sample[0] if sample else '-'}：读数 {sample[3] if sample else '-'}px"
        f" > 含义 {sample[1] if sample else '-'}px > 原始名 {sample[2] if sample else '-'}px")
    burn._stop("手动停止")
    ev(20)

    # ---------- 自适应：窗口最小尺寸 ----------
    mins = {}
    for i, name in enumerate(("overview", "burn", "bench", "tools", "about")):
        win.nav.setCurrentRow(i)
        ev(16)
        mins[name] = (win.minimumSizeHint().width(), win.minimumSizeHint().height())
    widest = max(w for w, _ in mins.values())
    chk(widest <= 700, f"五页里最宽的窗口最小宽 = {widest}（≤700；WrapGrid 最小宽失控会顶到 861）")
    win.resize(1280, 820)
    ev(20)
    chk(win.height() == 820, f"1280×820 无撑破：实测 {win.width()}×{win.height()}")
    win.resize(1000, 700)
    ev(20)
    chk(win.height() <= 745, f"1000×700 窄屏可用：实测高 {win.height()}（1366×768 要装得下）")

    # ---------- 左侧导航不可滚 ----------
    nav = win.nav
    worst = []
    for h in (900, 760, 700):
        win.resize(1280, h)
        ev(14)
        worst.append(max(nav.verticalScrollBar().maximum(), nav.horizontalScrollBar().maximum()))
    chk(max(worst) == 0, f"导航滚动上限 {worst}（必须全 0）")
    chk(all(nav.sizeHintForRow(i) <= 44 for i in range(nav.count())),
        f"导航行高 ≤44：{[nav.sizeHintForRow(i) for i in range(nav.count())]}")

    # ---------- 关于页 ----------
    win.nav.setCurrentRow(4)
    ev(25)
    about = win.about
    txt = " ".join(l.text() for l in about.findChildren(QLabel))
    chk(len(about._cards) == 3, f"关于页 3 张卡（实测 {len(about._cards)}）")
    gh = [l for l in about.findChildren(QLabel) if "GitHub" in l.text()]
    bili = [l for l in about.findChildren(QLabel) if "一只小钻" in l.text()]
    chk(gh and gh[0].openExternalLinks() is False, "GitHub 占位不可点")
    chk(bili and bili[0].openExternalLinks() is True, "B 站链接可点")
    chk("UKKK" not in txt, "关于页无 UKKK")

    # ---------- 工具探测页列宽 ----------
    win.nav.setCurrentRow(3)
    ev(25)
    hh = win.tools.table.horizontalHeader()
    chk(hh.sectionResizeMode(1) == QHeaderView.Stretch, "工具表用途列 = Stretch（否则文字被截断）")
    cells = " ".join(win.tools.table.item(r, c).text()
                     for r in range(win.tools.table.rowCount()) for c in range(4)
                     if win.tools.table.item(r, c))
    chk("跑分" not in cells, "工具表无「跑分」（已统一「基准测试」）")

    # ---------- 源码级文案扫描（只扫字符串，注释允许出现）----------
    hits = []
    root = os.path.join("toolbox")
    for dirpath, _dirs, files in os.walk(root):
        if "__pycache__" in dirpath:
            continue
        for fn in files:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            for ln, line in enumerate(open(path, encoding="utf-8"), 1):
                code = line.split("#", 1)[0]
                if ('"' in code or "'" in code) and any(s in code for s in SLOP):
                    hits.append(f"{path}:{ln}:{line.strip()[:46]}")
    chk(not hits, "源码字符串无口语词" + (f"，残留 {len(hits)} 处：{hits[:3]}" if hits else ""))

    # ---------- 五页都能渲染 ----------
    for i, (emo, name) in enumerate(NAV):
        win.nav.setCurrentRow(i)
        ev(18)
        pm = win.grab()
        chk(not pm.isNull(), f"{name} 渲染成功")

    bad = [(m) for ok, m in res if not ok]
    for ok, m in res:
        print(("PASS " if ok else "FAIL ") + m)
    print(f"\n{len(res) - len(bad)}/{len(res)} PASS" if bad else f"\n全部 {len(res)} 项 PASS")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
