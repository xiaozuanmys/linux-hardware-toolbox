"""GUI 入口：
  python -m toolbox.gui.app                 # 真机 live
  python -m toolbox.gui.app --fixtures DIR  # 离线快照（烤机页自动用合成数据）
live 模式启动前先探测烤机/跑分工具，缺则弹窗给出安装命令。
"""
from __future__ import annotations

import argparse
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QPlainTextEdit, QPushButton,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from .. import version as V
from ..core import toolcheck
from ..core.sources import Source
from .about import AboutPage
from .pages import BenchPage, BurnPage, OverviewPage, ToolsPage
from .widgets import QSS

NAV = [("🖥", "硬件总览"), ("🔥", "烤机 · 实时曲线"), ("⚡", "基准测试"),
       ("🧰", "工具探测"), ("ℹ️", "关于")]
KEY_TOOLS = ["stress-ng", "sysbench", "fio", "gcc", "gpu-burn", "smartctl", "nvme", "sensors"]


class StartupCheckDialog(QDialog):
    def __init__(self, missing, mgr, install_cmd, parent=None):
        super().__init__(parent)
        self.setWindowTitle("启动检查 · 依赖工具缺失")
        self.resize(560, 330)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(10)
        t = QLabel("检测到缺少基准测试/烤机所需工具")
        t.setProperty("mid", "1")
        lay.addWidget(t)
        s = QLabel("缺少：" + "、".join(missing) + f"\n包管理器：{mgr}。安装命令如下（工具箱不会自动执行 sudo，请复制到终端执行）：")
        s.setProperty("dim", "1")
        s.setWordWrap(True)
        lay.addWidget(s)
        self.cmd = QPlainTextEdit(install_cmd)
        self.cmd.setReadOnly(True)
        self.cmd.setFixedHeight(88)
        lay.addWidget(self.cmd)
        row = QHBoxLayout()
        btn_copy = QPushButton("复制安装命令")
        btn_copy.setProperty("primary", "1")
        btn_go = QPushButton("跳过，进入工具箱")
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(install_cmd))
        btn_go.clicked.connect(self.accept)
        row.addStretch()
        row.addWidget(btn_copy)
        row.addWidget(btn_go)
        lay.addLayout(row)


class MainWindow(QMainWindow):
    def __init__(self, src: Source, fixtures_mode: bool):
        super().__init__()
        self.setWindowTitle(f"{V.NAME_CN} v{V.VERSION}" + ("　[离线快照模式]" if fixtures_mode else ""))
        self.resize(1280, 820)
        root = QWidget()
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # 左侧栏：容器宽度必须锁死。之前 nav 限了 200px，但 left 这个 QWidget 被
        # QHBoxLayout 按 sizeHint 撑开，窗口拉宽时还跟着长 → 导航右边拖出一条空白。
        left = QWidget()
        left.setFixedWidth(208)
        left.setObjectName("sidebar")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        brand = QLabel("🧪 硬件工具箱")
        brand.setStyleSheet("font-size:17px;font-weight:800;padding:18px 16px 12px;color:#e9efff;")
        self.nav = QListWidget()
        self.nav.setIconSize(self.nav.iconSize())
        self.nav.setFixedWidth(208)
        self.nav.setFocusPolicy(Qt.NoFocus)
        # 导航就 5 项，绝不能滚：滚了看着像 bug（钻 11-28 指出）。锁死高度 + 关掉滚动条和滚轮。
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.setDragEnabled(False)
        self.nav.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        for _emo, name in NAV:
            it = QListWidgetItem(f"　{name}")
            it.setSizeHint(QSize(0, 44))                 # 行高写死，别让全局 QSS 的 padding 撑高
            self.nav.addItem(it)
        self.nav.setFixedHeight(len(NAV) * 52 + 14)      # 行数 ×(44 高 + 8 间距) + 内边距
        # 不滚动靠「内容高度 == 控件高度」保证（滚动上限=0），别给 viewport 赋 wheelEvent——
        # PySide6 里实例属性赋值不是虚函数重写，只会让人误以为修好了。
        self.nav.setStyleSheet(
            "QListWidget{background:transparent;border:none;padding:6px;}"
            "QListWidget::item{height:44px;border-radius:12px;padding:0 10px;margin:4px 8px;color:#9a9aa3;}"
            "QListWidget::item:selected{background:rgba(90,130,255,.16);color:#e9efff;}"
            "QListWidget::item:hover{background:rgba(255,255,255,.04);}")
        self.stack = QStackedWidget()
        self.overview = OverviewPage(src)
        self.burn = BurnPage(src, synthetic=fixtures_mode)
        self.bench = BenchPage(src)
        self.tools = ToolsPage(src)
        self.about = AboutPage(src, fixtures_mode)
        for p in (self.overview, self.burn, self.bench, self.tools, self.about):
            self.stack.addWidget(p)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        lv.addWidget(brand)
        lv.addWidget(self.nav)
        lv.addStretch()
        # 侧栏底部：版本入口（点开就是关于页），和关于页里的版本号是同一个来源
        ver = QLabel(f" v{V.VERSION} · {V.RELEASE_DATE}\n 更新记录 ›")
        ver.setProperty("micro", "1")     # 版本号 = L6 微注
        ver.setCursor(Qt.PointingHandCursor)
        ver.setStyleSheet("padding:12px 16px;line-height:150%;")
        ver.mousePressEvent = lambda ev: self.nav.setCurrentRow(len(NAV) - 1)
        lv.addWidget(ver)
        lay.addWidget(left)
        lay.addWidget(self.stack, 1)      # 内容区吃掉全部剩余宽度，空白不会再长出来
        self.setCentralWidget(root)
        self.statusBar().showMessage(f"{V.NAME_CN} v{V.VERSION} ｜ " +
                               ("离线快照模式：数据来自 " + str(src.fixture_dir)
                                if fixtures_mode else "在线采集模式"))
        self.statusBar().setStyleSheet("color:#6f6f7a;background:#050507;border-top:1px solid #1c1c22;")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures")
    ap.add_argument("--no-check", action="store_true")
    args = ap.parse_args()
    src = Source(args.fixtures)
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    # 启动前工具探测（仅 live Linux；fixture 离线模式跳过）
    if not args.fixtures and not args.no_check:
        try:
            d = toolcheck.detect(src)
            vendors = toolcheck.gpu_vendors(src)   # 厂商无关的工具不进缺失清单（AMD 机器不要提 gpu-burn）
            missing = [t["tool"] for t in d["tools"]
                       if not t["present"] and t["tool"] in KEY_TOOLS
                       and toolcheck.key_tool_relevant(t["tool"], vendors)]
            if missing:
                cmd = toolcheck.install_cmd(d["pkg_manager"], missing)
                StartupCheckDialog(missing, d["pkg_manager"], cmd).exec()
        except Exception:
            pass
    w = MainWindow(src, fixtures_mode=args.fixtures is not None)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
