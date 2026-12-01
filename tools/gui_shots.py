r"""多窗口尺寸截图自检（GUI 自适应回归用）。

用法（PowerShell）:
  $env:QT_QPA_PLATFORM="windows"; .\.venv\Scripts\python.exe tools\gui_shots.py --fixtures probes\v620 --shots tools\shots-fix
Linux/offscreen 也可跑，但 offscreen 无字体，截图全是豆腐块，仅供查布局。
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--fixtures")
ap.add_argument("--shots", default="tools/shots-fix")
ap.add_argument("--sizes", default="1280x820,1000x700,1680x950")
ap.add_argument("--page", default="all", help="all|overview|burn|bench|tools|about")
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


def wait(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.03)


def _hard_stop():
    """无论如何都要把截图期间起的真负载杀掉：负载用 start_new_session 起进程组，
    脚本异常/被 timeout 打断时不收拾就会孤儿烤机（2026-12-01 MI210 实际泄漏过一次
    hip-burn -t 600，把 GPU 白烤了 8 分钟）。"""
    try:
        if hasattr(w, "burn"):
            w.burn._stop()
            app.processEvents()
    except Exception:
        pass


def snap(name):
    app.processEvents()
    pm = w.grab()
    pm.save(os.path.join(args.shots, name + ".png"))
    print("shot:", name, pm.width(), "x", pm.height(), flush=True)


wait(2.0)
# 截图统一只烤 CPU：显卡框有异步 worker 回填逻辑，明确取消勾选保证确定性与安全
for _b in getattr(w.burn, "gpu_boxes", []):
    _b["box"].setChecked(False)
import atexit
import signal as _sig
atexit.register(_hard_stop)
for _s in (_sig.SIGINT, _sig.SIGTERM):
    try:
        _sig.signal(_s, lambda *_: (_hard_stop(), sys.exit(1)))
    except (ValueError, OSError):
        pass
try:
  for spec in args.sizes.split(","):
    ww, hh = (int(x) for x in spec.lower().split("x"))
    w.resize(ww, hh)
    wait(1.2)
    if args.page in ("all", "overview"):
        w.nav.setCurrentRow(0)
        wait(0.8)
        snap(f"overview-{ww}x{hh}")
    if args.page in ("all", "burn"):
        w.nav.setCurrentRow(1)
        wait(0.4)
        if not w.burn.timer.isActive():
            w.burn._start()
        wait(6)
        snap(f"burn-{ww}x{hh}")
    if args.page in ("all", "bench"):
        w.nav.setCurrentRow(2)
        wait(0.4)
        snap(f"bench-{ww}x{hh}")
    if args.page in ("all", "tools"):
        w.nav.setCurrentRow(3)
        wait(0.6)
        snap(f"tools-{ww}x{hh}")
    if args.page in ("all", "about"):
        w.nav.setCurrentRow(4)
        wait(0.6)
        snap(f"about-{ww}x{hh}")
finally:
  _hard_stop()
print("SHOTS OK")
