#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import cv2, glob, os, sys
import numpy as np
import onnxruntime as ort
sys.path.insert(0, '/home/lr/ProjectLab/lab5')
from yolo_post import parse_and_nms

sess = ort.InferenceSession('/home/lr/ProjectLab/lab5/yolov8n.onnx', providers=['CPUExecutionProvider'])
inp = sess.get_inputs()[0].name

for f in sorted(glob.glob('/home/lr/ProjectLab/lab5/scenarios/*.jpg')):
    img = cv2.imread(f)
    name = os.path.basename(f)
    if img is None:
        print(f'{name}: READ FAIL'); continue
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    blob = cv2.resize(rgb, (640, 640)).astype(np.float32) / 255.0
    blob = blob.transpose(2, 0, 1)[None, ...]
    out = sess.run(None, {inp: blob})[0]
    for th in (0.3, 0.5, 0.7):
        dets = parse_and_nms(out, th, 0.45)
        labs = sorted(set(d['label'] for d in dets))
        print(f'{name}: {img.shape[1]}x{img.shape[0]} mean={img.mean():.0f}  th={th} dets={labs}')
