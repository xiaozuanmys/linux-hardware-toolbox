"""查窗口为什么缩不下去：每页 minimumSizeHint + 罪魁祸首控件。

用法: QT_QPA_PLATFORM=windows .venv/Scripts/python.exe tools/minsize_probe.py probes/v620
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication, QWidget          # noqa: E402

from toolbox.core.sources import Source                      # noqa: E402
from toolbox.gui.app import MainWindow                       # noqa: E402
from toolbox.gui.widgets import QSS                          # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(QSS)
src = Source(sys.argv[1] if len(sys.argv) > 1 else "probes/v620")
w = MainWindow(src, fixtures_mode=True)
w.show()

end = time.time() + 4
while time.time() < end:      # 等异步采集把卡片建出来
    app.processEvents()
    time.sleep(0.03)


def report(tag):
    print(f"[{tag}] window min={w.minimumWidth()}x{w.minimumHeight()} "
          f"minHint={w.minimumSizeHint().width()}x{w.minimumSizeHint().height()} "
          f"size={w.width()}x{w.height()}")
    for name in ("overview", "burn", "bench", "tools"):
        p = getattr(w, name)
        print(f"  {name:9s} min={p.minimumSizeHint().width()}x{p.minimumSizeHint().height():4d} "
              f"sizeHint={p.sizeHint().width()}x{p.sizeHint().height()}")


report("初始")
w.resize(1000, 700)
app.processEvents()
report("resize 1000x700 后")


def walk(widget, depth=0):
    for ch in widget.findChildren(QWidget):
        if ch.parentWidget() is not widget and depth > 0:
            continue
        mw, mh = ch.minimumSizeHint().width(), ch.minimumSizeHint().height()
        if mw > 200 or mh > 150:
            txt = ch.text()[:26].replace("\n", " ") if hasattr(ch, "text") else ""
            print("  " * (depth + 1) + f"{type(ch).__name__} minHint={mw}x{mh} "
                  f"minWH=({ch.minimumWidth()},{ch.minimumHeight()}) 「{txt}」")
        walk(ch, depth + 1)


for name in ("overview", "burn", "bench", "tools"):
    print(name + ":")
    walk(getattr(w, name), 1)
