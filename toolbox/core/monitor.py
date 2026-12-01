"""1Hz 系统采样器：温度/功耗/占用/IO 一张宽表。

行 dict 的 key 命名规范（GUI 曲线直接按前缀过滤）：
  t              相对秒
  cpu_pct        总 CPU 占用 %
  load1/5/15     平均负载
  temp_<chip>.<label>   ℃      例 temp_amdgpu.hwmon3.temp2 / temp_coretemp.Package id 0
  watt_<chip>.<label>   W      （power*_input；amdgpu 无 power1_input 时自动缺）
  fan_<chip>.<label>    rpm
  gpu<card>_busy %   / gpu<card>_vram_gb
  rapl_pkg_w    W（RAPL 不可读时无此列）
  disk_<dev>_r/w MB/s   net_rx/tx MB/s
  free_gb
live 不可用时（Windows 开发）给 synthetic=True 出平滑假曲线，GUI 全流程可离线开发。
"""
from __future__ import annotations

import csv
import math
import os
import threading
import time
from collections import deque


class Sampler(threading.Thread):
    def __init__(self, period: float = 1.0, synthetic: bool = False):
        super().__init__(daemon=True)
        self.period = period
        self.synthetic = synthetic
        self.rows: deque[dict] = deque(maxlen=3600 * 2)
        self._stop = threading.Event()
        self._prev = {}
        self._t0 = time.time()
        # 探头静态元数据：crit/max 告警点、探头中文名（过热保护与曲线标签用）
        self.crit: dict[str, float] = {}
        self.temp_names: dict[str, str] = {}

    # ---------- 生命周期 ----------
    def run(self):
        self._t0 = time.time()
        self._prime()
        while not self._stop.is_set():
            try:
                row = self._synthetic_row() if self.synthetic else self._live_row()
                if row:
                    self.rows.append(row)
            except Exception:
                pass
            self._stop.wait(self.period)

    def stop(self):
        self._stop.set()

    def window(self, seconds: int = 300) -> list[dict]:
        cut = self.rows[-1]["t"] - seconds if self.rows else 0
        return [r for r in self.rows if r["t"] >= cut]

    def save_csv(self, path: str):
        if not self.rows:
            return
        keys = sorted({k for r in self.rows for k in r})
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(self.rows)

    # ---------- live 采集 ----------
    def _prime(self):
        self._prev = self._counters()

    def _counters(self) -> dict:
        c = {}
        try:
            with open("/proc/stat") as f:
                parts = f.readline().split()[1:8]
                c["cpu_idle"], c["cpu_total"] = int(parts[3]) + int(parts[4]), sum(map(int, parts))
        except Exception:
            pass
        for path, tag in (("/proc/diskstats", "disk"), ("/proc/net/dev", "net")):
            try:
                with open(path) as f:
                    for line in f:
                        t = line.split()
                        if tag == "disk" and len(t) >= 10 and t[2].startswith(("nvme", "sd", "vd")) and not t[2][-1].isdigit():
                            c[f"disk_{t[2]}_s"] = int(t[5]) + int(t[9])  # 扇区读写和
                        if tag == "net" and len(t) >= 10 and t[0].rstrip(":") not in ("lo",):
                            name = t[0].rstrip(":")
                            c[f"net_{name}_r"] = int(t[1])
                            c[f"net_{name}_s"] = int(t[9])
            except Exception:
                pass
        for p in self._rapl_paths():
            try:
                c[f"rapl_{p}"] = int(open(p + "/energy_uj").read())
            except Exception:
                pass
        return c

    @staticmethod
    def _rapl_paths():
        import glob
        return glob.glob("/sys/class/powercap/intel-rapl:*")

    def _live_row(self) -> dict:
        now = time.time()
        row = {"t": round(now - self._t0, 1)}
        cur = self._counters()
        # CPU%
        if "cpu_total" in cur and self._prev.get("cpu_total"):
            dt = cur["cpu_total"] - self._prev["cpu_total"]
            di = cur["cpu_idle"] - self._prev["cpu_idle"]
            if dt > 0:
                row["cpu_pct"] = round(100 * (1 - di / dt), 1)
        # 磁盘/网络速率
        for k, v in cur.items():
            if k.startswith("disk_") and self._prev.get(k) is not None:
                dev = k[5:-2]
                d = (v - self._prev[k]) * 512 / 1e6 / self.period
                row[f"disk_{dev}_rw_mb_s"] = round(d, 1)
            elif k.startswith("net_") and self._prev.get(k) is not None:
                nm = k[4:-2]
                dirn = "tx" if k.endswith("_s") else "rx"
                row[f"net_{nm}_{dirn}_mb_s"] = round((v - self._prev[k]) * 8 / 1e6 / self.period, 2)
        # RAPL W
        for k in list(cur):
            if k.startswith("rapl_") and self._prev.get(k) is not None:
                d = cur[k] - self._prev[k]
                if d >= 0:
                    row["rapl_" + k[5:] + "_w"] = round(d / 1e6 / self.period, 1)
        self._prev = cur
        # 温度/风扇/GPU
        self._scan_hwmon(row)
        self._scan_gpu(row)
        try:
            row["load1"], row["load5"], row["load15"] = (round(x, 2) for x in open("/proc/loadavg").read().split()[:3])
        except Exception:
            pass
        try:
            mt = ma = 0
            for line in open("/proc/meminfo"):
                if line.startswith("MemTotal"):
                    mt = int(line.split()[1])
                elif line.startswith("MemAvailable"):
                    ma = int(line.split()[1])
            row["free_gb"] = round(ma / 1024**2, 1)
        except Exception:
            pass
        return row

    def _scan_hwmon(self, row: dict):
        import glob
        for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            try:
                chip = open(h + "/name").read().strip()
            except Exception:
                continue
            lab = ""
            try:
                lab = open(h + "/label").read().strip()
            except Exception:
                pass
            cid = f"{chip}.{lab or os.path.basename(h)}"
            for p in glob.glob(h + "/temp*_input"):
                v = self._read(p)
                key = f"temp_{cid}.{os.path.basename(p)[:-6]}"
                # 探头标签 + crit/max 告警点（一次性缓存，过热保护按它收紧阈值）
                base = p[:-6]
                lab2 = self._read_text(base + "_label")
                if lab2:
                    self.temp_names[key] = lab2
                for suf in ("_crit", "_max"):
                    c = self._read(base + suf)
                    if c:
                        self.crit.setdefault(key, c / 1000.0)
                        break
                # 过滤悬空探针（nct6779 等主板芯片未接的探头读数无意义）
                if v is not None and 0 < v < 105000:
                    row[key] = round(v / 1000, 1)
            for p in glob.glob(h + "/power*_input"):
                v = self._read(p)
                if v is not None:
                    row[f"watt_{cid}.{os.path.basename(p)[:-6]}"] = round(v / 1e6, 1)
            for p in glob.glob(h + "/fan*_input"):
                v = self._read(p)
                if v is not None:
                    row[f"fan_{cid}.{os.path.basename(p)[:-6]}"] = v

    def _scan_gpu(self, row: dict):
        import glob
        for c in sorted(glob.glob("/sys/class/drm/card[0-9]*")):
            if "-" in os.path.basename(c):
                continue
            busy = self._read(c + "/device/gpu_busy_percent")
            if busy is not None:
                row[f"{os.path.basename(c)}_busy"] = busy
            vu = self._read(c + "/device/mem_info_vram_used")
            if vu is not None:
                row[f"{os.path.basename(c)}_vram_gb"] = round(vu / 1024**3, 1)

    @staticmethod
    def _read(path):
        try:
            return int(open(path).read().strip())
        except Exception:
            return None

    @staticmethod
    def _read_text(path):
        try:
            return open(path).read().strip()
        except Exception:
            return ""

    # ---- 给过热保护/曲线标签用 ----
    def crit_map(self) -> dict:
        return dict(self.crit)

    def temp_labels(self) -> dict:
        return dict(self.temp_names)


