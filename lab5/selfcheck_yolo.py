#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck_yolo.py —— 第5课两道门离线自检（只需 numpy，不需要 onnxruntime/相机/实车）。
用合成模型输出验证：conf_th 第一道门、NMS 第二道门、坐标缩放回原图、空结果不崩。
上树莓派之前先跑这个——推理慢是硬件的事，后处理错是代码的事，两者要能分开定位。
用法：python3 -I selfcheck_yolo.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yolo_post import CLASS_NAMES, parse_and_nms, scale_to_orig

FAILS = []


def check(name, cond, detail=""):
    print(f"{'[通过]' if cond else '[失败]'} {name}" + (f"  {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def make_out(items, n_cls=80, n_anchor=10):
    """构造 [1, 4+C, N] 的合成输出。items: (cx, cy, w, h, cls_id, score)，未列出的锚点置零。"""
    out = np.zeros((1, 4 + n_cls, n_anchor), dtype=np.float32)
    for i, (cx, cy, w, h, cid, sc) in enumerate(items):
        out[0, 0:4, i] = [cx, cy, w, h]
        out[0, 4 + cid, i] = sc
    return out


CUP, BOTTLE = CLASS_NAMES.index("cup"), CLASS_NAMES.index("bottle")

print("== 1. 第一道门 conf_th：低于门槛的框必须消失 ==")
out = make_out([(160, 160, 40, 40, CUP, 0.90),
                (200, 160, 40, 40, BOTTLE, 0.20)])   # 第二个只有 0.20
dets = parse_and_nms(out, conf_th=0.5)
check("conf_th=0.5 只留高分框", len(dets) == 1, f"{len(dets)} 个")
check("留下的是 cup", dets and dets[0]["label"] == "cup")
dets_low = parse_and_nms(out, conf_th=0.1)
check("conf_th 降到 0.1 后两个都留", len(dets_low) == 2, f"{len(dets_low)} 个")

print("\n== 2. 第二道门 NMS：同一个杯子不许有五个框 ==")
out = make_out([(160, 160, 40, 40, CUP, 0.90),     # 中心框，最高分
                (162, 161, 40, 40, CUP, 0.80),     # 与上框 IoU 极高，应被抑制
                (165, 158, 40, 40, CUP, 0.70)])    # 同上，应被抑制
dets = parse_and_nms(out, conf_th=0.5, nms_iou=0.45)
check("三个重叠框只剩一个", len(dets) == 1, f"{len(dets)} 个")
check("留下的是最高分那个", dets and abs(dets[0]["score"] - 0.90) < 1e-6,
      f"score={dets[0]['score']:.2f}" if dets else "")

print("\n== 3. NMS 不该误杀：相隔很远的同类目标必须都留下 ==")
out = make_out([(60, 160, 40, 40, CUP, 0.90),
                (260, 160, 40, 40, CUP, 0.85)])    # 相距 200 px，无重叠
dets = parse_and_nms(out, conf_th=0.5)
check("两个远处的杯子都保留", len(dets) == 2, f"{len(dets)} 个")

print("\n== 4. 坐标缩放回原图（320 → 640）：第6课方位角依赖此约定 ==")
out = make_out([(160, 120, 40, 40, CUP, 0.90)])     # 320 空间中心
dets = scale_to_orig(parse_and_nms(out, 0.5), in_size=320, orig_w=640, orig_h=480)
d = dets[0]
check("中心列 u 翻倍 160→320", abs(d["u"] - 320.0) < 1e-6, f"u={d['u']:.1f}")
check("框宽翻倍 40→80", abs((d["x2"] - d["x1"]) - 80.0) < 1e-6)
check("u == cx 时方位角为 0（正前）", abs(320.0 - d["u"]) < 1e-9)

print("\n== 5. 空结果的稳健性：全低于门槛不能崩 ==")
out = make_out([(160, 160, 40, 40, CUP, 0.05)])
dets = parse_and_nms(out, conf_th=0.5)
check("返回空列表而非异常", dets == [], f"{dets}")
check("全零输出也不崩", parse_and_nms(np.zeros((1, 84, 10), dtype=np.float32), 0.5) == [])

print()
if FAILS:
    print(f"❌ 自检未通过：{len(FAILS)} 项 —— {', '.join(FAILS)}")
    sys.exit(1)
print("✅ 两道门自检全部通过：conf_th 筛分数、NMS 去重、缩放回原图、空结果稳健。")
