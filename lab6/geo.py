#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""geo.py —— 第6课几何换算单一真源（纯 Python，不依赖 ROS，可离线自检）。
semantic_mapper.py 与 tape_measure.py 都从这里 import，保证“登记用的公式”与“抽查用的分解”是同一套。
四跳变换链：像素 u → 方位角 bearing → base 系射线点 → map 系坐标。
符号约定（右手系，x 前、y 左）：
  u < cx（画面左侧）→ bearing > 0 → base 系 +y。反了说明把图像左右当成地图左右了。
"""

import math

# 机动性类别 → 过期时间 τ（秒）。人走动快：τ 短；桌椅不动：τ 长。
DEFAULT_TAU = {"mobile": 30.0, "handheld": 120.0, "furniture": 900.0}
DEFAULT_MOBILITY = "furniture"
MOBILITY = {
    "person": "mobile",
    "cup": "handheld", "bottle": "handheld", "wine glass": "handheld", "book": "handheld",
    "cell phone": "handheld", "remote": "handheld", "backpack": "handheld",
    "handbag": "handheld", "keyboard": "handheld", "mouse": "handheld",
    "scissors": "handheld", "teddy bear": "handheld", "suitcase": "handheld",
    "chair": "furniture", "couch": "furniture", "dining table": "furniture",
    "bed": "furniture", "potted plant": "furniture", "toilet": "furniture",
    "refrigerator": "furniture", "tv": "furniture", "oven": "furniture",
    "sink": "furniture", "microwave": "furniture", "bench": "furniture",
}


def mobility_of(label):
    """类别 → 机动性档次；未知类别按 furniture（宁可晚判过期，不误杀）。"""
    return MOBILITY.get(label, DEFAULT_MOBILITY)


def tau_of(label, tau_table=None):
    return (tau_table or DEFAULT_TAU)[mobility_of(label)]


def bearing_of(u, cx, fx):
    """① 像素列 u → 方位角（弧度）。正值在机器人左手侧。"""
    return math.atan2(cx - u, fx)


def ray_to_robot(r, bearing):
    """② 方位角 + 距离带 → base 系射线点。"""
    return r * math.cos(bearing), r * math.sin(bearing)


def robot_to_map(gx_robot, gy_robot, x, y, yaw):
    """③ base 系 → map 系。等价于 gx = x + r·cos(yaw+b)、gy = y + r·sin(yaw+b)。"""
    c, s = math.cos(yaw), math.sin(yaw)
    return x + gx_robot * c - gy_robot * s, y + gx_robot * s + gy_robot * c


def project(u, cx, fx, r, pose):
    """完整四跳（④ 登记前的坐标计算部分）：返回 map 系 (gx, gy)。"""
    x, y, yaw = pose
    b = bearing_of(u, cx, fx)
    gx_r, gy_r = ray_to_robot(r, b)
    return robot_to_map(gx_r, gy_r, x, y, yaw)


def unit(dx, dy):
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else (0.0, 0.0)


def decompose(est, meas, station, r_assumed=1.0):
    """误差分解：把 e = est − meas 拆成径向 e_r 与切向 e_t。
    径向 ← 距离带假设 r_assumed 携带的误差；切向 ← 方位角残差（δθ ≈ e_t / d_true）。
    返回 dict：err, e_r, e_t, d_true, dtheta_rad, e_r_pred, ux, uy。"""
    ex, ey = est[0] - meas[0], est[1] - meas[1]
    err = math.hypot(ex, ey)
    ux, uy = unit(meas[0] - station[0], meas[1] - station[1])   # 视线方向
    e_r = ex * ux + ey * uy                                      # 投影到视线
    tx, ty = ex - e_r * ux, ey - e_r * uy                        # 垂直分量
    e_t = math.hypot(tx, ty)
    d_true = math.hypot(meas[0] - station[0], meas[1] - station[1])
    dtheta = math.atan2(e_t, d_true) if d_true > 1e-9 else 0.0
    return {"err": err, "e_r": e_r, "e_t": e_t, "d_true": d_true,
            "dtheta_rad": dtheta, "e_r_pred": abs(d_true - r_assumed),
            "ux": ux, "uy": uy}


def classify(err, e_r, e_t, big=0.30, comp=0.15):
    """归因：A 距离假设(径向) / B 方位残差(切向) / C 定位标定(都大)。"""
    if err < 1e-9:
        return "无误差"
    if err > big and abs(e_r) > comp and e_t > comp:
        return "C 定位/标定(两者都大)"
    return "A 距离假设(径向)" if abs(e_r) >= e_t else "B 方位残差(切向)"
