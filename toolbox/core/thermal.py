"""烤机过热保护：任一温度探头越线就停止负载。默认开启，用户可关/可下调阈值。

阈值怎么定（三层取最小，越保守越优先）：
  1) 传感器自己的 crit（sysfs temp*_crit / temp*_max，减 2℃ 余量）
  2) 用户在界面上设的全局上限
  3) 按探头类别的默认值：CPU 95 / GPU 92 / 硬盘 70 / 其它 95
连续 hold_s 秒越线才触发（避开瞬时毛刺），回落到阈值-1℃ 以下才解除。
"""
from __future__ import annotations

import time

CLASS_LIMITS = {"cpu": 95.0, "gpu": 92.0, "disk": 70.0, "soc": 90.0,
                "wireless": 85.0, "other": 95.0}
CLASS_CN = {"cpu": "CPU", "gpu": "显卡", "disk": "硬盘", "soc": "SoC",
            "wireless": "无线网卡", "other": "探头"}
PRE_MARGIN = 5.0        # 距阈值 5℃ 以内算预警
CRIT_MARGIN = 2.0       # crit 减 2℃ 作为硬上限

_CHIP_KIND = {"coretemp": "cpu", "k10temp": "cpu", "k8temp": "cpu", "zenpower": "cpu",
              "amdgpu": "gpu", "i915": "gpu", "xe": "gpu", "nvidia": "gpu", "nouveau": "gpu",
              "nvme": "disk", "ahci": "disk", "libsas": "disk",
              "acpitz": "soc", "iwlwifi_1": "wireless", "mt7921_wmac": "wireless",
              "uvcvideo": "other", "nct6779": "other", "nct6779d": "other", "it8772": "other"}


def temp_class(key: str) -> str:
    """temp_<chip>.<实例>.<探头> → 类别。"""
    if not key.startswith("temp_"):
        return "other"
    chip = key[5:].split(".", 1)[0].lower()
    for k, v in _CHIP_KIND.items():
        if chip.startswith(k):
            return v
    return "other"


def pretty_key(key: str) -> str:
    """temp_amdgpu.hwmon3.temp2 → 显卡 hwmon3·temp2；temp_coretemp.package → CPU package。"""
    if not key.startswith("temp_"):
        return key
    parts = key[5:].split(".")
    kind = CLASS_CN.get(temp_class(key), "探头")
    inst = parts[1] if len(parts) > 1 else (parts[0] if parts else "")
    sensor = parts[-1] if len(parts) > 2 else ""
    tail = f"{inst}·{sensor}" if sensor and sensor != inst else inst
    return f"{kind} {tail}".strip()


class ThermalGuard:
    """喂 monitor 的采样行，返回触发信息；不做任何动作，停不停由调用方决定。"""

    def __init__(self, enabled: bool = True, user_limit: float | None = 92.0,
                 hold_s: float = 3.0, crit_map: dict | None = None):
        self.enabled = enabled
        self.user_limit = user_limit
        self.hold_s = hold_s
        self.crit = dict(crit_map or {})
        self._over: dict[str, float] = {}
        self.peaks: dict[str, float] = {}
        self.last_trigger = None

    # ---- 阈值 ----
    def limit_for(self, key: str) -> float:
        lim = CLASS_LIMITS.get(temp_class(key), 95.0)
        if self.user_limit:
            lim = min(lim, float(self.user_limit))
        c = self.crit.get(key)
        if c:
            lim = min(lim, float(c) - CRIT_MARGIN)
        return round(lim, 1)

    def set_crit_map(self, m: dict):
        self.crit = dict(m or {})

    # ---- 判定 ----
    def feed(self, row: dict, now: float | None = None) -> dict | None:
        """返回 None = 正常；dict = 已触发（调用方应立刻停负载）。"""
        if not self.enabled:
            return None
        now = now if now is not None else time.time()
        trig = None
        for k, v in row.items():
            if not k.startswith("temp_"):
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            self.peaks[k] = max(self.peaks.get(k, 0.0), v)
            lim = self.limit_for(k)
            if v >= lim:
                t0 = self._over.setdefault(k, now)
                if now - t0 >= self.hold_s and trig is None:
                    trig = {"key": k, "name": pretty_key(k), "value": round(v, 1),
                            "limit": lim, "held_s": round(now - t0, 1),
                            "class": temp_class(k)}
            elif v < lim - 1.0:
                self._over.pop(k, None)
        if trig:
            self.last_trigger = trig
        return trig

    def warnings(self, row: dict) -> list[tuple]:
        """接近阈值（limit-5℃ 以上）的探头，用于黄色预警显示。"""
        out = []
        if not self.enabled:
            return out
        for k, v in row.items():
            if not k.startswith("temp_"):
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            lim = self.limit_for(k)
            if v >= lim - PRE_MARGIN:
                out.append((pretty_key(k), round(v, 1), lim))
        out.sort(key=lambda x: -(x[1] - x[2]))
        return out

    def worst(self, row: dict):
        """当前最接近阈值的探头 → (名称, 值, 阈值, 余量)。"""
        best = None
        for k, v in row.items():
            if not k.startswith("temp_"):
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            lim = self.limit_for(k)
            margin = lim - v
            if best is None or margin < best[3]:
                best = (pretty_key(k), round(v, 1), lim, round(margin, 1))
        return best

    def reset(self):
        self._over.clear()
        self.peaks.clear()
        self.last_trigger = None

    def describe(self) -> str:
        if not self.enabled:
            return "过热保护已关闭（风险自负）"
        u = f"{self.user_limit:.0f}℃" if self.user_limit else "按类别默认"
        return f"过热保护开：任一探头达阈值（上限 {u}，硬盘更低）持续 {self.hold_s:.0f}s 即停止烤机"
