#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""conf_replay.py —— 第5课实验5-2：三档阈值回放，出混淆矩阵与工作阈值。
纪律：同一批场景（10 公开 + 10 自选 = 20 场景）跑三档 conf_th = 0.3 / 0.5 / 0.7，共 60 次计数。
只改参数不改代码：本脚本直接复读同一批图，用 conf_th 作唯一自变量，避免“换代码导致不可比”。
混淆矩阵按“场景级盘点”定义（每场景一个目标类别）：
  真值有 & 检出 ≥1 → TP（命中）     真值无 & 检出 ≥1 → FP（误报）
  真值有 & 检出 = 0 → FN（漏检）     真值无 & 检出 = 0 → TN（正确空场）
  精确率 P = TP/(TP+FP)   召回率 R = TP/(TP+FN)
依赖标签文件 labels.csv（列：scenario,image,class,gt_count）。gt_count>0 视为“真值有该目标”。
用法：
  python3 conf_replay.py --images scenarios/ --labels labels.csv --model yolo_n_320.onnx \
      --thresholds 0.3 0.5 0.7 --out confusion_matrix.csv
"""

import argparse
import csv
import os
import sys

import cv2
import numpy as np
import onnxruntime as ort

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yolo_post import parse_and_nms        # 与 detector_node.py 同一后处理真源


def infer(sess, input_name, size, path):
    img = cv2.imread(path)
    if img is None:
        raise SystemExit(f"读不到图: {path}")
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    blob = cv2.resize(rgb, (size, size)).astype(np.float32) / 255.0
    blob = blob.transpose(2, 0, 1)[None, ...]
    return sess.run(None, {input_name: blob})[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True, help="场景图片目录")
    ap.add_argument("--labels", required=True, help="labels.csv（scenario,image,class,gt_count）")
    ap.add_argument("--model", default="yolo_n_320.onnx")
    ap.add_argument("--input-size", type=int, default=320)
    ap.add_argument("--nms-iou", type=float, default=0.45)
    ap.add_argument("--thresholds", type=float, nargs="+", default=[0.3, 0.5, 0.7])
    ap.add_argument("--out", default="confusion_matrix.csv")
    a = ap.parse_args()

    with open(a.labels, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f)]

    sess = ort.InferenceSession(a.model, providers=["CPUExecutionProvider"])
    input_name = sess.get_inputs()[0].name

    # 逐图推理一次，缓存各阈值的检出计数（同一张图不重复推理，节省 3 倍时间）
    cache = {}
    for r in rows:
        img_path = os.path.join(a.images, r["image"])
        if r["image"] in cache:
            continue
        out = infer(sess, input_name, a.input_size, img_path)
        cache[r["image"]] = {
            th: parse_and_nms(out, th, a.nms_iou) for th in a.thresholds}

    summary = []
    for th in a.thresholds:
        tp = fp = fn = tn = 0
        for r in rows:
            want = float(r["gt_count"]) > 0
            dets = cache[r["image"]][th]
            got = any(d["label"] == r["class"] for d in dets)
            if want and got:
                tp += 1
            elif want and not got:
                fn += 1
            elif not want and got:
                fp += 1
            else:
                tn += 1
        p = tp / (tp + fp) if tp + fp else float("nan")
        rc = tp / (tp + fn) if tp + fn else float("nan")
        f1 = 2 * p * rc / (p + rc) if p == p and rc == rc and p + rc else float("nan")
        summary.append({"conf_th": th, "TP": tp, "FP": fp, "FN": fn, "TN": tn,
                        "precision": round(p, 3), "recall": round(rc, 3), "f1": round(f1, 3)})

    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["conf_th", "TP", "FP", "FN", "TN",
                                          "precision", "recall", "f1"])
        w.writeheader()
        w.writerows(summary)

    print(f"{'conf_th':>8} {'TP':>4} {'FP':>4} {'FN':>4} {'TN':>4} {'P':>7} {'R':>7} {'F1':>7}")
    for s in summary:
        print(f"{s['conf_th']:>8.2f} {s['TP']:>4} {s['FP']:>4} {s['FN']:>4} {s['TN']:>4} "
              f"{s['precision']:>7.3f} {s['recall']:>7.3f} {s['f1']:>7.3f}")
    print("\n判工作阈值：漏检（FN）容忍度低 → 偏低阈值；误报（FP）容忍度低 → 偏高阈值。")
    print("本组工作阈值 = ____（填完写进第6课 conf_th 入口门，并说明 P/R 取舍理由）")
    print(f"已写出 {a.out}（同批 {len(rows)} 场景 × {len(a.thresholds)} 档 = "
          f"{len(rows) * len(a.thresholds)} 次计数）")


if __name__ == "__main__":
    main()
