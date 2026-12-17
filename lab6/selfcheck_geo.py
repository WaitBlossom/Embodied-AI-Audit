#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck_geo.py —— 第6课几何链离线自检（纯 Python，不需要 ROS/相机/实车）。
在接实车之前先证几何链自洽：跑通即说明 bearing 符号、旋转方向、误差分解都符合预期。
用法：python3 -I selfcheck_geo.py
"""

import math
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geo import (bearing_of, robot_to_map, ray_to_robot, project, decompose,
                 classify, mobility_of, tau_of)

FAILS = []


def check(name, cond, detail=""):
    print(f"{'[通过]' if cond else '[失败]'} {name}" + (f"  {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


CX, FX = 320.0, 554.3      # 640×480、约 60° 水平视场
R = 1.0

print("== 1. 方位角符号：画面左 → 正（机器人左手侧） ==")
b_left = bearing_of(220.0, CX, FX)
b_center = bearing_of(320.0, CX, FX)
b_right = bearing_of(420.0, CX, FX)
check("正前 u=cx → bearing=0", abs(b_center) < 1e-12)
check("u<cx → bearing>0", b_left > 0, f"{math.degrees(b_left):+.2f}°")
check("u>cx → bearing<0", b_right < 0, f"{math.degrees(b_right):+.2f}°")
check("左右对称", abs(b_left + b_right) < 1e-9)

print("\n== 2. 位置随朝向旋转：yaw 转 90° 后，正前目标应落到 +y 方向 ==")
gx, gy = project(320.0, CX, FX, R, (0.0, 0.0, 0.0))
check("yaw=0 正前 → (r, 0)", abs(gx - R) < 1e-9 and abs(gy) < 1e-9, f"({gx:.3f},{gy:.3f})")
gx, gy = project(320.0, CX, FX, R, (0.0, 0.0, math.pi / 2))
check("yaw=90° 正前 → (0, r)", abs(gx) < 1e-9 and abs(gy - R) < 1e-9, f"({gx:.3f},{gy:.3f})")

print("\n== 3. 站位平移：机器人站到 (1,2) 后，坐标整体平移 ==")
base = project(320.0, CX, FX, R, (0.0, 0.0, 0.0))
shift = project(320.0, CX, FX, R, (1.0, 2.0, 0.0))
check("平移量与站位一致", abs(shift[0] - base[0] - 1.0) < 1e-9
      and abs(shift[1] - base[1] - 2.0) < 1e-9, f"({shift[0]:.3f},{shift[1]:.3f})")

print("\n== 4. 误差分解：纯径向误差应全部进 e_r，切向为 0 ==")
# 机器人站原点，目标在正前方真距 2.0 m；假设距离 1.0 m → 估计必然落在 1.0 m 处，差 1.0 m（纯径向）
station, meas, est = (0.0, 0.0), (2.0, 0.0), (1.0, 0.0)
d = decompose(est, meas, station, r_assumed=1.0)
check("err = |d_true − r|", abs(d["err"] - 1.0) < 1e-9, f"{d['err']:.3f} m")
check("径向 e_r ≈ −1.0（估计落在真值内侧）", abs(d["e_r"] + 1.0) < 1e-9, f"{d['e_r']:+.3f}")
check("切向 e_t ≈ 0", d["e_t"] < 1e-9, f"{d['e_t']:.6f}")
check("归因 = A 距离假设", classify(d["err"], d["e_r"], d["e_t"]) == "A 距离假设(径向)")

print("\n== 5. 误差分解：纯切向误差应进 e_t，并折算出方位残差 ==")
# 真值在 (2,0)；估计垂直偏了 0.2 m → 切向 0.2，径向 0
d2 = decompose((2.0, 0.2), (2.0, 0.0), station, r_assumed=2.0)
check("径向 e_r ≈ 0", abs(d2["e_r"]) < 1e-9, f"{d2['e_r']:+.3f}")
check("切向 e_t ≈ 0.2", abs(d2["e_t"] - 0.2) < 1e-9, f"{d2['e_t']:.3f}")
check("δθ ≈ atan2(0.2, 2.0)", abs(math.degrees(d2["dtheta_rad"]) - 5.7106) < 0.01,
      f"{math.degrees(d2['dtheta_rad']):.2f}°")
check("归因 = B 方位残差", classify(d2["err"], d2["e_r"], d2["e_t"]) == "B 方位残差(切向)")

print("\n== 6. 过期时间表按机动性分档 ==")
check("人 mobile → τ 最短", tau_of("person") < tau_of("cup") < tau_of("chair"),
      f"person {tau_of('person'):.0f}s < cup {tau_of('cup'):.0f}s < chair {tau_of('chair'):.0f}s")
check("未知类别兜底 furniture", mobility_of("ufo") == "furniture")

print()
if FAILS:
    print(f"❌ 自检未通过：{len(FAILS)} 项 —— {', '.join(FAILS)}")
    sys.exit(1)
print("✅ 几何链自检全部通过：符号、旋转、平移、误差分解、过期分档均符合预期。")
