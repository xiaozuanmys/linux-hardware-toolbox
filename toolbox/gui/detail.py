"""硬件详情弹窗。

排版踩过的坑（钻 11-28 指出"所有的详情排版有问题"）：
  · 旧版每个小表都设 maxHeight → 弹窗外层滚动条里套一排表内滚动条；现在表格一律按行数撑开，
    只有超长表（>36 行）才自己滚。
  · "基本信息"用两列表格 → "项"列吃掉半屏、值被挤断。改成标签定宽 + 值列换行铺满。
  · 两列的长表（32 核频率那种）改成多列 chip 网格，高度直接砍掉四分之三。
  · 标题和副标题同一行挤着 → 分两行。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .widgets import wrap_label


class DetailDialog(QDialog):
    """hwinfo.detail() 的返回 → 结构化详情 + 原始输出两个页签。"""

    def __init__(self, data: dict, parent=None):
        super().__init__(parent)
        self.data = data or {}
        self.setWindowTitle(f"{self.data.get('title', '详情')} · 硬件工具箱")
        self.resize(900, 640)
        self.setMinimumWidth(480)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(10)

        t = QLabel(self.data.get("title", "详情"))
        t.setProperty("mid", "1")
        v.addWidget(t)
        v.addWidget(wrap_label(self.data.get("subtitle", ""), "faint"))

        tabs = QTabWidget()
        v.addWidget(tabs, 1)
        page = QWidget()
        pv = QVBoxLayout(page)
        pv.setContentsMargins(12, 12, 12, 12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        hv = QVBoxLayout(host)
        hv.setContentsMargins(2, 2, 8, 16)
        hv.setSpacing(16)
        rows = self.data.get("rows") or []
        if rows:
            hv.addWidget(self._mk_kv("基本信息", rows))
        for tb in self.data.get("tables") or []:
            hv.addWidget(self._mk_block(tb.get("name", ""), tb.get("headers") or [],
                                        tb.get("rows") or []))
        if not rows and not (self.data.get("tables") or []):
            hv.addWidget(wrap_label("该项未读取到数据，通常需要 root 权限。", "faint"))
        hv.addStretch()
        scroll.setWidget(host)
        pv.addWidget(scroll)
        tabs.addTab(page, "详情")

        raw = (self.data.get("raw") or "").strip()
        if raw:
            pe = QPlainTextEdit()
            pe.setReadOnly(True)
            pe.setPlainText(raw)
            pe.setLineWrapMode(QPlainTextEdit.NoWrap)
            tabs.addTab(pe, "原始输出")

        foot = QHBoxLayout()
        foot.addWidget(wrap_label("数据来自本机 sysfs 与命令输出；标注「需 root」的项目需以 sudo 执行后读取。",
                                  "micro"), 1)
        btn_copy = QPushButton("复制全部")
        btn_copy.clicked.connect(self._copy)
        btn_ok = QPushButton("关闭")
        btn_ok.setProperty("primary", "1")
        btn_ok.clicked.connect(self.accept)
        foot.addWidget(btn_copy)
        foot.addWidget(btn_ok)
        v.addLayout(foot)

    # ---------------- 基本信息：标签定宽 + 值换行铺满 ----------------
    @staticmethod
    def _mk_kv(name: str, rows: list) -> QWidget:
        box = QFrame()
        bv = QVBoxLayout(box)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(6)
        head = QLabel(name)
        head.setProperty("mid", "1")
        bv.addWidget(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.setContentsMargins(2, 2, 0, 0)
        for r, item in enumerate(rows):
            k, val = (list(item) + [""])[:2]
            kl = QLabel(str(k))
            kl.setProperty("faint", "1")
            kl.setMinimumWidth(148)
            kl.setMaximumWidth(196)
            kl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            kl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            vl = wrap_label("" if val in (None, "") else str(val))
            grid.addWidget(kl, r, 0)
            grid.addWidget(vl, r, 1)
        grid.setColumnStretch(1, 1)
        bv.addLayout(grid)
        return box

    # ---------------- 子表：短值两列表 → chip 网格；其余 → 不滚动表格 ----------------
    @classmethod
    def _mk_block(cls, name: str, headers: list, rows: list) -> QWidget:
        box = QFrame()
        bv = QVBoxLayout(box)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(6)
        titled = name if not rows or "（" in name else f"{name}（{len(rows)}）"
        head = QLabel(titled)
        head.setProperty("mid", "1")
        bv.addWidget(head)
        if not rows:
            bv.addWidget(wrap_label("无数据", "faint"))
            return box

        def short(v):
            return len(str(v)) <= 14

        if len(headers) == 2 and len(rows) > 10 and all(short(a) and short(b) for a, b in rows):
            grid = QGridLayout()
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(4)
            cols = 4
            for i, (a, b) in enumerate(rows):
                kl = QLabel(str(a))
                kl.setProperty("faint", "1")
                val = QLabel(str(b))
                val.setProperty("chip", "1")
                grid.addWidget(kl, i // cols, (i % cols) * 2, Qt.AlignRight | Qt.AlignVCenter)
                grid.addWidget(val, i // cols, (i % cols) * 2 + 1)
            for c in range(cols * 2):
                grid.setColumnStretch(c, 1)
            bv.addLayout(grid)
            return box

        tw = QTableWidget(len(rows), max(len(headers), 1))
        tw.setHorizontalHeaderLabels(headers or ["-"])
        tw.verticalHeader().setVisible(False)
        tw.setEditTriggers(QTableWidget.NoEditTriggers)
        tw.setSelectionBehavior(QTableWidget.SelectRows)
        tw.setAlternatingRowColors(True)
        tw.setWordWrap(True)
        tw.setShowGrid(False)
        hh = tw.horizontalHeader()
        hh.setHighlightSections(False)
        if len(headers) == 2:
            hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
            hh.setSectionResizeMode(1, QHeaderView.Stretch)
        else:
            hh.setSectionResizeMode(QHeaderView.ResizeToContents)
            hh.setStretchLastSection(True)
        for r, row in enumerate(rows):
            for c in range(max(len(headers), 1)):
                val = "" if c >= len(row) or row[c] is None else str(row[c])
                it = QTableWidgetItem(val)
                it.setToolTip(val)
                it.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                tw.setItem(r, c, it)
        if len(rows) > 36:      # 只有超长表才自己滚，否则外层滚动条就够了
            tw.setMaximumHeight(420)
            tw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            tw.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        else:
            tw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            tw.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        bv.addWidget(tw)
        tw.resizeRowsToContents()
        return box

    # ---------------- ----------------
    def plain_text(self) -> str:
        out = [self.data.get("title", ""), self.data.get("subtitle", ""), ""]
        for k, v in self.data.get("rows") or []:
            out.append(f"{k}\t{v}")
        for tb in self.data.get("tables") or []:
            out += ["", f"## {tb.get('name', '')}", "\t".join(tb.get("headers") or [])]
            out += ["\t".join(str(x) for x in r) for r in tb.get("rows") or []]
        if self.data.get("raw"):
            out += ["", "## 原始输出", self.data["raw"]]
        return "\n".join(out)

    def _copy(self):
        QApplication.clipboard().setText(self.plain_text())
