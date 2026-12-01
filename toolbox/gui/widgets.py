"""通用组件：卡片、后台线程、黑底新皮肤（抄 柱状图-V620.html 设计语言）。"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, QThread, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget)

from .draw import ACCENT, HiCard


QSS = """
QMainWindow, QWidget { background:#000; color:#dcdce4; font-size:13px;
  font-family:"Segoe UI","Microsoft YaHei","Noto Sans CJK SC",sans-serif; }
QListWidget { background:#050507; border:none; border-right:1px solid #1c1c22; font-size:14px; outline:none; }
QListWidget::item { padding:14px 16px; color:#9a9aa3; border-radius:12px; margin:4px 8px; }
QListWidget::item:selected { background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #4c8dff, stop:1 #3a6fe0);
  color:#ffffff; font-weight:600; }
QListWidget::item:hover:!selected { color:#dcdce4; background:rgba(255,255,255,.045); }
QLabel { background:transparent; }
/* 字号六层级：hero=L1 主指标 / num=L2 次级数值 / mid=L3 区块标题 /
   基础 13px=L4 正文 / faint=L5 次要 / micro=L6 微注。
   兼容别名：dim→faint，big→hero，big2/kpi→num（老页面不改也能渲染）。 */
QLabel[hero="1"] { font-size:34px; font-weight:800; color:#e9efff; }
QLabel[big="1"]  { font-size:34px; font-weight:800; color:#e9efff; }
QLabel[num="1"]  { font-size:20px; font-weight:700; color:#e9efff; }
QLabel[big2="1"] { font-size:20px; font-weight:700; color:#e9efff; }
QLabel[kpi="1"]  { font-size:20px; font-weight:700; color:#e9efff; }
QLabel[mid="1"]  { font-size:17px; font-weight:650; color:#ececf2; }
QLabel[faint="1"]{ color:#8a8a94; font-size:12px; }
QLabel[dim="1"]  { color:#8a8a94; font-size:12px; }
QLabel[micro="1"]{ color:#6f6f7a; font-size:11px; }
QLabel[ok="1"]   { color:#2ee6a8; font-weight:700; }
QLabel[warn="1"] { color:#ffc247; font-weight:700; }
QLabel[bad="1"]  { color:#ff7a6b; font-weight:700; }
QLabel[acc="1"]  { color:#4c8dff; font-weight:700; }
QCheckBox { color:#dcdce4; spacing:7px; }
QCheckBox:hover { color:#ffffff; }
QFrame#kpiTile { background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #141418, stop:1 #0c0c0f);
  border:1px solid #232329; border-radius:12px; }
QLabel[chip="1"] { color:#9a9aa3; background:rgba(255,255,255,.025); border:1px solid #2a2a30;
  border-radius:999px; padding:4px 13px; font-size:12px; }
QLabel[chipon="1"]{ color:#cfe0ff; background:rgba(76,141,255,.10); border:1px solid #2f4a7a;
  border-radius:999px; padding:4px 13px; font-size:12px; }
QPushButton { background:rgba(255,255,255,.05); color:#dcdce4; border:1px solid #2a2a30;
  border-radius:11px; padding:8px 18px; font-weight:600; }
QPushButton:hover { background:rgba(255,255,255,.09); border-color:#3a3a44; }
QPushButton:pressed { background:rgba(76,141,255,.22); }
QPushButton:disabled { color:#4a4a54; }
QPushButton[primary="1"] { background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #4c8dff, stop:1 #3a6fe0);
  color:#fff; border:none; }
QPushButton[primary="1"]:hover { background:#5c97ff; }
QPushButton[danger="1"] { background:rgba(255,122,107,.14); color:#ff9d91; border-color:#5c332e; }
QComboBox, QSpinBox, QLineEdit { background:#0b0b0e; border:1px solid #2a2a30; border-radius:10px;
  padding:6px 10px; color:#dcdce4; }
QComboBox::drop-down { border:none; width:24px; }
QTableView { background:#0d0d10; alternate-background-color:#111114; border:1px solid #232329;
  gridline-color:rgba(255,255,255,.05); selection-background-color:#234070; color:#c3c3cd; }
QHeaderView::section { background:#0b0b0e; color:#6f6f7a; border:1px solid #232329; padding:6px;
  font-size:12px; }
QProgressBar { background:#0b0b0e; border:1px solid #2a2a30; border-radius:9px; text-align:center;
  color:#cfd8e3; }
QProgressBar::chunk { border-radius:8px; background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #2f6bff, stop:1 #4c9dff); }
QScrollBar:vertical { background:transparent; width:10px; }
QScrollBar::handle:vertical { background:#2a2a30; border-radius:5px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; }
QScrollArea { border:none; }
QDialog { background:#0b0b0e; }
QPlainTextEdit { background:#0b0b0e; color:#9ee7c9; border:1px solid #2a2a30; border-radius:10px;
  font-family:Consolas,monospace; }
QToolTip { background:#17171c; color:#f2f2f5; border:1px solid #2a2a30; padding:6px; }
QCheckBox { color:#c9c9d2; spacing:7px; background:transparent; }
QCheckBox::indicator { width:16px; height:16px; border-radius:5px; border:1px solid #3a3a44;
  background:#0b0b0e; }
QCheckBox::indicator:hover { border-color:#4c8dff; }
QCheckBox::indicator:checked { border-color:#4c8dff;
  background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #4c8dff, stop:1 #3a6fe0); }
QCheckBox:disabled { color:#4d4d57; }
QCheckBox:disabled::indicator { border-color:#26262c; background:#08080a; }
QSpinBox:disabled, QComboBox:disabled { color:#4d4d57; }
QTableWidget { background:#0d0d10; border:1px solid #232329; border-radius:10px;
  gridline-color:rgba(255,255,255,.05); color:#c9c9d2; }
QTableWidget::item { padding:4px 6px; }
QTableWidget::item:selected { background:#234070; color:#fff; }
QTableView { background:#0d0d10; }
QTabWidget::pane { border:1px solid #232329; border-radius:10px; top:-2px; }
QTabBar::tab { background:transparent; color:#9a9aa3; padding:8px 16px; border-radius:9px;
  margin-right:4px; }
QTabBar::tab:selected { color:#fff; background:rgba(76,141,255,.18); }
QTabBar::tab:hover:!selected { color:#dcdce4; }
QStatusBar { background:#050507; color:#6f6f7a; border-top:1px solid #1c1c22; }
QStatusBar::item { border:none; }
"""


def chip(text: str, on: bool = False) -> QLabel:
    """小胶囊标签。横向策略 Ignored 是关键：否则长文本（比如显卡名）会把
    整行的 minimumWidth 顶到几百像素，窗口就缩不动了。"""
    lab = QLabel(text)
    lab.setProperty("chipon" if on else "chip", "1")
    lab.setMinimumWidth(0)
    lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return lab


def cat_row(color_hex: str, cat_text: str) -> QHBoxLayout:
    """卡片头部：彩色发光点 + 类别小字（hicat 同款）。"""
    row = QHBoxLayout()
    dot = QLabel()
    dot.setFixedSize(9, 9)
    dot.setStyleSheet(f"background:{color_hex}; border-radius:4px;")
    t = QLabel(cat_text)
    t.setProperty("faint", "1")
    row.addWidget(dot)
    row.addWidget(t)
    row.addStretch()
    return row


def card(title: str = "") -> tuple[QFrame, QVBoxLayout]:
    """兼容旧接口：HiCard + 其布局。"""
    c = HiCard(ACCENT)
    if title:
        t = QLabel(title)
        t.setProperty("faint", "1")
        c.body.insertWidget(0, t)
    return c, c.body


def kv_row(v: QVBoxLayout, k: str, val, style=None):
    row = QHBoxLayout()
    lab = QLabel(k)
    lab.setProperty("dim", "1")
    lab.setFixedWidth(150)
    val_lab = QLabel(str(val))
    if style:
        val_lab.setProperty(style, "1")
    row.addWidget(lab)
    row.addWidget(val_lab)
    row.addStretch()
    v.addLayout(row)
    return val_lab


class Worker(QThread):
    """线程池太奢侈，一把一个 QThread。fn(*args) 在工作线程执行。"""
    done = Signal(object)
    error = Signal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.done.emit(self.fn(*self.args))
        except Exception as e:  # noqa: BLE001
            self.error.emit(f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- 自适应流式行
class FlowLayout(QLayout):
    """宽度不够就换行的横向布局：KPI 卡、勾选组、chip 行都靠它做自适应。"""

    def __init__(self, parent=None, margin=0, hspacing=10, vspacing=10):
        super().__init__(parent)
        self._items = []
        self._hsp, self._vsp = hspacing, vspacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _layout(self, rect, test_only):
        x, y = rect.x(), rect.y()
        row_h = 0
        m = self.contentsMargins()
        right = rect.right() - m.right()
        for it in self._items:
            hint = it.sizeHint()
            w, h = hint.width(), hint.height()
            if row_h and x + w > right:            # 换行
                x = rect.x() + m.left()
                y += row_h + self._vsp
                row_h = 0
            if not test_only:
                it.setGeometry(QRect(x, y, w, h))
            x += w + self._hsp
            row_h = max(row_h, h)
        return y + row_h + m.bottom() - rect.y()


def flow_row(parent=None, spacing=10, margin=0) -> FlowLayout:
    return FlowLayout(parent, margin=margin, hspacing=spacing, vspacing=spacing)


def wrap_label(text: str, prop: str | None = None, wrap_at: int = 26) -> QLabel:
    """长文本标签：允许换行，绝不把窗口最小宽度顶大（自适应的关键）。"""
    lab = QLabel(text)
    if prop:
        lab.setProperty(prop, "1")
    lab.setWordWrap(True)
    lab.setMinimumWidth(0)
    lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return lab


# 单位字号：比它所修饰的数字小两级（hero 34→17，num 20→13），颜色统一 #8a8a94
_UNIT_PX = {"hero": 17, "big": 17, "num": 13, "big2": 13, "kpi": 13, "mid": 12}


def unit_label(unit: str, num_prop: str = "num") -> QLabel:
    """独立单位标签：比相邻数字小两级、灰色，用于「数字+单位」并排布局。"""
    lab = QLabel(unit)
    lab.setStyleSheet(f"font-size:{_UNIT_PX.get(num_prop, 12)}px;color:#8a8a94;")
    lab.setMinimumWidth(0)
    return lab


def stat(value, unit="", sub="", prop="num", color=None) -> QLabel:
    upx = _UNIT_PX.get(prop, 12)
    txt = f"{value}" + (f" <span style='font-size:{upx}px;color:#8a8a94'>{unit}</span>" if unit else "")
    if sub:
        txt += f"<br><span style='font-size:11px;color:#6f6f7a;font-weight:400'>{sub}</span>"
    lab = QLabel(txt)
    lab.setTextFormat(Qt.RichText)
    lab.setProperty(prop, "1")
    if color:
        lab.setStyleSheet(f"color:{color};")
    lab.setMinimumWidth(0)
    return lab


class WrapGrid(QWidget):
    """等宽自动换行网格：KPI 这种"必须铺满整行"的地方用。
    FlowLayout 只按 sizeHint 给宽，右边会留一段空白；这里按宽度算列数，列宽等分拉伸。"""

    def __init__(self, min_w: int = 190, spacing: int = 12, parent=None):
        super().__init__(parent)
        self.min_w, self.spacing = min_w, spacing
        self.g = QGridLayout(self)
        self.g.setContentsMargins(0, 0, 0, 0)
        self.g.setHorizontalSpacing(spacing)
        self.g.setVerticalSpacing(spacing)
        self.items: list[QWidget] = []
        self._cols = -1

    def add(self, w: QWidget):
        self.items.append(w)
        self._cols = -1
        self._relayout(self.width())

    def clear(self):
        for w in self.items:
            w.setParent(None)
            w.deleteLater()
        self.items = []
        self._cols = -1

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._relayout(self.width())

    def minimumSizeHint(self):
        """宽度下限只按一块算：QGridLayout 的最小宽 = 当前列数 × 单块最小宽，
        六块排一行时会把整个窗口的最小宽顶到 861px，窗口就再也缩不动了。
        换行由 resizeEvent→_relayout 负责，所以宽度可以一路缩到一块。"""
        if not self.items:
            return QSize(0, 0)
        return QSize(self.min_w, super().minimumSizeHint().height())

    def _relayout(self, width):
        n = len(self.items)
        if not n:
            return
        cols = max(1, min(n, int(width // (self.min_w + self.spacing)) or 1))
        if cols == self._cols:
            return
        for i, w in enumerate(self.items):
            self.g.addWidget(w, i // cols, i % cols)
        for c in range(12):
            self.g.setColumnStretch(c, 1 if c < cols else 0)
        self._cols = cols


# 详情弹窗挪到 detail.py（文件太长不好读）；这里保留名字，老代码照旧可用
from .detail import DetailDialog  # noqa: E402,F401


# ---------------------------------------------------------------- 全站共用件
class BentoHost(QWidget):
    """只干一件事：宽度变化时广播，让页面重排列。总览页和关于页共用一套自适应规则。"""
    width_changed = Signal(int)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.width_changed.emit(self.width())


def bento_layout(grid, cards, width: int, card_min: int = 288) -> int:
    """Bento 贪心放置：3/2/1 列自适应，span 可裁剪，行内不留空洞。

    cards = [{"widget": QWidget, "span": int}]。返回本次列数（调用方拿去做缓存，避免重复排布）。
    """
    n = len(cards)
    if not n:
        return 0
    cols = 3 if width >= card_min * 3 + 60 else (2 if width >= card_min * 2 + 30 else 1)
    slots, row, col = [], 0, 0
    for i, cd in enumerate(cards):
        if col >= cols:
            row, col = row + 1, 0
        rem = cols - col
        span = min(cd.get("span", 1), rem)
        if i == n - 1 and col + span < cols:      # 末行补满，不留空洞
            span = rem
        slots.append((row, col, span))
        col += span
    for cd, (r, c, sp) in zip(cards, slots):
        grid.addWidget(cd["widget"], r, c, 1, sp)
    for cx in range(12):
        grid.setColumnStretch(cx, 1 if cx < cols else 0)
        grid.setColumnMinimumWidth(cx, 0)
    for ry in range(row + 2):
        grid.setRowStretch(ry, 1 if ry == row + 1 else 0)   # 末行吞掉多余高度
    return cols


def page_head(title: str, buttons=()):
    """统一页头：标题 + 弹性状态位 + 右侧按钮。返回 (frame, hbox, status_label)。

    五个页面都用它，标题字号/间距/状态位位置就不会各写一套。
    """
    frame = QFrame()
    h = QHBoxLayout(frame)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    t = QLabel(title)
    t.setProperty("mid", "1")
    h.addWidget(t)
    status = wrap_label("", "faint")
    h.addWidget(status, 1)
    for b in buttons:
        h.addWidget(b)
    return frame, h, status


def link_label(text: str, url: str = "", tip: str = "") -> QLabel:
    """文字链：有 url 就是可点（系统浏览器打开），没有就显示成待填的样子。"""
    if url:
        lab = QLabel(f'<a href="{url}" style="color:#6aa4ff;text-decoration:none;">{text}</a>')
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(True)
        lab.setCursor(Qt.PointingHandCursor)
    else:
        lab = QLabel(f"{text}（未配置）")
        lab.setProperty("faint", "1")
    if tip:
        lab.setToolTip(tip)
    lab.setMinimumWidth(0)
    lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return lab


def kv_rows(v: QVBoxLayout, pairs, key_w: int = 118):
    """卡片内的「标签 · 值」行：标签定宽灰色，值可换行铺满（详情弹窗同一套口径）。"""
    for k, val in pairs:
        row = QHBoxLayout()
        row.setSpacing(10)
        kl = QLabel(str(k))
        kl.setProperty("faint", "1")
        kl.setFixedWidth(key_w)
        vl = wrap_label("" if val in (None, "") else str(val))
        row.addWidget(kl)
        row.addWidget(vl, 1)
        v.addLayout(row)
