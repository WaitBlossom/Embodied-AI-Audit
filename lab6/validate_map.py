#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_map.py —— 语义地图 JSON 校验：字段齐全、类型正确、取值合理，再打印物品清单。
为什么单独写一个：语义地图是第7课 get_semantic_map 的数据源，格式错了会一路错到指令解析，
所以在导出《场景物品清单》之前先卡一道格式关（和第7课的 schema_check 是同一个思路）。
用法：
  python3 -I validate_map.py semantic_map_v1_组4.json
  python3 -I validate_map.py semantic_map_v1_组4.json --export 场景物品清单.csv
"""

import argparse
import csv
import json
import sys

# 必需字段 → (类型, 取值范围说明)；派生字段写在下面 DERIVED 里
REQUIRED = {
    "label": (str, None),
    "x": ((int, float), None),
    "y": ((int, float), None),
    "conf": ((int, float), "0..1"),
    "last_seen": ((int, float), "epoch 秒"),
    "n_obs": (int, ">=1"),
}
DERIVED = {"age_s", "mobility", "tau_s", "state"}     # 可选，但出现时必须自洽


def check_object(o, i, errs):
    for k, (t, rng) in REQUIRED.items():
        if k not in o:
            errs.append(f"objects[{i}] 缺字段 {k}")
            continue
        if not isinstance(o[k], t) or isinstance(o[k], bool):
            errs.append(f"objects[{i}].{k} 类型应为 {t}，实际 {type(o[k]).__name__}")
    if isinstance(o.get("conf"), (int, float)) and not (0.0 <= o["conf"] <= 1.0):
        errs.append(f"objects[{i}].conf={o['conf']} 超出 0..1")
    if isinstance(o.get("n_obs"), int) and o["n_obs"] < 1:
        errs.append(f"objects[{i}].n_obs={o['n_obs']} 应 ≥1")
    if "state" in o and o["state"] not in ("fresh", "stale"):
        errs.append(f"objects[{i}].state={o['state']!r} 只能是 fresh/stale")
    if "age_s" in o and "tau_s" in o and "state" in o:
        want = "stale" if o["age_s"] > o["tau_s"] else "fresh"
        if o["state"] != want:
            errs.append(f"objects[{i}].state={o['state']} 与 age_s/tau_s 不符（应为 {want}）")
    if isinstance(o.get("label"), str) and not o["label"].strip():
        errs.append(f"objects[{i}].label 为空")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("map", help="semantic_map_v1_*.json")
    ap.add_argument("--export", default="", help="导出《场景物品清单》CSV 的路径")
    a = ap.parse_args()

    with open(a.map, encoding="utf-8") as f:
        d = json.load(f)

    errs = []
    for k in ("frame_id", "stamp", "params", "objects"):
        if k not in d:
            errs.append(f"顶层缺字段 {k}")
    objs = d.get("objects", [])
    if not isinstance(objs, list):
        errs.append("objects 应为列表")
        objs = []
    for i, o in enumerate(objs):
        check_object(o, i, errs)

    params = d.get("params", {})
    for k in ("conf_th", "r_assumed", "merge_radius", "fx", "cx"):
        if k not in params:
            errs.append(f"params 缺字段 {k}（清单作废判定依赖这些参数）")

    print(f"文件: {a.map}")
    print(f"frame_id={d.get('frame_id')}  目标数={len(objs)}  "
          f"conf_th={params.get('conf_th')}  r={params.get('r_assumed')}  "
          f"fx={params.get('fx')} cx={params.get('cx')}")
    print(f"\n{'label':<10}{'x':>8}{'y':>8}{'conf':>7}{'n_obs':>7}{'age_s':>8}{'τ':>7}  state")
    for o in objs:
        print(f"{o.get('label', '?'):<10}{o.get('x', 0):>8.3f}{o.get('y', 0):>8.3f}"
              f"{o.get('conf', 0):>7.2f}{o.get('n_obs', 0):>7}"
              f"{o.get('age_s', 0):>8.1f}{o.get('tau_s', 0):>7.0f}  {o.get('state', '?')}")

    fresh = sum(1 for o in objs if o.get("state") == "fresh")
    print(f"\nfresh {fresh} / stale {len(objs) - fresh}")
    low = [o.get("label") for o in objs if isinstance(o.get("n_obs"), int) and o["n_obs"] <= 1
           and o.get("state") == "stale"]
    if low:
        print(f"提示：{', '.join(low)} 观测次数少且已过期，可考虑从清单中清掉")

    if a.export:
        with open(a.export, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["# 导出参数", f"conf_th={params.get('conf_th')}",
                        f"r_assumed={params.get('r_assumed')}",
                        f"fx={params.get('fx')}", f"cx={params.get('cx')}",
                        f"stamp={d.get('stamp')}"])
            w.writerow(["label", "x", "y", "conf", "n_obs", "age_s", "tau_s", "state"])
            for o in objs:
                w.writerow([o.get("label"), o.get("x"), o.get("y"), o.get("conf"),
                            o.get("n_obs"), o.get("age_s"), o.get("tau_s"), o.get("state")])
        print(f"已导出《场景物品清单》→ {a.export}（第一行记录了参数，换相机/改阈值后即作废）")

    if errs:
        print(f"\n❌ 校验未通过，{len(errs)} 处问题：")
        for e in errs:
            print(f"  · {e}")
        sys.exit(1)
    print("\n✅ 校验通过：字段齐全、类型正确、state 与 age_s/tau_s 自洽。")


if __name__ == "__main__":
    main()
