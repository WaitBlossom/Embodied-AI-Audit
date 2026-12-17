#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""yolo_post.py —— 第5课检测后处理单一真源：detector_node.py 与 conf_replay.py 都从这里 import。
两份代码共用同一套 conf_th → NMS，保证“三档回放”与“在线检测”结果可比（避免两处漂移）。
约定：out 形状 [1, 4+C, N]，坐标在输入空间（默认 320）、xywh；返回框坐标仍在输入空间。
"""

import numpy as np

CLASS_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush",
]


def nms(xyxy, scores, iou_th):
    """第二道门：非极大值抑制。输入 [K,4] xyxy 与 [K] 分数，返回保留索引列表。"""
    order = scores.argsort()[::-1].tolist()
    keep = []
    while order:
        i = order.pop(0)
        keep.append(i)
        if not order:
            break
        rest = xyxy[order]
        ix1 = np.maximum(xyxy[i][0], rest[:, 0])
        iy1 = np.maximum(xyxy[i][1], rest[:, 1])
        ix2 = np.minimum(xyxy[i][2], rest[:, 2])
        iy2 = np.minimum(xyxy[i][3], rest[:, 3])
        inter = np.clip(ix2 - ix1, 0, None) * np.clip(iy2 - iy1, 0, None)
        area = (xyxy[i][2] - xyxy[i][0]) * (xyxy[i][3] - xyxy[i][1])
        areas = (rest[:, 2] - rest[:, 0]) * (rest[:, 3] - rest[:, 1])
        iou = inter / np.maximum(area + areas - inter, 1e-6)
        order = [o for o, v in zip(order, iou) if v < iou_th]
    return keep


def parse_and_nms(out, conf_th, nms_iou=0.45):
    """两道门：conf_th（信不信这里有东西）→ NMS（一个杯子不许有五个框）。
    返回 [{"x1","y1","x2","y2","score","cls_id","label"}]，坐标在模型输入空间。"""
    preds = np.squeeze(out, axis=0)          # [4+C, N]
    boxes = preds[:4, :].T                   # [N,4] cx,cy,w,h
    cls = preds[4:, :].T                     # [N,C]（v8 无 objectness）
    cls_ids = cls.argmax(axis=1)
    cls_scores = cls.max(axis=1)

    keep = cls_scores >= conf_th             # 第一道门
    if not keep.any():
        return []
    cx, cy, w, h = boxes[keep].T
    xyxy = np.stack([cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0], axis=1)
    scores = cls_scores[keep]
    ids = cls_ids[keep]

    dets = []
    for i in nms(xyxy, scores, nms_iou):     # 第二道门
        cid = int(ids[i])
        dets.append({
            "x1": float(xyxy[i][0]), "y1": float(xyxy[i][1]),
            "x2": float(xyxy[i][2]), "y2": float(xyxy[i][3]),
            "score": float(scores[i]),
            "cls_id": cid,
            "label": CLASS_NAMES[cid] if cid < len(CLASS_NAMES) else str(cid),
        })
    return dets


def scale_to_orig(dets, in_size, orig_w, orig_h):
    """把 320 空间的框缩放回原图像素空间（640×480）。第6课方位角换算依赖此约定。"""
    sx = orig_w / float(in_size)
    sy = orig_h / float(in_size)
    for d in dets:
        d["x1"] *= sx; d["x2"] *= sx
        d["y1"] *= sy; d["y2"] *= sy
        d["u"] = (d["x1"] + d["x2"]) / 2.0    # 中心列，供 bearing 换算
        d["v"] = (d["y1"] + d["y2"]) / 2.0
    return dets
