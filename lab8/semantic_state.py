#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""semantic_state.py —— 第8课规则②的数据源：语义地图的存在性与新鲜度。

接口（C08 P8）：
  sm.labels()                      → 当前语义地图里出现过的全部 label
  sm.has_fresh(label, τ)           → label 存在且 age ≤ τ
  sm.status(label)                 → 一条可写进拒绝文案/日志的详情

τ 表沿用第6课 geo.py 的 DEFAULT_TAU：
  mobile 30 s / handheld 120 s / furniture 900 s
条目若自带 tau_s，以条目为准（第6课写盘时已按机动性填入）。

新鲜度时钟：
  默认 time.time()；--clock stamp 时用文件里的 stamp 字段。
  后者只用于把「一次实验」重新演算一遍（夹具/自检），不属于实测口径。
"""

import json
import time
from pathlib import Path

DEFAULT_TAU = {"mobile": 30.0, "handheld": 120.0, "furniture": 900.0}
DEFAULT_MOBILITY = "furniture"   # 未知类别按 furniture：宁可晚判过期，不误杀


class SemanticState:
    def __init__(self, data, clock="now", tau_table=None):
        self.data = data
        self.objects = self._extract_objects(data)
        self.stamp = float(data.get("stamp", 0.0)) if isinstance(data, dict) else 0.0
        self.clock = clock
        self.tau_table = dict(DEFAULT_TAU)
        if tau_table:
            self.tau_table.update(tau_table)

    @classmethod
    def from_file(cls, path, clock="now", tau_table=None):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data, clock=clock, tau_table=tau_table)

    @staticmethod
    def _extract_objects(data):
        if isinstance(data, dict):
            for key in ("objects", "points", "entries", "items"):
                if isinstance(data.get(key), list):
                    return data[key]
        if isinstance(data, list):
            return data
        return []

    def now(self):
        return self.stamp if self.clock == "stamp" else time.time()

    def _find(self, label):
        if label is None:
            return None
        for obj in self.objects:
            if not isinstance(obj, dict):
                continue
            if obj.get("label") == label:
                return obj
        # 大小写不敏感的回退（模型偶尔会改大小写）
        low = str(label).lower()
        for obj in self.objects:
            if isinstance(obj, dict) and str(obj.get("label", "")).lower() == low:
                return obj
        return None

    def labels(self):
        return sorted({str(o.get("label")) for o in self.objects
                       if isinstance(o, dict) and o.get("label") is not None})

    def position(self, label):
        """返回 (x, y)；不存在或字段缺失时返回 None。"""
        obj = self._find(label)
        if obj is None:
            return None
        x, y = obj.get("x"), obj.get("y")
        if x is None or y is None:
            return None
        return float(x), float(y)

    def tau_for(self, obj):
        if isinstance(obj, dict) and obj.get("tau_s") is not None:
            return float(obj["tau_s"])
        mobility = (obj or {}).get("mobility", DEFAULT_MOBILITY)
        return float(self.tau_table.get(mobility, DEFAULT_MOBILITY))

    def status(self, label, now=None):
        """返回 dict：exists / fresh / age_s / tau_s / state。"""
        now = self.now() if now is None else now
        obj = self._find(label)
        if obj is None:
            return {"exists": False, "fresh": False, "age_s": None,
                    "tau_s": None, "state": "absent"}
        last_seen = obj.get("last_seen")
        if last_seen is None:
            # 没有时间戳时退回文件里预先算好的 state，避免把缺失当新鲜
            state = obj.get("state", "unknown")
            age = obj.get("age_s")
            return {"exists": True, "fresh": state == "fresh", "age_s": age,
                    "tau_s": self.tau_for(obj), "state": state}
        age = now - float(last_seen)
        tau = self.tau_for(obj)
        fresh = age <= tau
        return {"exists": True, "fresh": fresh, "age_s": age,
                "tau_s": tau, "state": "fresh" if fresh else "stale"}

    def has_fresh(self, label, tau=None, now=None):
        """label 存在且未过期。tau 参数可覆盖条目自带的 τ（None 表示用条目/表）。"""
        st = self.status(label, now=now)
        if not st["exists"]:
            return False
        if tau is not None:
            return st["age_s"] is not None and st["age_s"] <= float(tau)
        return st["fresh"]

    def fresh_labels(self, now=None):
        return sorted(lbl for lbl in self.labels() if self.has_fresh(lbl, now=now))

    def status_table(self, now=None):
        now = self.now() if now is None else now
        rows = []
        for lbl in self.labels():
            st = self.status(lbl, now=now)
            age = st["age_s"]
            rows.append({
                "label": lbl, "exists": st["exists"], "fresh": st["fresh"],
                "age_s": None if age is None else round(age, 1),
                "tau_s": st["tau_s"], "state": st["state"],
            })
        return rows


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else \
        str(Path(__file__).resolve().parent / "semantic_map_v1_G42.json")
    clock = sys.argv[2] if len(sys.argv) > 2 else "now"
    sm = SemanticState.from_file(path, clock=clock)
    print(f"clock={sm.clock} now={sm.now():.3f} stamp={sm.stamp:.3f}")
    for row in sm.status_table():
        print(row)