class SyntheticSampler(Sampler):
    """Windows 开发用假数据：温度爬升+正弦抖动，键名与 live 完全一致。"""

    def _live_row(self):  # 不会被调用（synthetic=True）
        return {}

    def __init__(self, period=1.0):
        super().__init__(period=period, synthetic=True)
        # 假 crit/标签，让过热保护链路在离线开发时也能跑通（仅合成模式）
        self.crit = {"temp_coretemp.Package id 0.temp1": 100.0,
                     "temp_amdgpu.hwmon3.temp1": 100.0, "temp_amdgpu.hwmon3.temp2": 100.0,
                     "temp_amdgpu.hwmon3.temp3": 98.0}
        self.temp_names = {"temp_coretemp.Package id 0.temp1": "Package id 0",
                           "temp_amdgpu.hwmon3.temp1": "edge", "temp_amdgpu.hwmon3.temp2": "junction",
                           "temp_amdgpu.hwmon3.temp3": "mem"}

    def _synthetic_row(self) -> dict:
        t = time.time() - self._t0
        rise = 1 - math.exp(-t / 30)
        row = {"t": round(t, 1), "cpu_pct": 8 + 85 * rise + 4 * math.sin(t / 3),
               "load1": round(2 + 28 * rise, 2), "load5": round(2 + 26 * rise, 2),
               "load15": round(2 + 24 * rise, 2), "free_gb": 30.9 - 2.5 * rise,
               "temp_coretemp.Package id 0.temp1": 41 + 42 * rise + 2 * math.sin(t / 2),
               "temp_amdgpu.hwmon3.temp1": 34 + 25 * rise + 1.5 * math.sin(t / 4),
               "temp_amdgpu.hwmon3.temp2": 37 + 31 * rise + 1.5 * math.sin(t / 4 + 1),
               "temp_amdgpu.hwmon3.temp3": 40 + 28 * rise,
               "watt_amdgpu.hwmon4.pkg": 60 + 180 * rise + 10 * math.sin(t / 4),
               "card0_busy": round(96 * rise + 3 * math.sin(t)),
               "card0_vram_gb": 31.5,
               "rapl_pkg-0_w": 60 + 170 * rise + 12 * math.sin(t / 5),
               "disk_nvme0n1_rw_mb_s": 120 + 60 * math.sin(t / 6),
               "net_enp5s0_rx_mb_s": 3.2, "net_enp5s0_tx_mb_s": 0.9}
        for k, v in list(row.items()):
            if isinstance(v, float):
                row[k] = round(v, 1)
        return row
