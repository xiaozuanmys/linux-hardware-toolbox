"""自绘组件：发光卡片 HiCard、胶囊横向仪表 GlowBar、面积曲线 AreaChart。
设计语言抄自 柱状图-V620.html：黑底 #000、卡面 #101012 渐变、边框 #2a2a30、
强调蓝 #4c8dff / 绿 #2ee6a8 / 红 #ff7a6b / 金 #ffc247、大数字 tabular、轨道条圆角胶囊。
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QFrame, QSizePolicy, QVBoxLayout, QWidget

BG = QColor("#000000")
SURFACE_TOP = QColor("#16161a")
SURFACE_BOT = QColor("#0b0b0e")
BORDER = QColor("#2a2a30")
ACCENT = QColor("#4c8dff")
OK = QColor("#2ee6a8")
BAD = QColor("#ff7a6b")
WARN = QColor("#ffc247")
TEXT = QColor("#f2f2f5")
TEXT2 = QColor("#9a9aa3")
DIM = QColor("#6f6f7a")


class HiCard(QFrame):
    """Apple/柱状图-V620 式卡片：圆角 22、顶部 inset 高光、右上 radial 辉光。

    set_clickable(key) 后整张卡可点：hover 亮边 + 右上角「详情 ›」，点击发 clicked(key)。
    """

    clicked = Signal(str)

    def __init__(self, glow: QColor | str = ACCENT, parent=None):
        super().__init__(parent)
        self.glow = QColor(glow)
        self.setProperty("hi", "1")
        self.setObjectName("hi")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(6)
        self.body = lay
        self.click_key = ""
        self._clickable = False
        self._hover = False

    def set_glow(self, c: QColor | str):
        self.glow = QColor(c)
        self.update()

    # ---- 可点击 ----
    def set_clickable(self, key: str = ""):
        self._clickable = True
        self.click_key = key
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("点击查看详细信息")

    def enterEvent(self, ev):
        if self._clickable:
            self._hover = True
            self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        if self._hover:
            self._hover = False
            self.update()
        super().leaveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._clickable and self.rect().contains(ev.position().toPoint()):
            self.clicked.emit(self.click_key)
        super().mouseReleaseEvent(ev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        # 卡面渐变
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, SURFACE_TOP)
        g.setColorAt(1, SURFACE_BOT)
        p.setBrush(g)
        p.setPen(QColor("#3a4a6e") if self._hover else QColor(BORDER))
        p.drawRoundedRect(r, 22, 22)
        # 右上辉光（裁剪到卡内）
        path = QPainterPath()
        path.addRoundedRect(r, 22, 22)
        p.setClipPath(path)
        gx, gy = self.width() * 0.86, -self.height() * 0.25
        rad = QRadialGradient(QPointF(gx, gy), self.width() * 0.55)
        glow = QColor(self.glow)
        glow.setAlpha(70 if self._hover else 52)
        rad.setColorAt(0, glow)
        glow0 = QColor(self.glow)
        glow0.setAlpha(0)
        rad.setColorAt(0.72, glow0)
        p.setPen(Qt.NoPen)
        p.setBrush(rad)
        p.fillRect(r, rad)
        p.setClipping(False)
        # 顶部 1px inset 高光
        hl = QColor(255, 255, 255, 16)
        p.setPen(hl)
        p.drawLine(QPointF(24, 1.5), QPointF(self.width() - 24, 1.5))
        # 右上角「详情 ›」
        if self._clickable:
            f = QFont(self.font())
            f.setPointSizeF(max(8.5, f.pointSizeF() * 0.86))
            p.setFont(f)
            col = QColor("#8fb4ff") if self._hover else QColor("#4e4e58")
            p.setPen(col)
            p.drawText(QRectF(self.width() - 74, 10, 60, 18), Qt.AlignRight | Qt.AlignVCenter, "详情 ›")
        p.end()


class AreaChart(QWidget):
    """多序列面积曲线（自绘）。之前用 QtCharts 的 QAreaSeries：lower/upper 所有权被 C++
    接管，Python 端再持有引用会在退出时二次释放直接段错误。自绘没这个坑，主题也好控。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._series: dict[str, tuple[list, QColor]] = {}
        self.setMinimumHeight(116)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, series: dict):
        """series: {名称: ([(x, y), ...], QColor)}"""
        self._series = {k: v for k, v in series.items() if v[0]}
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(40, 26, -12, -20)
        p.setPen(QColor("#6f6f7a"))
        p.setFont(QFont("Segoe UI", 8))
        allpts = [pt for (data, _c) in self._series.values() for pt in data]
        if not allpts or rect.width() < 30 or rect.height() < 30:
            p.drawText(self.rect(), Qt.AlignCenter, "等待数据…")
            return
        xmax = max(pt[0] for pt in allpts) or 1.0
        ymax = max(pt[1] for pt in allpts)
        ymax = max(ymax * 1.15, 10.0)

        def tx(v):
            return rect.left() + rect.width() * (v / xmax)

        def ty(v):
            return rect.bottom() - rect.height() * min(max(v / ymax, 0.0), 1.0)

        p.setPen(QPen(QColor(255, 255, 255, 16), 1))
        for i in range(5):
            y = rect.top() + rect.height() * i / 4
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            p.setPen(QColor("#6f6f7a"))
            p.drawText(QRectF(0, y - 8, 36, 16), Qt.AlignRight | Qt.AlignVCenter, f"{ymax * (1 - i / 4):.0f}")
            p.setPen(QPen(QColor(255, 255, 255, 16), 1))
        p.setPen(QColor("#6f6f7a"))
        p.drawText(QRectF(rect.left(), self.height() - 18, rect.width(), 16), Qt.AlignCenter,
                   f"最近 {xmax:.0f} 秒")
        lx = 46
        for name, (data, color) in self._series.items():
            poly = [(tx(x), ty(y)) for (x, y) in data]
            path = QPainterPath()
            path.moveTo(poly[0][0], rect.bottom())
            for x, y in poly:
                path.lineTo(x, y)
            path.lineTo(poly[-1][0], rect.bottom())
            path.closeSubpath()
            fill = QColor(color)
            fill.setAlpha(56)
            p.fillPath(path, fill)
            line = QPen(color, 1.6)
            line.setJoinStyle(Qt.RoundJoin)
            p.setPen(line)
            p.drawPolyline(QPolygonF([QPointF(x, y) for (x, y) in poly]))
            legend = QColor(color)
            p.setPen(legend)
            p.drawText(QRectF(lx, 4, 150, 16), Qt.AlignLeft | Qt.AlignVCenter, name)
            lx += p.fontMetrics().horizontalAdvance(name) + 22
        p.end()


