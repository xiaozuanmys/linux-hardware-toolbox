"""验收：显卡勾选框必须可点（enabled），GPU 缺负载器只写提示不禁用。

用法: QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe tools/gpu_check.py probes/v620
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication                     # noqa: E402

from toolbox.core.sources import Source                        # noqa: E402
from toolbox.gui.app import MainWindow                         # noqa: E402
from toolbox.gui.widgets import QSS                            # noqa: E402

sys.stdout.reconfigure(line_buffering=True)
app = QApplication(sys.argv)
app.setStyleSheet(QSS)
src = Source(sys.argv[1] if len(sys.argv) > 1 else "probes/v620")
w = MainWindow(src, fixtures_mode=True)
w.show()
w.nav.setCurrentRow(1)
end = time.time() + 5
while time.time() < end:
    app.processEvents()
    time.sleep(0.03)

b = w.burn
print(f"后端: {b._backend['key'] if b._backend else None}  说明: {b._backend_note[:60]}")
print(f"显卡勾选框 {len(b.gpu_boxes)} 个：")
bad = 0
for g in b.gpu_boxes:
    cb = g["box"]
    print(f"   {'可点' if cb.isEnabled() else '禁用 ←问题'} 「{cb.text()}」 checked={cb.isChecked()}")
    bad += 0 if cb.isEnabled() else 1
    cb.setChecked(True)
app.processEvents()
print("预览:", b.preview.text())
print("红字:", b.blocked.text())
print("勾选后 _sel_gpus:", [g["card"] for g in b._sel_gpus()])

# 模拟点开始（合成模式不会真起进程）
b._start()
print("合成模式已启动:", b.timer.isActive())
b._stop("自检结束")

# 总览卡片可点（只建弹窗不 exec，exec 会把自检脚本卡死）
cards = w.overview._cards
print(f"总览卡片 {len(cards)} 张")
from toolbox.core import hwinfo                                # noqa: E402
from toolbox.gui.widgets import DetailDialog                   # noqa: E402
data = hwinfo.detail("cpu", "", src=src, rep=w.overview.rep)
dlg = DetailDialog(data, w)
print("详情弹窗构建成功：", dlg.windowTitle(), "尺寸", dlg.size().width(), "x", dlg.size().height())
sys.exit(1 if bad else 0)
