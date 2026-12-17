#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""smoke_test_model.py —— 离线冒烟：验证 yolov8n.onnx 的输入/输出形状与 yolo_post 解析匹配，
并对一张图跑一次完整推理，证明不接相机也能走通 detector 的推理链。
用法：
  python3 -I smoke_test_model.py                  # 用合成空白图（期望 0 检测，只为证明不崩）
  python3 -I smoke_test_model.py 某张图.jpg        # 对真实图推理，看检出
"""

import sys

import cv2
import numpy as np
import onnxruntime as ort

from yolo_post import parse_and_nms


def main():
    model = "yolov8n.onnx"
    sess = ort.InferenceSession(model, providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0]
    size = inp.shape[2] if isinstance(inp.shape[2], int) else 640
    print(f"输入 {inp.name} 形状 {inp.shape} 类型 {inp.type}（用输入尺寸 {size}）")
    for o in sess.get_outputs():
        print(f"输出 {o.name} 形状 {o.shape}")

    img_path = sys.argv[1] if len(sys.argv) > 1 else None
    img = cv2.imread(img_path) if img_path else np.zeros((480, 640, 3), np.uint8)
    if img is None:
        raise SystemExit(f"读不到图 {img_path}")

    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    blob = cv2.resize(rgb, (size, size)).astype(np.float32) / 255.0
    blob = blob.transpose(2, 0, 1)[None, ...]
    out = sess.run(None, {inp.name: blob})[0]
    print(f"模型输出形状 {out.shape}（期望 [1, 84, N]，即 4 框 + 80 类、无 objectness）")

    for th in (0.3, 0.5, 0.7):
        dets = parse_and_nms(out, th, 0.45)
        print(f"conf_th={th}: {len(dets)} 个检测")
        for d in dets[:10]:
            print(f"   {d['label']:<12} score={d['score']:.2f}  u={(d['x1'] + d['x2']) / 2.0:.0f}")


if __name__ == "__main__":
    main()