class GlowBar(QWidget):
    """胶囊轨道 + 渐变填充 + 可选斜纹空槽。"""

    def __init__(self, color: QColor | str = ACCENT, height: int = 22, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.value = 0.0
        self.maximum = 100.0
        self.dashed_empty = False
        self.setFixedHeight(height)
        self.setMinimumWidth(80)

    def set_range(self, maximum: float):
        self.maximum = max(maximum, 1e-6)
        self.update()

    def set_value(self, v: float, color: QColor | str | None = None):
        self.value = v
        if color is not None:
            self.color = QColor(color)
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self.height()
        track = QRectF(0.5, 0.5, self.width() - 1, h - 1)
        rad = h / 2 - 1
        if self.dashed_empty:
            p.setPen(self.dashed_border())
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(track, rad, rad)
            return
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 15))
        p.drawRoundedRect(track, rad, rad)
        frac = max(0.0, min(1.0, self.value / self.maximum))
        if frac > 0.001:
            w = max(h, self.width() * frac)
            g = QLinearGradient(0, 0, self.width(), 0)
            c1 = self.color.darker(165)
            g.setColorAt(0, c1)
            g.setColorAt(1, self.color)
            p.setBrush(g)
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), rad, rad)
        p.end()

    @staticmethod
    def dashed_border():
        from PySide6.QtGui import QPen
        pen = QPen(QColor("#35353d"))
        pen.setStyle(Qt.DashLine)
        return pen


def temp_color(t: float) -> QColor:
    if t >= 88:
        return BAD
    if t >= 70:
        return WARN
    return OK
