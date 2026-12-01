"""详情弹窗截图自检：把每种 detail() 都弹出来拍一张，看排版。

用法: QT_QPA_PLATFORM=windows .venv/Scripts/python.exe tools/detail_shots.py probes/v620 [out_dir]
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication                     # noqa: E402

from toolbox.core import hwinfo                                # noqa: E402
from toolbox.core.sources import Source                        # noqa: E402
from toolbox.gui.app import MainWindow                         # noqa: E402
from toolbox.gui.widgets import DetailDialog, QSS              # noqa: E402

out = sys.argv[2] if len(sys.argv) > 2 else "tools/shots-detail"
os.makedirs(out, exist_ok=True)
app = QApplication(sys.argv)
app.setStyleSheet(QSS)
src = Source(sys.argv[1] if len(sys.argv) > 1 else "probes/v620")
w = MainWindow(src, fixtures_mode=True)
w.show()
end = time.time() + 3
while time.time() < end:
    app.processEvents()
    time.sleep(0.03)
rep = w.overview.rep or hwinfo.full_report(src)

for kind, ident in (("cpu", ""), ("mem", ""), ("gpu", "card0"), ("disk", "nvme0n1"),
                    ("pci", ""), ("system", ""), ("board", "")):
    try:
        data = hwinfo.detail(kind, ident, src=src, rep=rep)
    except Exception as e:                                  # noqa: BLE001
        print(f"{kind}: detail 失败 {type(e).__name__}: {e}")
        continue
    d = DetailDialog(data, w)
    d.resize(940, 660)
    d.show()
    for _ in range(6):
        app.processEvents()
        time.sleep(0.05)
    pm = d.grab()
    path = os.path.join(out, f"detail-{kind}.png")
    pm.save(path)
    rows = len(data.get("rows") or [])
    tbs = [(t.get("name"), len(t.get("rows") or []), len(t.get("headers") or []))
           for t in (data.get("tables") or [])]
    print(f"{kind:7s} {pm.width()}x{pm.height()} rows={rows} tables={tbs}  → {path}")
    d.close()
print("DONE")
