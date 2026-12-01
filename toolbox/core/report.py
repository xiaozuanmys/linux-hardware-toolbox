"""报告导出：一页 HTML（一页一图一句话风格）+ JSON。纯标准库。"""
from __future__ import annotations

import csv
import datetime
import html as H
import json

CSS = """
body{font-family:system-ui,'Microsoft YaHei',sans-serif;background:#111418;color:#e6e6e6;margin:24px;max-width:1000px}
h1{font-size:20px}h2{font-size:15px;color:#7ab8ff;margin:22px 0 6px}
.card{background:#1b2026;border:1px solid #2c333b;border-radius:8px;padding:12px 16px;margin:8px 0}
table{border-collapse:collapse;width:100%;font-size:13px}
td,th{padding:4px 10px;border-bottom:1px solid #2c333b;text-align:left}
th{color:#9aa7b4;font-weight:500}
.kv td:first-child{color:#9aa7b4;width:180px}
.ok{color:#5ddc78}.warn{color:#ffb86b}.bad{color:#ff6b6b}
.small{color:#9aa7b4;font-size:12px}
svg{display:block;margin-top:6px}
"""

PALETTE = ["#7ab8ff", "#5ddc78", "#ffb86b", "#ff6b9d", "#b48cff", "#4fd6be", "#ffd75d"]


def svg_chart(title: str, series: dict[str, list[tuple[float, float]]], unit: str, w=920, h=170) -> str:
    pts_all = [p for s in series.values() for p in s]
    if not pts_all:
        return ""
    xs = [p[0] for p in pts_all]
    ys = [p[1] for p in pts_all]
    x0, x1 = min(xs), max(max(xs), min(xs) + 1)
    y0, y1 = min(ys), max(ys)
    if y1 - y0 < 1e-6:
        y1 = y0 + 1
    pad = (y1 - y0) * 0.08
    y0 -= pad
    y1 += pad

    def sx(x):
        return 46 + (x - x0) / (x1 - x0) * (w - 60)

    def sy(y):
        return h - 22 - (y - y0) / (y1 - y0) * (h - 40)

    out = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">']
    out.append(f'<text x="6" y="14" fill="#9aa7b4" font-size="12">{H.escape(title)}（{unit}）</text>')
    for gy in (y0, (y0 + y1) / 2, y1):
        out.append(f'<line x1="46" y1="{sy(gy):.1f}" x2="{w-14}" y2="{sy(gy):.1f}" stroke="#2c333b"/>')
        out.append(f'<text x="6" y="{sy(gy)+4:.1f}" fill="#6b7684" font-size="10">{gy:.0f}</text>')
    for i, (name, pts) in enumerate(series.items()):
        color = PALETTE[i % len(PALETTE)]
        d = "M" + " L".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in pts)
        out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"/>')
        lx = 54 + i * 150
        out.append(f'<text x="{lx}" y="{h-6}" fill="{color}" font-size="11">{H.escape(name)[:24]}</text>')
    out.append(f'<text x="{w-60}" y="{h-6}" fill="#6b7684" font-size="10">{x1:.0f}s</text></svg>')
    return "".join(out)


def load_csv_series(path: str) -> dict[str, list[tuple[float, float]]]:
    series: dict[str, list[tuple[float, float]]] = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                t = float(row.get("t") or 0)
            except ValueError:
                continue
            for k, v in row.items():
                if k == "t" or v in (None, ""):
                    continue
                try:
                    series.setdefault(k, []).append((t, float(v)))
                except ValueError:
                    pass
    return series


