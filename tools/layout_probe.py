"""布局诊断：打印总览页每个卡片的几何 + 容器/视口宽度，定位空白块来源。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication  # noqa: E402

from toolbox.core.sources import Source  # noqa: E402
from toolbox.gui.app import MainWindow  # noqa: E402
from toolbox.gui.widgets import QSS  # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(QSS)
src = Source(sys.argv[1] if len(sys.argv) > 1 else "probes/v620")
w = MainWindow(src, fixtures_mode=True)
w.resize(1280, 820)
w.show()
end = time.time() + 2.5
while time.time() < end:
    app.processEvents()
    time.sleep(0.03)

print("window      :", w.width(), w.height(), "minHint:", w.minimumSizeHint().width())
print("central     :", w.centralWidget().width())
ov = w.overview
print("page        :", ov.width(), ov.height(), "minHint:", ov.minimumSizeHint().width())
print("scroll      :", ov.scroll.width(), "viewport:", ov.scroll.viewport().width())
print("grid_host   :", ov.grid_host.width(), "minHintW:", ov.grid_host.minimumSizeHint().width(),
      "sizeHintW:", ov.grid_host.sizeHint().width())
print("grid margins:", ov.grid.contentsMargins().left(), ov.grid.contentsMargins().right())
for i in range(ov.grid.count()):
    it = ov.grid.itemAt(i)
    wi = it.widget()
    if wi:
        print(f"  cell{i} pos=({wi.x()},{wi.y()}) size={wi.width()}x{wi.height()} "
              f"minW={wi.minimumSizeHint().width()}")
for c in range(3):
    print(f"  col{c} minW={ov.grid.columnMinimumWidth(c)} stretch={ov.grid.columnStretch(c)}")
print("nav         :", w.nav.width(), "stack:", w.stack.width())
# 烤机页
bp = w.burn
print("burnpage minHintW:", bp.minimumSizeHint().width(), "kpi widths:",
      [(c.width(), c.minimumWidth(), c.maximumWidth()) for c, _a, _b in bp.kpis.values()])
