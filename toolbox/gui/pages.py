"""四个页面：硬件总览（自适应 bento，点卡片看详情）/ 烤机（勾选项 + 过热保护）/ 跑分 / 工具探测。

自适应怎么做的（钻 11-28 指出"左边空一块 + 整体自适应都有问题"）：
  · 根因是左侧栏容器被 QHBoxLayout 撑宽（内容却固定 200px）→ app.py 里侧栏限宽 + 内容栏给 stretch；
  · 总览用 BentoHost 广播宽度 → 贪心放置：3/2/1 列自适应，卡片 span 可裁剪，行内不留空洞；
  · 烤机的 KPI、勾选组、传感器仪表用 FlowLayout（宽度不够自动换行），不再固定宽度硬顶；
  · 长文本一律 wrap_label（QSizePolicy.Ignored），不会再把窗口最小宽度撑到放不下。
"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QProgressDialog, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..core import bench as B
from ..core import hwinfo, parsers as P, thermal, toolcheck
from ..core.monitor import Sampler, SyntheticSampler
from ..core.report import export as export_report
from .draw import ACCENT, BAD, OK, WARN, AreaChart, GlowBar, HiCard, temp_color
from .widgets import (BentoHost, DetailDialog, Worker, WrapGrid, bento_layout, cat_row, chip,
                    flow_row, page_head, stat, unit_label, wrap_label)

CPU_C, MEM_C, GPU_C, DISK_C = "#4c8dff", "#a78bfa", "#2ee6a8", "#ffc247"
TONES = {"ok": "ok", "bad": "bad", "dim": "dim", "unknown": "faint", "full": "ok"}


# 探头 key → 人话。内核 hwmon 只给 temp1/edge/composite 这种原始名，
# 不标注就没人知道是哪颗芯片的哪个点（钻 11-28 要求："标注什么数据是什么数据的"）。
SENSOR_CN = {
    "edge": "GPU 核心边缘温度", "edge_temp": "GPU 核心边缘温度",
    "junction": "GPU 结温（最热热点）", "junction_temp": "GPU 结温（最热热点）",
    "mem": "GPU 显存温度", "hbm": "GPU 显存温度", "memory": "GPU 显存温度",
    "sodimm": "内存条温度", "dimms": "内存条温度",
    "composite": "NVMe 复合温度", "temperature": "NVMe 复合温度",
    "nvme": "NVMe 控制温度",
    "package id 0": "CPU 封装温度", "package": "CPU 封装温度", "tctl": "CPU 温度控制点",
    "aux": "辅助探头", "hotspot": "热点温度", "acp": "SoC 温度",
}


def sensor_desc(key: str, labels: dict) -> tuple:
    """temp_amdgpu.hwmon3.junction → (显卡 · GPU 结温, hwmon3/junction, 说明)"""
    labels = labels or {}
    label = labels.get(key) or ""
    if key.startswith("card"):
        card = key.split("_", 1)[0]
        return f"{card} 核心利用率", f"{card}.busy", "该卡 GPU 核心忙碌度（amdgpu busy_percent / nvidia-smi util）"
    if key.startswith("disk_"):
        dev = key[5:]
        return f"磁盘吞吐 {dev}", f"disk.{dev}", "该块盘的读写合计吞吐（/proc/diskstats 两次采样差值）"
    if key.startswith("watt_") or key.startswith("power_"):
        body = key.split("_", 1)[1]
        low = body.lower()
        if "rapl" in low:
            what, tip = "CPU 封装功耗", "RAPL 功率计读数（CPU+核显封装，主板 BIOS 标定，非墙插功率）"
        elif "amdgpu" in low or "nvidia" in low or "gpu" in low:
            what, tip = "GPU 封装功率", "显卡自身功率计（hwmon power_average / nvidia-smi）"
        elif "pkg" in low or "package" in low:
            what, tip = "CPU 封装功耗", "CPU 封装功率（RAPL/PSYS 类探头）"
        else:
            what, tip = "整板/其他功率", "主板或外设功率探头（hwmon power_input）"
        return what, body.replace(".", "/"), tip
    if key.startswith("fan_"):
        body = key.split("_", 1)[1]
        return "风扇转速", body.replace(".", "/"), "PWM 风扇实际转速（hwmon fan_input）"
    if key.startswith("temp_"):
        kind = thermal.CLASS_CN.get(thermal.temp_class(key), "探头")
        body = key[5:]
        parts = body.split(".")
        probe = parts[-1] if len(parts) > 1 else parts[0]
        path = "/".join(parts[1:]) if len(parts) > 1 else parts[0]
        what = SENSOR_CN.get(label.lower()) or SENSOR_CN.get(probe.lower())
        if not what:
            what = f"{kind} {label or probe}".strip()
        tip = (f"内核 hwmon 探头原始名：{path}\n"
               f"驱动给的标签：{label or '无'}\n归属类别：{kind}")
        return what, path, tip
    return key, key, ""


def short_key(k: str) -> str:
    """temp_amdgpu.hwmon3.temp2 → AMDGPU·temp2；watt_rapl0_package-0 → RAPL0·package-0。"""
    body = k.split("_", 1)[1] if "_" in k else k
    parts = body.split(".")
    return f"{parts[0][:6].upper()}·{parts[-1]}" if len(parts) >= 2 else body


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def fmt_temp(v):
    return "-" if v in (None, "") else f"{_f(v):.0f}℃"


def restyle(w):
    w.style().unpolish(w)
    w.style().polish(w)


# ================================================================ 总览
class OverviewPage(QWidget):
    CARD_MIN = 288          # 单卡最小宽度，决定 3/2/1 列的切换点

    def __init__(self, src):
        super().__init__()
        self.src = src
        self.rep = None
        self._cards = []
        self._cols = -1
        self._worker = None
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 10)
        v.setSpacing(12)

        head = QFrame()
        hv = QHBoxLayout(head)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.setSpacing(8)
        t = QLabel("硬件总览")
        t.setProperty("mid", "1")
        hv.addWidget(t)
        self.chips = flow_row(spacing=6)
        hv.addLayout(self.chips, 1)
        self.stamp = wrap_label("采集中…", "micro")   # 采集时间 = L6 微注
        hv.addWidget(self.stamp, 1)
        for text, slot, primary in (("刷新", self.refresh, False),
                                    ("导出 HTML", lambda: self._export("html"), True),
                                    ("导出 JSON", lambda: self._export("json"), False)):
            b = QPushButton(text)
            if primary:
                b.setProperty("primary", "1")
            b.clicked.connect(slot)
            hv.addWidget(b)
        self.head = head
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

        self.snapshot_tip = wrap_label("离线快照模式：数据取自快照目录，非实时采样数据。", "faint")
        self.snapshot_tip.setVisible(False)
        v.addWidget(self.snapshot_tip)
        self.refresh()

    # ---------------- 数据 ----------------
    def refresh(self):
        if self._worker and self._worker.isRunning():
            return
        self._worker = Worker(hwinfo.full_report, self.src)
        self._worker.done.connect(self._fill)
        self._worker.error.connect(lambda e: self.stamp.setText(f"采集失败 {e}"))
        self._worker.start()

    def _new_card(self, color: str, cat: str, kind: str, ident: str = "", span: int = 1):
        card = HiCard(color)
        card.body.addLayout(cat_row(color, cat))
        card.set_clickable(f"{kind}:{ident}")
        card.clicked.connect(self._open_detail)
        card.setMinimumWidth(0)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._cards.append({"card": card, "span": span})
        return card

    def _fill(self, rep: dict):     # noqa: C901 —— 卡片组装，平铺直叙更好读
        self.rep = rep
        for cd in self._cards:
            self.grid.removeWidget(cd["card"])
            cd["card"].setParent(None)
            cd["card"].deleteLater()
        self._cards = []
        c, m = rep.get("cpu", {}), rep.get("memory", {})
        gpus, disks, links = rep.get("gpus", []), rep.get("disks", []), rep.get("pci_key_links", [])
        s = rep.get("system", {})

        while self.chips.count():
            it = self.chips.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        gpu_txt = gpus[0]["name"] if gpus else "未检测到显卡"
        if len(gpus) > 1:
            gpu_txt += f" ×{len(gpus)}"
        for lab in (chip(f"{c.get('physical_cores', 0)}C/{c.get('cpus', 0)}T"),
                    chip(m.get("total_h") or f"{m.get('total_gb')} GB"),
                    chip(gpu_txt)):
            self.chips.addWidget(lab)
        self.stamp.setText("更新于 " + time.strftime("%H:%M:%S") +
                           (f"　快照 {s.get('captured_at', '')[:10]}" if s.get("snapshot") else ""))
        self.snapshot_tip.setVisible(bool(s.get("snapshot")))

        # ---------- CPU ----------
        card = self._new_card(CPU_C, "PROCESSOR · 处理器", "cpu", span=2)
        card.body.addWidget(wrap_label(c.get("model") or "未知 CPU", "mid"))
        card.body.addWidget(stat(f"{c.get('physical_cores', 0)} C / {c.get('cpus', 0)} T",
                                 sub=f"{c.get('sockets')} 路 · 每核 {c.get('threads_per_core', 1)} 线程",
                                 prop="num"))
        freq_row = QHBoxLayout()
        freq_row.setSpacing(16)
        freq_row.addWidget(stat(P.fmt_mhz(c.get("cur_freq_avg_mhz")), unit="MHz",
                                sub="当前平均频率", prop="num"))
        freq_row.addWidget(stat(f"{P.fmt_mhz(c.get('min_mhz'))}–{P.fmt_mhz(c.get('max_mhz'))}",
                                unit="MHz", sub="最低–最高频率", prop="num"))
        freq_row.addStretch()
        card.body.addLayout(freq_row)
        card.body.addWidget(wrap_label(f"调度器 {c.get('gov', '-')}", "faint"))
        card.body.addWidget(wrap_label(f"缓存 {c.get('cache_l3', '-')} ｜ {c.get('flags_wanted', '')}",
                                       "micro"))
        bar = GlowBar(CPU_C, 14)
        bar.set_range(max(_f(c.get("max_mhz")), 1))
        bar.set_value(_f(c.get("cur_freq_avg_mhz")))
        card.body.addWidget(bar)

        # ---------- 内存 ----------
        card = self._new_card(MEM_C, "MEMORY · 内存", "mem")
        card.body.addWidget(stat(m.get("total_h") or f"{m.get('total_gb')} GB", prop="num"))
        sticks = m.get("sticks") or []
        if sticks:
            s0 = sticks[0]
            speed = s0.get("cfg_speed") or s0.get("speed") or ""
            if speed:
                card.body.addWidget(stat(speed, sub="每根配置频率（SPD）", prop="num"))
            spec = " · ".join(x for x in (s0.get("size"), s0.get("type")) if x)
            card.body.addWidget(wrap_label(f"{len(sticks)} 根 {spec}", "faint"))
        else:
            card.body.addWidget(wrap_label("未读取到内存 SPD 信息，需以 root 运行 dmidecode。", "faint"))
        mb = GlowBar(MEM_C, 14)
        mb.set_value(_f(m.get("used_pct")))
        card.body.addWidget(mb)
        card.body.addWidget(wrap_label(f"已用 {m.get('used_gb')} GB（{m.get('used_pct')}%）｜ "
                                      f"可用 {m.get('avail_gb')} GB ｜ Swap {m.get('swap_total_gb')} GB",
                                      "faint"))

        # ---------- 显卡 ----------
        for g in gpus:
            card = self._new_card(GPU_C, f"GRAPHICS · {g.get('card')}", "gpu", g.get("card", ""))
            card.body.addWidget(wrap_label(g.get("name") or g.get("card"), "mid"))
            srow = QHBoxLayout()
            srow.setSpacing(16)
            busy = g.get("busy")
            srow.addWidget(stat(f"{g.get('vram_gb', 0)} GB", unit="显存",
                                sub=f"已用 {g.get('vram_used_gb', '-')} GB", prop="num"))
            srow.addWidget(stat("-" if busy in (None, "") else f"{busy}", unit="%",
                                sub="核心利用率", prop="num"))
            srow.addStretch()
            card.body.addLayout(srow)
            vb = GlowBar(GPU_C, 14)
            vb.set_value(_f(g.get("vram_pct")))
            card.body.addWidget(vb)
            card.body.addWidget(wrap_label(" ｜ ".join(x for x in (
                f"核心 {fmt_temp(g.get('edge_c'))}",
                f"结温 {fmt_temp(g.get('junction_c'))}" if g.get("junction_c") is not None else "",
                f"显存 {fmt_temp(g.get('mem_c'))}" if g.get("mem_c") is not None else "",
                f"{g.get('power_w'):.0f}W" if g.get("power_w") else "") if x), "dim"))
            tone = g.get("link_status_tone") or "dim"
            link_lab = wrap_label(
                f"链路 {g.get('link_cur_text')} / 上限 {g.get('link_max_text')} · {g.get('link_status_text')}"
                + ("　⚠ 宽度降级，需检查插槽接触" if tone == "bad" else ""),
                "bad" if tone == "bad" else ("dim" if tone == "dim" else "ok"))
            if tone == "bad":
                link_lab.setStyleSheet("font-size:17px; font-weight:650;")   # 异常行升到 L3
            card.body.addWidget(link_lab)

        # ---------- 存储 ----------
        for i, d in enumerate(disks[:2]):
            card = self._new_card(DISK_C, f"STORAGE · {d.get('NAME') if len(disks) > 1 else '存储'}",
                                  "disk", d.get("NAME", ""), span=2 if len(disks) == 1 else 1)
            card.body.addWidget(stat(d.get("SIZE") or "-", sub=d.get("TRAN", ""), prop="num"))
            card.body.addWidget(wrap_label(d.get("MODEL", "未知型号"), "dim"))
            card.body.addWidget(wrap_label(d.get("PATH") or d.get("NAME") or "", "micro"))
            healthy = d.get("healthy")
            if healthy:
                extra = " ｜ ".join(x for x in (
                    f"寿命已用 {d.get('life_used')}%" if d.get("life_used") not in (None, "") else "",
                    fmt_temp(d.get("temp_c")) if d.get("temp_c") else "",
                    f"通电 {d.get('hours')}h" if d.get("hours") else "") if x)
                card.body.addWidget(wrap_label(f"SMART {healthy}" + (f" ｜ {extra}" if extra else ""),
                                              "ok" if healthy == "PASSED" else "bad"))
            elif d.get("smart_missing"):
                card.body.addWidget(wrap_label("未读取到 SMART 信息，需以 root 运行 smartctl / nvme smart-log。",
                                               "faint"))
            kind = "HDD 机械硬盘" if d.get("rotational") else "SSD 固态硬盘"
            card.body.addWidget(wrap_label(" ｜ ".join(x for x in (
                kind,
                {"nvme": "NVMe", "sata": "SATA", "sas": "SAS"}.get(
                    (d.get("TRAN") or "").lower(), (d.get("TRAN") or "").upper()),
                f"调度器 {d['scheduler']}" if d.get("scheduler") else "",
                f"序列号 {d['SERIAL']}" if d.get("SERIAL") else "") if x), "dim"))
            parts = (d.get("partitions") or [])[:6]
            if parts:
                pl = QGridLayout()
                pl.setHorizontalSpacing(12)
                pl.setVerticalSpacing(2)
                for j, head in enumerate(("分区", "容量", "挂载点")):
                    hb = QLabel(head)
                    hb.setProperty("micro", "1")
                    pl.addWidget(hb, 0, j)
                for r, p in enumerate(parts, start=1):
                    for j, val in enumerate((p.get("NAME") or "-", p.get("SIZE") or "-",
                                             p.get("MOUNTPOINT") or "未挂载")):
                        pb = QLabel(val)
                        pb.setProperty("micro", "1")
                        pl.addWidget(pb, r, j)
                pl.setColumnStretch(2, 1)
                card.body.addLayout(pl)

        # ---------- PCIe ----------
        card = self._new_card(GPU_C, "PCIE · 关键链路", "pci", span=2)
        if links:
            gl = QGridLayout()
            gl.setHorizontalSpacing(8)
            gl.setVerticalSpacing(4)
            for r, l in enumerate(links):
                tone = l.get("status_tone")
                col = "#ff7a6b" if tone == "bad" else ("#9a9aa3" if tone == "dim" else "#2ee6a8")
                nm = wrap_label(l["name"], "dim")
                nm.setToolTip(f"{l.get('class_name') or l['kind']} ｜ {l['slot']} ｜ "
                              f"{l.get('driver') or '无驱动'}\n{l.get('desc', '')}\n{l.get('status_hint', '')}")
                cur = QLabel(l["cur_text"])
                cur.setProperty("num", "1")      # PCIe 速率×宽度 = L2 次级数值
                cur.setStyleSheet(f"color:{col};")
                mx = QLabel(f"/ {l['max_text']}")
                mx.setProperty("micro", "1")
                st = QLabel(l["status_text"])
                st.setStyleSheet(f"color:{col};")
                gl.addWidget(nm, r, 0)
                gl.addWidget(cur, r, 1)
                gl.addWidget(mx, r, 2)
                gl.addWidget(st, r, 3, Qt.AlignRight)
            gl.setColumnStretch(0, 1)
            card.body.addLayout(gl)
            bad = [l for l in links if l.get("status_tone") == "bad"]
            sum_lab = wrap_label(
                f"⚠ {len(bad)} 条链路宽度降级：建议依次检查插槽接触、金手指清洁与 BIOS 链路设置" if bad else
                "协商速率低于上限通常为空闲省电降频，属正常现象；仅「宽度降级」需要处理", "bad" if bad else "faint")
            if bad:
                sum_lab.setStyleSheet("font-size:17px; font-weight:650;")    # 异常行升到 L3
            card.body.addWidget(sum_lab)
        else:
            card.body.addWidget(wrap_label("未读取到 PCIe 链路信息（sysfs 权限不足或快照缺少该段）", "faint"))

        # ---------- 系统 ----------
        card = self._new_card("#9a9aa3", "SYSTEM · 系统", "system")
        card.body.addWidget(wrap_label(s.get("distro") or "Linux", "mid"))
        card.body.addWidget(wrap_label(f"内核 {s.get('kernel', '-')}", "micro"))
        card.body.addWidget(wrap_label(f"运行 {s.get('uptime', '-')} ｜ 负载 {s.get('load1', '-')}", "dim"))
        card.body.addWidget(wrap_label(s.get("display") or "", "micro"))

        self._cols = -1
        self._relayout(self.host.width() or self.width())

    # ---------------- 自适应排布 ----------------
    def _relayout(self, width: int):
        """排布规则抽到 widgets.bento_layout，和关于页共用一套。"""
        if not self._cards:
            return
        cards = [{"widget": cd["card"], "span": cd["span"]} for cd in self._cards]
        cols = bento_layout(self.grid, cards, width, self.CARD_MIN)
        if cols:
            self._cols = cols

    # ---------------- 详情 ----------------
    def _open_detail(self, key: str):
        if not self.rep:
            return
        kind, _, ident = key.partition(":")
        busy = QProgressDialog(f"正在读取{kind}详情…", "", 0, 0, self)
        busy.setWindowModality(Qt.WindowModal)
        busy.setCancelButton(None)
        busy.show()
        QApplication.processEvents()
        try:
            data = hwinfo.detail(kind, ident, src=self.src, rep=self.rep)
        except Exception as e:  # noqa: BLE001
            busy.close()
            QMessageBox.warning(self, "详情", f"读取失败：{type(e).__name__}: {e}")
            return
        busy.close()
        DetailDialog(data, self).exec()

    def _export(self, kind: str):
        if not self.rep:
            return
        try:
            if kind == "html":
                path, _ = QFileDialog.getSaveFileName(self, "导出 HTML 报告", "toolbox-report.html",
                                                      "HTML (*.html)")
                if path:
                    self.stamp.setText("HTML 报告已保存：" + str(export_report(self.rep, out_html=path)))
            else:
                path, _ = QFileDialog.getSaveFileName(self, "导出 JSON", "toolbox-report.json",
                                                      "JSON (*.json)")
                if path:
                    self.stamp.setText("JSON 报告已保存：" + str(export_report(self.rep, out_json=path)))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", str(e))


# ================================================================ 烤机
GUARD_LIMIT_C = 92.0  # 过热保护固定阈值（钻 2026-12-01 拍板：去掉可调旋钮）

class BurnPage(QWidget):
    SERIES = [("CPU 占用 %", "#4c8dff"), ("最热温度 ℃", "#ff7a6b"),
              ("GPU 最高占用 %", "#2ee6a8"), ("盘 IO MB/s", "#ffc247"),
              ("可用内存 GB", "#a78bfa")]
    ITEMS = ("cpu", "fpu", "mem", "disk")
    ITEM_CN = {"cpu": "CPU 全核", "fpu": "FPU 极限", "mem": "内存", "disk": "磁盘"}

    def __init__(self, src, synthetic: bool = False):
        super().__init__()
        self.src = src
        self.synthetic = synthetic
        self.session = None
        self.sampler = SyntheticSampler() if synthetic else Sampler()
        self._meters, self._mid_mode = {}, ""
        self._gpu_worker = None
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 12)
        v.setSpacing(12)

        # ---------------- 控制面板 ----------------
        panel = HiCard("#ff7a6b")
        row = flow_row(spacing=10)
        panel.body.addLayout(row)
        row.addWidget(self._lbl("时长", "dim"))
        self.dur = QSpinBox()
        self.dur.setRange(30, 8 * 3600)
        self.dur.setValue(600)
        self.dur.setSingleStep(60)
        self.dur.setSuffix(" s")
        self.dur.valueChanged.connect(self._preview)
        row.addWidget(self.dur)
        row.addWidget(self._lbl("负载项", "faint"))
        self.item_boxes = {}
        for key in self.ITEMS:
            cb = QCheckBox(self.ITEM_CN[key])
            cb.setToolTip(B.BURN_ITEMS[key]["cn"])
            cb.setChecked(key == "cpu")
            cb.toggled.connect(self._preview)
            self.item_boxes[key] = cb
            row.addWidget(cb)
        row.addWidget(self._sep())
        row.addWidget(self._lbl("显卡（可多选）", "faint"))
        self.gpu_flow = row            # 勾选框直接进这条流式行，宽度够就并排
        self.gpu_boxes = []
        self.gpu_state = wrap_label("正在探测显卡…", "faint")
        row.addWidget(self.gpu_state)
        row.addWidget(self._sep())
        row.addWidget(self._lbl("🛡 过热保护", "faint"))
        self.guard_chk = QCheckBox("已开启")
        self.guard_chk.setChecked(True)
        self.guard_chk.toggled.connect(self._guard_ui)
        row.addWidget(self.guard_chk)
        self.btn = QPushButton("▶ 开始烤机")
        self.btn.setProperty("primary", "1")
        self.btn.clicked.connect(self._toggle)
        row.addWidget(self.btn)
        self.btn_csv = QPushButton("保存曲线 CSV")
        self.btn_csv.clicked.connect(self._csv)
        self.btn_csv.setEnabled(False)
        row.addWidget(self.btn_csv)

        self.preview = wrap_label("", "dim")
        panel.body.addWidget(self.preview)
        self.blocked = wrap_label("", "bad")
        panel.body.addWidget(self.blocked)
        self.guard_status = wrap_label("", "faint")
        panel.body.addWidget(self.guard_status)
        v.addWidget(panel)

        # ---------------- KPI ----------------
        # 一级指标（CPU 占用 / 最高温度 / GPU 占用 / 运行状态）用 L1 hero；
        # 可用内存、总功耗按规范降到 L2。同屏 L1 共 4 个。
        self.kpi_flow = WrapGrid(min_w=158, spacing=10)
        v.addWidget(self.kpi_flow)
        self.kpis = {}
        for key, name, unit, color in (("cpu_pct", "CPU 占用", "%", ACCENT),
                                       ("__temp", "最高温度", "℃", BAD),
                                       ("__gpu", "GPU 最高占用", "%", OK),
                                       ("state", "运行状态", "", QColor("#8a8a94")),
                                       ("free_gb", "可用内存", "GB", QColor(MEM_C)),
                                       ("__watt", "总功耗", "W", WARN)):
            hero = key in ("cpu_pct", "__temp", "__gpu", "state")
            tile = QFrame()
            tile.setObjectName("kpiTile")
            tile.setMinimumHeight(72 if hero else 50)
            tile.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            tv = QVBoxLayout(tile)
            tv.setContentsMargins(12, 7, 12, 7)
            tv.setSpacing(0)
            nl = QLabel(name)
            nl.setProperty("faint", "1")
            tv.addWidget(nl)
            hv2 = QHBoxLayout()
            hv2.setSpacing(5)
            lab = QLabel("已停止" if key == "state" else "—")
            lab.setProperty("hero" if hero else "num", "1")
            lab.setStyleSheet(f"color:{color.name()};")
            hv2.addWidget(lab)
            if unit:
                hv2.addWidget(unit_label(unit, "hero" if hero else "num"), 0, Qt.AlignBottom)
            hv2.addStretch()
            tv.addLayout(hv2)
            if key == "state":
                # 过热保护阈值与余量是烤机时最需要盯的安全数据，挂在运行状态瓷贴下沿
                self.state_sub = QLabel("")
                self.state_sub.setProperty("micro", "1")
                tv.addWidget(self.state_sub)
            self.kpi_flow.add(tile)
            self.kpis[key] = (tile, lab)

        # ---------------- 仪表 + 曲线 ----------------
        self.mid_host = BentoHost()
        self.mid = QGridLayout(self.mid_host)
        self.mid.setContentsMargins(0, 0, 0, 0)
        self.mid.setHorizontalSpacing(12)
        self.mid.setVerticalSpacing(12)
        meters = HiCard(MEM_C)
        meters.body.addLayout(cat_row(MEM_C, "全传感器 · 实时"))
        legend = wrap_label("温度 ℃ ｜ 功率 W ｜ 风扇 rpm ｜ 利用率 %。"
                            "第一行为探头含义，第二行为内核 hwmon 原始探头名，悬停显示数据来源。", "faint")
        meters.body.addWidget(legend)
        self.meter_scroll = QScrollArea()
        self.meter_scroll.setWidgetResizable(True)
        self.meter_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.meter_scroll.setMinimumHeight(116)
        mh = QWidget()
        self.meter_flow = flow_row(mh, spacing=12)
        self.meter_scroll.setWidget(mh)
        meters.body.addWidget(self.meter_scroll)
        chart_card = HiCard(BAD)
        chart_card.body.addLayout(cat_row(BAD, "实时曲线 · 最长 5 分钟"))
        self.chart = AreaChart()
        self.chart.setMinimumHeight(116)
        chart_card.body.addWidget(self.chart)
        self.meters_card, self.chart_card = meters, chart_card
        self.mid.addWidget(meters, 0, 0)
        self.mid.addWidget(chart_card, 0, 1)
        v.addWidget(self.mid_host, 1)
        self.mid_host.width_changed.connect(self._mid_relayout)

        self.timer = QTimer()
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self._guard_obj = thermal.ThermalGuard(True, GUARD_LIMIT_C, 3.0, None)
        self.sampler.start()
        self._backend, self._backend_note = B.pick_gpu_backend(src)
        self._guard_ui()
        self._preview()
        self.reload_gpus()

    def reload_gpus(self):
        if self._gpu_worker and self._gpu_worker.isRunning():
            return
        self._gpu_worker = Worker(hwinfo.collect_gpus, self.src)
        self._gpu_worker.done.connect(self._gpus_ready)
        self._gpu_worker.start()

    # ---- 小构件 ----
    @staticmethod
    def _lbl(text, prop):
        lab = QLabel(text)
        lab.setProperty(prop, "1")
        return lab

    @staticmethod
    def _sep():
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet("color:#2a2a30;")
        return line

    # ---- 显卡勾选 ----
    def _gpus_ready(self, gpus):
        for b in self.gpu_boxes:      # 只清自己加进去的勾选框
            b["box"].setParent(None)
            b["box"].deleteLater()
        self.gpu_boxes = []
        for i, g in enumerate(gpus):
            cb = QCheckBox(f"{g['card']} {g['name']}")
            # 缺负载器也要能勾：勾选是用户的意图，跑不了由预览/开始时的红字说清楚缺什么
            cb.setToolTip(f"{g['name']}｜" + (self._backend["select"] if self._backend else
                                              (self._backend_note or "暂无可用负载器")))
            cb.toggled.connect(self._preview)
            self.gpu_flow.addWidget(cb)
            self.gpu_boxes.append({"box": cb, "card": g["card"], "index": i, "name": g["name"]})
        if not gpus:
            self.gpu_state.setText("未检测到显卡")
            self.gpu_state.setProperty("faint", "1")
        elif self._backend:
            self.gpu_state.setText(f"负载器 {self._backend['cn']}｜{self._backend['select']}")
            self.gpu_state.setProperty("dim", "1")
        else:
            self.gpu_state.setText("GPU 负载器缺失：勾选显卡后，预览区会给出安装命令。"
                                   "（" + (self._backend_note or "gpu-burn / glmark2") + "）")
            self.gpu_state.setProperty("bad", "1")
        restyle(self.gpu_state)
        self._preview()

    def _sel_items(self):
        items = [k for k, cb in self.item_boxes.items() if cb.isChecked()]
        if self._sel_gpus() and "gpu" not in items:
            items.append("gpu")
        return items

    def _sel_gpus(self):
        return [{"card": b["card"], "index": b["index"], "name": b["name"]}
                for b in self.gpu_boxes if b["box"].isChecked()]

    def _preview(self):
        items, gpus = self._sel_items(), self._sel_gpus()
        if not items and not gpus:
            self.preview.setText("勾选至少一个负载项或一张显卡")
            self.blocked.setText("")
            return
        plan = B.burn_plan(items, gpus=gpus, seconds=self.dur.value(), workdir=".", src=self.src)
        self.preview.setText(("可运行负载：" if plan["cmds"] else "无可用负载：") +
                             (" ＋ ".join(c["label"] for c in plan["cmds"]) or
                              "（无可用负载项）"))
        self.blocked.setText("；".join(plan["blocked"]))

    # ---- 过热保护 ----
    def _guard(self):
        g = self._guard_obj
        g.enabled = self.guard_chk.isChecked()
        g.user_limit = GUARD_LIMIT_C  # 12-01 拍板：阈值固定不可调（传感器 crit-2 仍取更严者）
        if not g.crit:
            g.set_crit_map(self.sampler.crit_map())
        return g

    def _guard_ui(self, *_):
        g = self._guard()
        if g.enabled:
            self.guard_status.setProperty("ok", "1")
            self.guard_status.setText("🛡 " + g.describe())
        else:
            self.guard_status.setProperty("bad", "1")
            self.guard_status.setText("⚠ 过热保护已关闭：长时间满载存在降频与硬件损坏风险，需全程人工监视温度")
        lim = getattr(g, "user_limit", None)
        self._set_state_sub(f"保护阈值 {lim:.0f}℃" if (g.enabled and lim) else "过热保护已关闭")
        restyle(self.guard_status)

    def _set_state_sub(self, text: str):
        """运行状态瓷贴下沿的安全数据；瓷贴尚未创建时静默跳过（配置面板先于 KPI 构建）。"""
        lab = getattr(self, "state_sub", None)
        if lab is not None:
            lab.setText(text)

    def _set_state(self, word: str, color: str):
        """更新运行状态瓷贴（一级数据：运行中/已停止/过热已保护）。"""
        lab = self.kpis["state"][1]
        lab.setText(word)
        lab.setStyleSheet(f"color:{QColor(color).name()};")
        if word not in ("运行中",):
            self._set_state_sub("")

    # ---- 开始 / 停止 ----
    def _toggle(self):
        if self.timer.isActive():
            self._stop("手动停止")
        else:
            self._start()

    def _start(self):
        g = self._guard()
        g.reset()
        self.sampler.rows.clear()
        self._meters.clear()
        if self.synthetic:
            self.btn.setText("■ 停止（合成数据）")
            self._set_inputs(False)
            self._set_state("运行中", OK)
            self.timer.start()
            return
        plan = B.burn_plan(self._sel_items(), gpus=self._sel_gpus(), seconds=self.dur.value(),
                           workdir=".", src=self.src)
        if not plan["cmds"]:
            QMessageBox.information(self, "无可用负载项",
                                    "；".join(plan["blocked"]) or "勾选至少一个负载项")
            return
        if not g.enabled:
            if QMessageBox.warning(self, "过热保护已关闭",
                                   "过热保护当前处于关闭状态，满载运行可能触发降频或硬件损坏。\n是否继续启动烤机？",
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        if plan["blocked"]:
            if QMessageBox.warning(self, "部分负载不可执行",
                                   "\n".join(plan["blocked"]) + "\n\n是否仅执行其余可用负载？",
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
                return
        self.session = B.BurnSession(plan, workdir=".")
        self.session.start()
        self.btn.setText("■ 停止")
        self.btn.setProperty("danger", "1")
        restyle(self.btn)
        self._set_inputs(False)
        self._set_state("运行中", OK)
        self.timer.start()

    def _stop(self, reason=""):
        self.timer.stop()
        if self.session:
            self.session.stop(reason)
            self.session.cleanup()
            self.session = None
        self.btn.setText("▶ 开始烤机")
        self.btn.setProperty("danger", "0")
        restyle(self.btn)
        self._set_inputs(True)
        self.btn_csv.setEnabled(len(self.sampler.rows) > 1)
        if reason:
            self.guard_status.setProperty("dim" if reason == "手动停止" else "bad", "1")
            self.guard_status.setText(("■ 已停止" if reason == "手动停止" else "■ " + reason))
            restyle(self.guard_status)
        if reason.startswith("过热保护"):
            self._set_state("过热已保护", BAD)
        else:
            self._set_state("已停止", "#8a8a94")

    def _set_inputs(self, on):
        self.dur.setEnabled(on)
        for cb in self.item_boxes.values():
            cb.setEnabled(on)
        for b in self.gpu_boxes:
            b["box"].setEnabled(on)

    # ---- 1Hz ----
    def _tick(self):
        rows = self.sampler.window(300)
        if not rows:
            return
        last = rows[-1]
        g = self._guard()
        trig = g.feed(last)
        if trig:      # 先停负载，再弹窗
            self._stop(f"过热保护触发：{trig['name']} {trig['value']}℃ ≥ 阈值 {trig['limit']}℃"
                       f"（持续 {trig['held_s']:.0f}s）。已终止全部负载，待温度回落后再重新启动。")
            QMessageBox.critical(self, "过热保护已触发",
                                 f"{trig['name']} 达到 {trig['value']}℃（阈值 {trig['limit']}℃）。\n"
                                 "所有烤机负载已强制停止。")
            return
        self.kpis["cpu_pct"][1].setText(f"{_f(last.get('cpu_pct')):.0f}")
        temps = [_f(v) for k, v in last.items() if k.startswith("temp_")]
        tmax = max(temps) if temps else 0.0
        lab = self.kpis["__temp"][1]
        lab.setText(f"{tmax:.0f}" if temps else "—")
        lab.setStyleSheet(f"color:{temp_color(tmax).name()};")
        busys = [_f(v) for k, v in last.items() if k.endswith("_busy")]
        self.kpis["__gpu"][1].setText(f"{max(busys):.0f}" if busys else "—")
        self.kpis["free_gb"][1].setText(f"{_f(last.get('free_gb')):.1f}")
        watt = sum(_f(v) for k, v in last.items() if k.startswith("watt_"))
        self.kpis["__watt"][1].setText(f"{watt:.0f}" if watt else "—")

        keys = sorted([k for k in last if k.startswith(("temp_", "watt_", "fan_"))] +
                      [k for k in last if k.startswith("card") and k.endswith("_busy")])
        keys = [k for k in keys if _f(last.get(k)) > 0 or k in self._meters]
        for k in keys:
            if k not in self._meters:
                self._meters[k] = self._mk_meter(k)
                self.meter_flow.addWidget(self._meters[k][0])
        for k, (w, bar, vlab) in self._meters.items():
            val = _f(last.get(k))
            if k.startswith("temp_"):
                bar.set_range(max(110.0, val * 1.05))
                bar.set_value(val, temp_color(val))
                vlab.setText(f"{val:.0f} <span style='font-size:13px;color:#8a8a94'>℃</span>")
                vlab.setStyleSheet(f"color:{temp_color(val).name()};")
            elif k.startswith("watt_"):
                bar.set_range(max(60.0, val * 1.2))
                bar.set_value(val)
                vlab.setText(f"{val:.1f} <span style='font-size:13px;color:#8a8a94'>W</span>")
            elif k.startswith("fan_"):
                bar.set_range(max(1500.0, val * 1.2))
                bar.set_value(val)
                vlab.setText(f"{val:.0f} <span style='font-size:13px;color:#8a8a94'>rpm</span>")
            else:
                bar.set_range(100.0)
                bar.set_value(val)
                vlab.setText(f"{val:.0f} <span style='font-size:13px;color:#8a8a94'>%</span>")
        self._update_series(rows)

        if self.session and not self.session.running:
            gone = "、".join(x for x in self.session.exited_labels() if x)
            self.guard_status.setText("⚠ 负载进程已退出" + (f"（{gone}）" if gone else "")
                                      + "。可能原因：工具运行报错，或已达 --timeout 时限")
            self._set_state("已停止", "#8a8a94")
        elif self.session or self.synthetic:
            warn = g.warnings(last)
            worst = g.worst(last)
            if warn:
                self.guard_status.setText("🛡 接近阈值：" +
                                          "；".join(f"{n} {v:.0f}℃(阈 {l:.0f}℃)" for n, v, l in warn[:3]))
            elif worst and g.enabled:
                self.guard_status.setText(
                    f"🛡 监视中：最高温 {worst[0]} {worst[1]:.0f}℃，保护阈值 {worst[2]:.0f}℃，"
                    f"余量 {worst[3]:.0f}℃")
                self._set_state_sub(f"阈值 {worst[2]:.0f}℃ ｜ 余量 {worst[3]:.0f}℃")
            elif not g.enabled:
                self.guard_status.setText("⚠ 过热保护已关闭")
                self._set_state_sub("过热保护已关闭")

    def _mk_meter(self, key):
        """一行一个探头：中文名（这是什么数据）+ 探头原始名 + 数值，悬停看完整来源。"""
        what, raw, tip = sensor_desc(key, self.sampler.temp_labels())
        w = QFrame()
        w.setFixedWidth(236)
        hl = QVBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(2)
        name = QLabel(what[:30])                 # 含义行 = L4 正文，比原始探头名亮一档
        sub = QLabel(raw[:34])
        sub.setProperty("micro", "1")
        sub.setStyleSheet("color:#5c5c66;")
        bar = GlowBar(ACCENT, 14)
        vlab = QLabel("—")
        vlab.setProperty("num", "1")     # 传感器读数 = L2；单位比数字小两级在 setText 内给
        hl.addWidget(name)
        hl.addWidget(sub)
        hl.addWidget(bar)
        hl.addWidget(vlab)
        if tip:
            w.setToolTip(tip.replace("\n", "<br>"))
            name.setToolTip(tip.replace("\n", "<br>"))
        return w, bar, vlab

    def _series_val(self, name, row):
        if name == "最热温度 ℃":
            vals = [_f(v) for k, v in row.items() if k.startswith("temp_")]
            return max(vals) if vals else None
        if name == "GPU 最高占用 %":
            vals = [_f(v) for k, v in row.items() if k.endswith("_busy")]
            return max(vals) if vals else None
        if name == "盘 IO MB/s":
            tot = sum(_f(v) for k, v in row.items() if k.startswith("disk_"))
            return tot or None
        if name == "CPU 占用 %":
            return _f(row.get("cpu_pct"))
        if name == "可用内存 GB":
            return _f(row.get("free_gb"))
        return None

    def _update_series(self, rows):
        data = {}
        for name, color in self.SERIES:
            pts, y0 = [], rows[0]["t"]
            for r in rows:
                v = self._series_val(name, r)
                if v is not None:
                    pts.append((r["t"] - y0, v))
            if pts:
                data[name] = (pts, QColor(color))
        self.chart.set_data(data)

    # ---- 中栏自适应 ----
    def _mid_relayout(self, width):
        mode = "side" if width >= 1000 else "stack"
        if mode == self._mid_mode:
            return
        if mode == "side":
            self.mid.addWidget(self.meters_card, 0, 0, 1, 2)
            self.mid.addWidget(self.chart_card, 0, 2, 1, 3)
            for cx, sp in ((0, 2), (1, 0), (2, 3), (3, 0), (4, 0)):
                self.mid.setColumnStretch(cx, sp)
            self.meter_scroll.setMinimumHeight(140)
            self.mid.setRowStretch(0, 1)
            self.mid.setRowStretch(1, 0)
        else:
            self.mid.addWidget(self.chart_card, 0, 0)
            self.mid.addWidget(self.meters_card, 1, 0)
            self.mid.setColumnStretch(0, 1)
            self.meter_scroll.setMinimumHeight(140)
            self.mid.setRowStretch(0, 3)
            self.mid.setRowStretch(1, 2)
        self._mid_mode = mode

    def _csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存曲线", "burn.csv", "CSV (*.csv)")
        if path:
            self.sampler.save_csv(path)
            self.guard_status.setText(f"曲线已保存：{path}")

    def closeEvent(self, ev):
        if self.timer.isActive():
            self._stop("退出页面")
        self.sampler.stop()
        super().closeEvent(ev)


# ================================================================ 基准测试
# 每一项写清"用什么工具、什么参数、量的是什么"，不写"看看单核快不快"这种话
BENCH_METHOD = {
    "cpu-1thread": "sysbench cpu 素数分解，单线程；反映单核性能与睿频上限",
    "cpu-all": "sysbench cpu 素数分解，线程数=逻辑核心数；反映多核吞吐与散热余量",
    "mem-bandwidth": "sysbench memory，1 MiB 块顺序写入 8 GiB；内存写带宽",
    "mem-stream": "STREAM Triad（gcc -O3 -march=native 现场编译）；内存带宽通用口径，可作横向参考",
    "disk-seq-read-1M": "fio 顺序读，块 1 MiB，iodepth=8，numjobs=1，direct I/O",
    "disk-seq-write-1M": "fio 顺序写，块 1 MiB，iodepth=8，numjobs=1，direct I/O",
    "disk-rand-read-4K": "fio 4 KiB 随机读，iodepth=32，numjobs=1，direct I/O；用于评估随机读 IOPS",
    "disk-rand-write-4K": "fio 4 KiB 随机写，iodepth=32，numjobs=1，direct I/O；用于评估随机写 IOPS",
}
BENCH_NEED = {"cpu-1thread": "sysbench", "cpu-all": "sysbench", "mem-bandwidth": "sysbench",
              "mem-stream": "gcc", "disk-seq-read-1M": "fio", "disk-seq-write-1M": "fio",
              "disk-rand-read-4K": "fio", "disk-rand-write-4K": "fio"}


class BenchPage(QWidget):
    """基准测试：按项目运行 bench.PROFILES，结果回填表格，日志区留失败原因。"""

    COLS = ("测试项目", "测试方法", "依赖", "结果", "选择")

    def __init__(self, src=None):
        super().__init__()
        self.src = src
        self._worker = None
        self._prog = None
        self._boxes = []
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 12)
        v.setSpacing(12)
        head, _hv, self.stamp = page_head("基准测试")
        self.stamp.setText("未运行")
        v.addWidget(head)

        cfg = HiCard(ACCENT)
        cfg.body.addLayout(cat_row(ACCENT, "CONFIG · 运行参数"))
        ctrl = flow_row(spacing=8)
        lab = QLabel("磁盘测试目录")
        lab.setProperty("dim", "1")
        ctrl.addWidget(lab)
        self.b_dir = QLineEdit(".")
        self.b_dir.setPlaceholderText("fio 测试文件写入路径")
        self.b_dir.setMinimumWidth(150)
        ctrl.addWidget(self.b_dir)
        lab2 = QLabel("单项时长")
        lab2.setProperty("dim", "1")
        ctrl.addWidget(lab2)
        self.b_dur = QSpinBox()
        self.b_dur.setRange(5, 600)
        self.b_dur.setValue(15)
        self.b_dur.setSuffix(" s")
        ctrl.addWidget(self.b_dur)
        self.b_sel = QPushButton("运行已选项目")
        self.b_sel.clicked.connect(lambda: self._run(False))
        self.b_all = QPushButton("运行全部项目")
        self.b_all.setProperty("primary", "1")
        self.b_all.clicked.connect(lambda: self._run(True))
        ctrl.addWidget(self.b_sel)
        ctrl.addWidget(self.b_all)
        cfg.body.addLayout(ctrl)
        cfg.body.addWidget(wrap_label("磁盘项目会在上述目录创建 1 GiB 临时测试文件，运行结束后自动删除；"
                                      "全部项目约需 1–2 分钟。direct I/O 绕过页缓存，结果更接近实际磁盘性能。",
                                      "faint"))
        v.addWidget(cfg)

        list_card = HiCard(OK)
        list_card.body.addLayout(cat_row(OK, "PROFILES · 测试项目"))
        self.table = QTableWidget(len(B.PROFILES), len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 56)
        for i, key in enumerate(B.PROFILES):
            need = BENCH_NEED.get(key, "-")
            ok = B.tool_present(need, src)
            cells = (B.PROFILES[key]["cn"], BENCH_METHOD.get(key, ""),
                     f"{need} {'已安装' if ok else '缺失'}", "—")
            for j, val in enumerate(cells):
                it = QTableWidgetItem(val)
                it.setToolTip(val)
                if j == 2:
                    it.setForeground(QColor(OK if ok else BAD))
                if j == 3:
                    f = QFont()
                    f.setPixelSize(20)     # 实测结果 = L2 次级数值
                    f.setBold(True)
                    it.setFont(f)
                self.table.setItem(i, j, it)
            cb = QCheckBox()
            cb.setChecked(key in ("cpu-1thread", "cpu-all", "mem-bandwidth", "disk-rand-write-4K"))
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setAlignment(Qt.AlignCenter)
            hl.addWidget(cb)
            self.table.setCellWidget(i, 4, holder)
            self._boxes.append(cb)
        list_card.body.addWidget(self.table, 1)
        v.addWidget(list_card, 1)

        out_card = HiCard("#9a9aa3")
        out_card.body.addLayout(cat_row("#9a9aa3", "OUTPUT · 运行日志"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(160)
        self.log.setPlaceholderText("运行日志与失败原因…")
        out_card.body.addWidget(self.log)
        v.addWidget(out_card)

    # ---------------- 运行 ----------------
    def _run(self, all_items):
        if self._worker and self._worker.isRunning():
            return
        keys = [k for i, k in enumerate(B.PROFILES) if all_items or self._boxes[i].isChecked()]
        if not keys:
            self.stamp.setText("未选择项目")
            return
        wd = self.b_dir.text() or "."
        dur = self.b_dur.value()
        nproc = os.cpu_count() or 4
        self.b_sel.setEnabled(False)
        self.b_all.setEnabled(False)
        self.stamp.setText(f"运行中 0/{len(keys)}…")
        self._prog = QProgressDialog("基准测试进行中…", None, 0, len(keys), self)
        self._prog.setWindowModality(Qt.WindowModal)
        self._prog.setWindowTitle("基准测试")
        self._prog.show()

        def job():
            out = []
            for i, k in enumerate(keys):
                if self._prog:
                    self._prog.setLabelText(f"{B.PROFILES[k]['cn']}（{i + 1}/{len(keys)}）")
                    self._prog.setValue(i)
                need = BENCH_NEED.get(k)
                if need and not B.tool_present(need, self.src):
                    out.append({"profile": k, "cn": B.PROFILES[k]["cn"],
                                "error": f"依赖缺失：{need}"})
                    continue
                params = dict(B.PROFILES[k].get("params") or {})
                params["time"] = dur
                params["dir"] = wd
                if k == "mem-stream":          # 需要先编译，缺 gcc 就跳过并说明
                    binp, err = B.prepare_stream(wd)
                    if not binp:
                        out.append({"profile": k, "cn": B.PROFILES[k]["cn"],
                                    "error": "依赖缺失：编译 STREAM 需要 gcc"
                                             + (f"（{err.strip()[:80]}）" if err else "")})
                        continue
                    params["stream_bin"] = binp
                try:
                    out.append(B.run_profile(k, params, nproc))
                except Exception as e:                              # noqa: BLE001
                    out.append({"profile": k, "cn": B.PROFILES[k]["cn"],
                                "error": f"{type(e).__name__}: {e}"})
            return out

        self._worker = Worker(job)
        self._worker.done.connect(self._done)
        self._worker.error.connect(self._failed)
        self._worker.start()

    def _done(self, results):
        if self._prog:
            self._prog.setValue(self._prog.maximum())
            self._prog.close()
        self.b_sel.setEnabled(True)
        self.b_all.setEnabled(True)
        log, ok_n = [], 0
        for r in results:
            i = list(B.PROFILES).index(r.get("profile", "")) if r.get("profile") in B.PROFILES else None
            name = r.get("cn") or B.PROFILES.get(r.get("profile", ""), {}).get("cn", r.get("profile"))
            if r.get("error"):
                if i is not None:
                    it = QTableWidgetItem("未完成")
                    it.setForeground(QColor(BAD))
                    self.table.setItem(i, 3, it)
                log.append(f"[未完成] {name}：{r['error']}")
                continue
            hl = r.get("headline") or {}
            if hl.get("value") is None:
                log.append(f"[无结果] {name}：exit={r.get('exit')}（输出中未解析到指标）")
                continue
            ok_n += 1
            txt = f"{hl['value']} {hl['unit']}"
            if i is not None:
                it = QTableWidgetItem(txt)
                it.setForeground(QColor(OK))
                f = QFont()
                f.setPixelSize(20)     # 实测结果 = L2 次级数值
                f.setBold(True)
                it.setFont(f)
                it.setToolTip("\n".join(f"{k} = {v}" for k, v in (r.get("metrics") or {}).items()))
                self.table.setItem(i, 3, it)
            log.append(f"[完成] {name}：{txt}（用时 {r.get('seconds')}s）")
        self.log.setPlainText("\n".join(log))
        self.stamp.setText(f"上次运行 {time.strftime('%H:%M:%S')}　完成 {ok_n}/{len(results)}")

    def _failed(self, err):
        if self._prog:
            self._prog.close()
        self.b_sel.setEnabled(True)
        self.b_all.setEnabled(True)
        self.stamp.setText("运行中断")
        self.log.setPlainText("[中断] 执行线程报错：" + err)


# ================================================================ 工具探测
class ToolsPage(QWidget):
    def __init__(self, src):
        super().__init__()
        self.src = src
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 12)
        v.setSpacing(12)
        b = QPushButton("重新探测")
        b.clicked.connect(self.refresh)
        head, hv, _st = page_head("工具探测", (b,))
        lab = QLabel("包管理器")
        lab.setProperty("faint", "1")
        hv.addWidget(lab)
        self.mgr = QLabel("?")
        self.mgr.setProperty("acc", "1")
        hv.addWidget(self.mgr)
        v.addWidget(head)

        card = HiCard(WARN)
        card.body.addLayout(cat_row(WARN, "DEPENDENCIES · 工具清单"))
        hr = QHBoxLayout()
        hr.setSpacing(8)
        self.cmd_edit = QLineEdit()
        self.cmd_edit.setPlaceholderText("缺失工具的安装命令；复制后在终端执行（工具箱不会自动安装软件包）。")
        cp = QPushButton("复制")
        cp.clicked.connect(self._copy)
        hr.addWidget(self.cmd_edit, 1)
        hr.addWidget(cp)
        card.body.addLayout(hr)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["工具", "用途", "分组", "状态"])
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)          # 用途列吃掉剩余宽度，避免截断
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.setWordWrap(True)
        self.table.setAlternatingRowColors(True)
        card.body.addWidget(self.table, 1)
        v.addWidget(card, 1)
        self.refresh()

    def refresh(self):
        d = toolcheck.detect(self.src)
        self.mgr.setText(d.get("pkg_manager", "?"))
        rows = d.get("tools", [])
        self.table.setRowCount(len(rows))
        missing = []
        for i, r in enumerate(rows):
            for j, val in enumerate((r["tool"], r["cn"], r["group"])):
                self.table.setItem(i, j, QTableWidgetItem(val))
            st = QTableWidgetItem("✓ 已安装" if r["present"] else "✗ 缺失")
            st.setForeground(QColor(OK if r["present"] else BAD))
            self.table.setItem(i, 3, st)
            if not r["present"]:
                missing.append(r["tool"])
        mgr = self.mgr.text().replace("-get", "")
        self.cmd_edit.setText(toolcheck.install_cmd(mgr, missing) if missing else "工具齐全，无需安装")

    def _copy(self):
        QApplication.clipboard().setText(self.cmd_edit.text())