def html_report(rep: dict, bench_results: list[dict] | None = None,
                burn_csv: str | None = None) -> str:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    p = [f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>"]
    cpu = rep.get("cpu", {})
    p.append(f"<h1>Linux 工具箱 · 硬件报告</h1><div class='small'>{H.escape(str(cpu.get('model','')))} ｜ 生成于 {now}</div>")

    p.append("<h2>CPU</h2><div class='card'><table class='kv'>")
    for k, v in [("型号", cpu.get("model")), ("物理核/线程", f"{(cpu.get('sockets') or 1)*(cpu.get('cores_per_socket') or 0)} C / {cpu.get('cpus')} T"),
                 ("频率范围", f"{cpu.get('min_mhz','?')} – {cpu.get('max_mhz','?')} MHz"),
                 ("当前均频", f"{cpu.get('cur_freq_avg_mhz','-')} MHz"), ("指令集", cpu.get("flags_wanted")), ("L3", cpu.get("cache_l3"))]:
        p.append(f"<tr><td>{k}</td><td>{H.escape(str(v))}</td></tr>")
    p.append("</table></div>")

    mem = rep.get("memory", {})
    p.append(f"<h2>内存</h2><div class='card'><div>{mem.get('total_gb')} GB 总 / 可用 {mem.get('avail_gb')} GB / Swap {mem.get('swap_gb')} GB</div><table>"
             "<tr><th>容量</th><th>类型</th><th>频率</th><th>厂商</th><th>颗粒号</th></tr>")
    for s in mem.get("sticks", []):
        p.append(f"<tr><td>{s.get('size')}</td><td>{s.get('type')}</td><td>{s.get('cfg_speed') or s.get('speed')}</td>"
                 f"<td>{s.get('vendor')}</td><td>{s.get('pn')}</td></tr>")
    p.append("</table></div>")

    p.append("<h2>GPU</h2><table><tr><th>卡</th><th>PCI ID</th><th>显存</th><th>PCIe</th><th>edge</th><th>junction</th><th>显存温度</th></tr>")
    for g in rep.get("gpus", []):
        link = f"{g.get('linkspeed','?')} x{g.get('linkw','?')}"
        deg = " <span class='bad'>⚠ 掉到 x1</span>" if g.get("degraded_x1") else ""
        p.append(f"<tr><td>{g['card']}</td><td>{g.get('PCI_ID')}</td><td>{g.get('vram_gb')} GB</td>"
                 f"<td>{H.escape(link)}{deg}</td><td>{g.get('edge_c')}</td><td>{g.get('junction_c')}</td><td>{g.get('mem_c')}</td></tr>")
    p.append("</table>")

    p.append("<h2>磁盘</h2><table><tr><th>设备</th><th>型号</th><th>容量</th><th>接口</th><th>健康</th><th>温度</th><th>寿命已用%</th><th>通电h</th></tr>")
    for d in rep.get("disks", []):
        cls = "ok" if d.get("healthy") == "PASSED" else ("bad" if d.get("healthy") == "FAILED" else "warn")
        p.append(f"<tr><td>{d.get('NAME')}</td><td>{H.escape(str(d.get('MODEL')))}</td><td>{d.get('SIZE')}</td>"
                 f"<td>{d.get('TRAN')}</td><td class='{cls}'>{d.get('healthy','需root/未装smartctl')}</td>"
                 f"<td>{d.get('temp_c','-')}</td><td>{d.get('life_used','-')}</td><td>{d.get('hours','-')}</td></tr>")
    p.append("</table>")

    if rep.get("pci_key_links"):
        p.append("<h2>关键 PCIe 链路</h2><table><tr><th>插槽</th><th>设备</th><th>当前</th><th>上限</th><th>驱动</th></tr>")
        for l in rep["pci_key_links"]:
            deg = l["cur_width"] < l["max_width"] or l["cur_speed"] < l["max_speed"]
            cls = "warn" if deg else ""
            p.append(f"<tr><td>{l['slot']}</td><td>{H.escape(l['desc'])}</td>"
                     f"<td class='{cls}'>{l['cur_speed']} GT/s x{l['cur_width']}</td>"
                     f"<td>{l['max_speed']} GT/s x{l['max_width']}</td><td>{l['driver']}</td></tr>")
        p.append("</table>")

    if bench_results:
        p.append("<h2>跑分</h2><table><tr><th>项目</th><th>成绩</th><th>单位</th><th>用时</th></tr>")
        for r in bench_results:
            h = r.get("headline") or {}
            p.append(f"<tr><td>{H.escape(r.get('cn', r.get('profile','')))}</td>"
                     f"<td class='ok'>{h.get('value','-') if h else ('<span class=bad>'+H.escape(str((r.get('metrics') or {}).get('error','失败')))+"</span>")}</td>"
                     f"<td>{h.get('unit','') if h else ''}</td><td>{r.get('seconds','-')} s</td></tr>")
        p.append("</table>")

    if burn_csv:
        series = load_csv_series(burn_csv)
        groups = [
            ("温度", "℃", lambda k: k.startswith("temp_")),
            ("功耗", "W", lambda k: k.startswith(("watt_", "rapl_"))),
            ("GPU 占用", "%", lambda k: k.endswith("_busy") or k == "cpu_pct"),
            ("磁盘吞吐", "MB/s", lambda k: k.endswith("_rw_mb_s")),
        ]
        p.append("<h2>烤机曲线</h2>")
        for title, unit, sel in groups:
            sub = {k.replace("temp_", "").replace("watt_", "").replace("rapl_", ""): v
                   for k, v in series.items() if sel(k)}
            if sub:
                p.append('<div class="card">' + svg_chart(title, sub, unit) + "</div>")

    p.append("</body></html>")
    return "".join(p)


def export(rep: dict, out_html: str | None = None, out_json: str | None = None,
           bench_results=None, burn_csv=None):
    if out_json:
        open(out_json, "w", encoding="utf-8").write(json.dumps(rep, ensure_ascii=False, indent=2))
    if out_html:
        open(out_html, "w", encoding="utf-8").write(html_report(rep, bench_results, burn_csv))
