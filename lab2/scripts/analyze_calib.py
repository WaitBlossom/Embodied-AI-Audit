#!/usr/bin/env python3
"""analyze_calib.py — 拆解 calib 结果：累计角 / 残角 / 退出后滑行角 / 平均角速度

用法：python3 analyze_calib.py [json]（默认 data/real_calib_20261013.json）
"""
import json
import math
import sys

P = sys.argv[1] if len(sys.argv) > 1 else \
    '/home/lr/ProjectLab/lab2/data/real_calib_20261013.json'
d = json.load(open(P))
od = d['odom_disp']
acc = abs(od['turn_accum_deg'])
dy = od['dyaw_deg']                      # norm_ang(end-start)，只在 (-180,180]
dur = d['duration_s']

# 把 wrapped 的 dyaw 解回「acc 附近」的真实总值
k = round((acc - abs(dy)) / 360.0)
full = abs(dy) + 360.0 * k if dy >= 0 else abs(dy) + 360.0 * k
coast = full - acc

print(f'文件            {P}')
print(f'mode            {d["mode"]}')
print(f'duration        {dur:.2f} s')
print()
print(f'累计角 accum    {acc:9.2f}°   ({acc/360:.3f} 圈)  ← 循环退出那一刻')
print(f'终点位姿残角    {dy:9.2f}°   (wrapped)')
print(f'实测总转角 full {full:9.2f}°   ({full/360:.3f} 圈)  ← 含滑行')
print(f'退出后滑行 coast{coast:9.2f}°   ← 0.3s brake 期间仍在转')
print()
print(f'平均角速度      {full/dur:9.1f} °/s    (指令 wz=1.5 rad/s = 85.9 °/s)')
print(f'                       {full/dur/(180/math.pi):.2f} rad/s')
print(f'              →  实际 / 指令 = {(full/dur)/85.9:.2f} ×')
print()
print(f'净位移          {od["dist"]*1000:9.2f} mm   (理想原地转应为 ~0)')
