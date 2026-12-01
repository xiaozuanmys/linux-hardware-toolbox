"""GUI 自检：offscreen 起窗口、四页轮流截图。
用法: QT_QPA_PLATFORM=offscreen python tools/gui_smoke.py --fixtures probes/v620 --shots tools/shots
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--fixtures")
ap.add_argument("--shots", default="tools/shots")
args = ap.parse_args()
os.makedirs(args.shots, exist_ok=True)

from toolbox.core.sources import Source  # noqa: E402
from toolbox.gui.app import MainWindow  # noqa: E402
from toolbox.gui.widgets import QSS  # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(QSS)
src = Source(args.fixtures)
w = MainWindow(src, fixtures_mode=args.fixtures is not None)
w.show()

errors = []


def snap(name):
    app.processEvents()
    pm = w.grab()
    pm.save(os.path.join(args.shots, name + ".png"))
    print("shot:", name, pm.width(), "x", pm.height())


def wait(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.05)


wait(1.5)          # 让总览 Worker 采完
snap("01-overview")

w.nav.setCurrentRow(1)
wait(0.5)
w.burn._start()
wait(8)            # 合成曲线攒点
snap("02-burn")
w.burn._stop()

w.nav.setCurrentRow(2)
wait(0.3)
snap("03-bench")

w.nav.setCurrentRow(3)
wait(0.5)          # ToolsPage live 探测在 Windows 需要 fixtures? detect(src) live PATH 检查
snap("04-tools")

print("SMOKE OK")
