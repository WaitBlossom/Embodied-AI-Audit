#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tape_measure.py —— 第6课实验6-1：站位登记 vs 卷尺抽查，误差分解定位主要误差源。
纪律“先抄后量”：先把屏幕上的估计坐标抄下来，再用卷尺量真值——顺序反了会被估计值锚定。
误差分解公式见 geo.py（与 semantic_mapper.py 共用同一真源）：
  û  = 站位指向真值的单位向量（视线方向）
  e_r = e·û            径向 ← 距离带 r=1.0 m 假设带来，预期 ≈ |d_true − r|
  e_t = |e − e_r·û|    切向 ← 方位角残差带来，预期 ≈ δθ·d_true
归因：A 距离假设（径向为主）｜B 方位残差（切向为主）｜C 定位/标定（两者都大）
输入 tape CSV（列：label,measured_x,measured_y,t_measured），真值坐标由卷尺在 map 系下量出；
map JSON 由 semantic_mapper.py 产出（含 params.fx/cx 与 objects）。
用法：
  python3 tape_measure.py --map semantic_map_v1_组4.json --tape tape.csv \
      --station 1.00 2.00 --r-assumed 1.0 --out error_report.csv
"""

import argparse
import csv
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geo import classify, decompose


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True, help="semantic_map_v1_*.json")
    ap.add_argument("--tape", required=True, help="卷尺真值 CSV")
    ap.add_argument("--station", type=float, nargs=2, required=True, metavar=("X", "Y"),
                    help="登记时机器人站位（map 系，米）")
    ap.add_argument("--r-assumed", type=float, default=1.0, help="登记时假设的距离带（米）")
    ap.add_argument("--out", default="error_report.csv")
    a = ap.parse_args()

    with open(a.map, encoding="utf-8") as f:
        smap = json.load(f)
    est = {o["label"]: o for o in smap["objects"]}
    fx = smap.get("params", {}).get("fx")
    cx = smap.get("params", {}).get("cx")
    map_stamp = smap.get("stamp", 0)

    with open(a.tape, encoding="utf-8") as f:
        tape = [r for r in csv.DictReader(f)]

    station = (a.station[0], a.station[1])
    rows = []
    for r in tape:
        label = r["label"]
        if label not in est:
            print(f"[跳过] map 中无 {label}（可能被判 stale 或未登记）")
            continue
        # “先抄后量”检查：量真值的时间应晚于抄估值（写出地图）的时间
        t_meas = float(r.get("t_measured") or 0)
        if t_meas and map_stamp and t_meas < map_stamp:
            print(f"[警告] {label} 的卷尺时间早于地图写出时间——疑似“先量后抄”，会被锚定")

        mx, my = float(r["measured_x"]), float(r["measured_y"])
        ox, oy = est[label]["x"], est[label]["y"]
        d = decompose((ox, oy), (mx, my), station, a.r_assumed)
        rows.append({
            "label": label, "n_obs": est[label].get("n_obs", ""),
            "est_x": round(ox, 3), "est_y": round(oy, 3),
            "meas_x": round(mx, 3), "meas_y": round(my, 3),
            "err_m": round(d["err"], 3),
            "e_r_m": round(d["e_r"], 3), "e_t_m": round(d["e_t"], 3),
            "d_true_m": round(d["d_true"], 3), "e_r_pred_m": round(d["e_r_pred"], 3),
            "dtheta_deg": round(math.degrees(d["dtheta_rad"]), 2),
            "main_dir": classify(d["err"], d["e_r"], d["e_t"]),
        })

    if not rows:
        raise SystemExit("没有可比对的行——检查 label 拼写与 map/tape 是否同一轮")

    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    mae = sum(r["err_m"] for r in rows) / n
    mae_r = sum(abs(r["e_r_m"]) for r in rows) / n
    mae_t = sum(r["e_t_m"] for r in rows) / n
    print(f"{'label':<12}{'err(m)':>8}{'径向':>8}{'切向':>8}{'真距':>8}{'A预期':>8}  归因")
    for r in rows:
        print(f"{r['label']:<12}{r['err_m']:>8.3f}{r['e_r_m']:>8.3f}{r['e_t_m']:>8.3f}"
              f"{r['d_true_m']:>8.3f}{r['e_r_pred_m']:>8.3f}  {r['main_dir']}")
    print(f"\n平均位置误差 {mae:.3f} m ｜ 平均 |径向| {mae_r:.3f} m ｜ 平均 切向 {mae_t:.3f} m")
    if fx and cx:
        print(f"标定内参 fx={fx} cx={cx}（换相机/动相机后必须重标并重跑本抽查）")
    print("结论写法：主要误差源为 ___；距离带 r=1.0 m 假设贡献 ≈ ___ m；"
          "方位残差 ≈ ___°；若要收敛误差，优先 ___。")
    print(f"已写出 {a.out}")


if __name__ == "__main__":
    main()
