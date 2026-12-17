#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""demo_offline.py —— 第6课离线演练（不接相机、不接实车）：先证链路自洽，再上实车。
做两件事：
  1) 反推：给定“卷尺量出的真值位置”，反算相机应该看到哪个像素列 u（供孪生侧 det_inject.py 照抄参数）。
  2) 正演：按教学近似 r=1.0 m 走完登记链，写出 semantic_map_v1_演示.json，并顺带写出 tape.csv。
然后即可用 tape_measure.py 分析这份产物，观察误差如何被分解到径向/切向。
⚠ 本脚本产出的是**演示数据（非实测）**，文件名带“演示”二字，不得当作实验实测结果填报。
用法：python3 -I demo_offline.py
"""

import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geo import mobility_of, project, tau_of

CX, FX, W = 320.0, 554.3, 640.0    # 640×480、水平视场约 ±30°
R_ASSUMED = 1.0                    # 距离带（教学近似）
STATION = (1.00, 2.00, 0.0)        # 站位 S07：map 系 (x, y, yaw)
OUT_DIR = os.path.dirname(os.path.abspath(__file__))

# 场景物品清单：卷尺量出的真值（map 系，米）＋累计观测次数
# 全部落在视场内（|方位角| < 30°）且在前方——相机看不到的东西，不该出现在清单里。
OBJECTS = [
    ("cup",       2.30, 2.05, 3),
    ("bottle",    2.10, 2.40, 2),
    ("backpack",  1.95, 1.60, 4),
    ("chair",     2.20, 1.55, 2),
    ("person",    2.60, 2.20, 1),
]


def u_from_bearing(b, cx, fx):
    """反推：方位角 → 像素列（bearing_of 的逆）。u = cx − fx·tan(b)。"""
    return cx - fx * math.tan(b)


def half_fov(cx, fx, width):
    """左右两侧各自的半视场角（rad）。cx 居中时两侧相同，不居中时不对称。"""
    return math.atan(cx / fx), math.atan((width - cx) / fx)


def main():
    x0, y0, yaw = STATION
    print(f"站位 S07 @ ({x0}, {y0}) yaw={math.degrees(yaw):.1f}°  "
          f"内参 fx={FX} cx={CX}  距离带 r={R_ASSUMED} m")
    print("\n== 反推：真值位置 → 相机像素列（孪生侧 det_inject.py 可直接用这个 u） ==")
    print(f"{'label':<10}{'真值(map)':>18}{'真距(m)':>10}{'方位角':>10}{'像素 u':>9}")
    recs = []
    for label, tx, ty, n_obs in OBJECTS:
        dx, dy = tx - x0, ty - y0
        d_true = math.hypot(dx, dy)
        # map → base：反向旋转 yaw
        bx = dx * math.cos(-yaw) - dy * math.sin(-yaw)
        by = dx * math.sin(-yaw) + dy * math.cos(-yaw)
        b = math.atan2(by, bx)
        u = u_from_bearing(b, CX, FX)
        lf, rf = half_fov(CX, FX, W)
        if not (-lf <= b <= rf) or not (0.0 <= u <= W - 1):
            # 相机看不到：画面外或背后。归零半径后仍会“算出”一个坐标，那是纯幻觉。
            print(f"{label:<10}{f'({tx:.2f},{ty:.2f})':>18}{d_true:>10.3f}"
                  f"{math.degrees(b):>9.2f}°{u:>9.1f}   ← 超出视场(±{math.degrees(rf):.1f}°)，"
                  f"相机看不到，已剔除")
            continue
        print(f"{label:<10}{f'({tx:.2f},{ty:.2f})':>18}{d_true:>10.3f}"
              f"{math.degrees(b):>9.2f}°{u:>9.1f}")
        recs.append({"label": label, "u": u, "b": b, "d_true": d_true,
                     "true": (tx, ty), "n_obs": n_obs})

    print("\n== 正演：按 r=1.0 m 走完四跳登记链，估算坐标 ==")
    now = time.time()
    objs = []
    for r_ in recs:
        gx, gy = project(r_["u"], CX, FX, R_ASSUMED, STATION)
        err = math.hypot(gx - r_["true"][0], gy - r_["true"][1])
        print(f"{r_['label']:<10} 估({gx:.3f},{gy:.3f})  真({r_['true'][0]:.2f},{r_['true'][1]:.2f})"
              f"  位置误差 {err:.3f} m（≈|真距−1.0|={abs(r_['d_true'] - R_ASSUMED):.3f}）")
        objs.append({
            "label": r_["label"], "x": round(gx, 3), "y": round(gy, 3),
            "conf": 0.90, "last_seen": round(now, 2), "n_obs": r_["n_obs"],
            "age_s": 0.0, "mobility": mobility_of(r_["label"]),
            "tau_s": tau_of(r_["label"]), "state": "fresh",
        })

    smap = {
        "frame_id": "map", "stamp": round(now, 2),
        "params": {"conf_th": 0.5, "r_assumed": R_ASSUMED, "merge_radius": 1.0,
                   "fx": FX, "cx": CX, "pose_source": "fixed", "note": "演示数据，非实测"},
        "objects": objs,
    }
    map_path = os.path.join(OUT_DIR, "semantic_map_v1_演示.json")
    with open(map_path, "w", encoding="utf-8") as f:
        json.dump(smap, f, ensure_ascii=False, indent=2)

    tape_path = os.path.join(OUT_DIR, "tape_演示.csv")
    with open(tape_path, "w", encoding="utf-8") as f:
        f.write("label,measured_x,measured_y,t_measured\n")
        for r_ in recs:
            f.write(f"{r_['label']},{r_['true'][0]:.3f},{r_['true'][1]:.3f},{now + 1:.2f}\n")

    print(f"\n已写出 {os.path.basename(map_path)} 与 {os.path.basename(tape_path)}（均为演示数据）")
    print("下一步：python3 -I tape_measure.py --map semantic_map_v1_演示.json "
          f"--tape tape_演示.csv --station {x0} {y0} --r-assumed {R_ASSUMED}")


if __name__ == "__main__":
    main()
