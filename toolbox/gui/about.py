"""关于页：钻 11-28 拍板只留三张卡 —— 关于 / 开发 / 版本更新，别再加回运行环境、
上游依赖、使用须知（version.py 里的 UPSTREAM 作为数据保留，页面不显示）。

设计语言跟着硬件总览走（同一批 HiCard + cat_row + stat + chip + Bento 自适应），不另起一套视觉。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from .. import version as V
from .draw import ACCENT, WARN, HiCard
from .widgets import BentoHost, bento_layout, chip, cat_row, link_label, stat, wrap_label

MEM_C = "#a78bfa"
ACC = QColor(ACCENT)


class AboutPage(QWidget):
    def __init__(self, src=None, fixtures_mode: bool = False):
        super().__init__()
        self.src = src
        self.fixtures_mode = fixtures_mode
        self._show_all = False
        self._cols = -1
        self._cards = []

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 12)
        v.setSpacing(12)
        head = QLabel("关于")
        head.setProperty("mid", "1")
        v.addWidget(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.host = BentoHost()
        self.grid = QGridLayout(self.host)
        self.grid.setContentsMargins(2, 2, 2, 2)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(14)
        self.scroll.setWidget(self.host)
        v.addWidget(self.scroll, 1)
        self.host.width_changed.connect(self._relayout)

        foot = wrap_label("本工具仅在本地读取 /sys 及系统命令输出，不联网，不上传任何硬件信息。", "faint")
        foot.setStyleSheet("font-size:11px;")   # L6 微注
        v.addWidget(foot)
        self._build()

    # ---------------------------------------------------------------- 卡片
    def _card(self, color, cat: str, span: int = 1) -> HiCard:
        card = HiCard(color)
        card.body.addLayout(cat_row(color, cat))
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._cards.append({"card": card, "span": span})
        return card

    def _build(self):        # noqa: C901 —— 全是排版组装，拆开反而看不清
        cur = V.release_by_version(V.VERSION)

        # ---------- 主卡 ----------
        c = self._card(ACCENT, "ABOUT · 关于", span=2)
        ver = stat(f"v{V.VERSION}", sub=V.NAME_CN, prop="mid")
        ver.setStyleSheet("font-size:20px; font-weight:700;")   # L2：版本号 20px/700（本页无 34px 关键指标，不用 L1）
        c.body.addWidget(ver)
        c.body.addWidget(wrap_label(V.TAGLINE, "dim"))
        chips = QHBoxLayout()
        chips.setSpacing(8)
        for badge in (chip(f"当前版本 v{V.VERSION}", on=True),
                      chip(f"更新日期 {V.RELEASE_DATE}"),
                      chip("离线快照模式" if self.fixtures_mode else "在线采集模式")):
            chips.addWidget(badge)
        chips.addStretch()
        c.body.addLayout(chips)
        links = QHBoxLayout()
        links.setSpacing(14)
        links.addWidget(link_label("GitHub 项目地址", "" if V.REPO_PLACEHOLDER else V.REPO_URL,
                                   V.REPO_URL or ""))
        links.addStretch()
        c.body.addLayout(links)
        if V.REPO_PLACEHOLDER:
            repo_note = wrap_label(f"仓库尚未创建，当前地址为占位：{V.REPO_URL}；"
                                   "仓库建立后，将 version.py 中的 REPO_PLACEHOLDER 设为 False，"
                                   "即显示为可点击链接。", "faint")
            repo_note.setStyleSheet("font-size:11px;")   # L6 微注
            c.body.addWidget(repo_note)

        # ---------- 开发者 ----------
        c = self._card(MEM_C, "AUTHORS · 开发")
        for a in V.AUTHORS:
            name = QLabel(a["name"])
            name.setProperty("mid", "1")
            c.body.addWidget(name)
            role = wrap_label(a["role"], "faint")
            role.setStyleSheet("font-size:12px; color:#8a8a94;")   # L5 次要
            c.body.addWidget(role)
            if a["via"] == "bilibili":
                c.body.addWidget(link_label(f"B 站 @{V.BILI_NAME}", V.BILI_URL, "跳转至 B 站主页"))
            else:
                a_note = wrap_label(a.get("note", ""), "dim")
                a_note.setStyleSheet("font-size:11px; color:#6f6f7a;")   # L6 微注
                c.body.addWidget(a_note)
            c.body.addSpacing(6)

        # ---------- 版本更新 ----------
        shown = V.RELEASES if self._show_all else V.RELEASES[:2]
        btns = []
        toggle = QToolButton()
        toggle.setText("收起更新记录" if self._show_all else f"显示全部 {len(V.RELEASES)} 个版本")
        toggle.setAutoRaise(True)
        toggle.setCursor(Qt.PointingHandCursor)
        toggle.clicked.connect(self._toggle_history)
        btns.append(toggle)
        c = self._card(WARN, "RELEASE NOTES · 版本更新", span=2)
        hv = QVBoxLayout()
        hv.setSpacing(12)
        for i, rel in enumerate(shown):
            row = QHBoxLayout()
            lab = QLabel(f"v{rel['v']}")
            lab.setProperty("mid" if i == 0 else "dim", "1")
            d = QLabel(rel["date"])
            d.setProperty("faint", "1")
            d.setStyleSheet("font-size:11px;")   # L6：日期 11px/#6f6f7a
            tag = chip("当前版本", on=True) if i == 0 else None
            row.addWidget(lab)
            row.addWidget(d)
            if tag:
                row.addWidget(tag)
            row.addStretch()
            hv.addLayout(row)
            for note in rel["notes"]:
                bl = wrap_label("· " + note, "dim" if i == 0 else "faint")
                bl.setContentsMargins(14, 0, 0, 0)
                hv.addWidget(bl)
        c.body.addLayout(hv)
        c.body.addWidget(toggle, 0, Qt.AlignLeft)

        # 同一行里矮卡片会被高卡片拉开行距 → 每张卡底部补一个弹簧，多余高度去底部
        for cd in self._cards:
            cd["card"].body.addStretch()

        self._cols = -1
        self._relayout(self.host.width() or self.width())

    # ---------------------------------------------------------------- 自适应
    def _toggle_history(self):
        self._show_all = not self._show_all
        for cd in self._cards:
            self.grid.removeWidget(cd["card"])
            cd["card"].setParent(None)
            cd["card"].deleteLater()
        self._cards = []
        self._build()

    def _relayout(self, width):
        if not self._cards:
            return
        cards = [{"widget": cd["card"], "span": cd["span"]} for cd in self._cards]
        cols = bento_layout(self.grid, cards, width)
        if cols != self._cols:
            self._cols = cols
