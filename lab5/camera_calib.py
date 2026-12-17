#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""camera_calib.py —— 第5课相机标定（离线，不需 ROS）：棋盘格 8×6 内角点，方格边长 0.024 m。
产出 camera_info 格式 yaml（camera_matrix / distortion_coefficients），供 camera_node.py 加载。
纪律：标定文件备份、相机别挪。重标定后必须重跑第6课卷尺抽查，因为 fx、cx 变了。
用法：
  python3 camera_calib.py --images calib_imgs/ --out camera_info.yaml
  python3 camera_calib.py --images calib_imgs/ --out camera_info.yaml --cols 8 --rows 6 --square 0.024
"""

import argparse
import glob
import os

import cv2
import numpy as np
import yaml


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True, help="标定图片目录")
    ap.add_argument("--out", default="camera_info.yaml")
    ap.add_argument("--cols", type=int, default=8, help="内角点列数")
    ap.add_argument("--rows", type=int, default=6, help="内角点行数")
    ap.add_argument("--square", type=float, default=0.024, help="方格边长（米）")
    a = ap.parse_args()

    pattern = (a.cols, a.rows)
    # 世界坐标：Z=0 平面上等间距棋盘（单位米）
    objp = np.zeros((a.cols * a.rows, 3), np.float32)
    objp[:, :2] = np.mgrid[0:a.cols, 0:a.rows].T.reshape(-1, 2) * a.square
    obj_points, img_points = [], []

    files = sorted(sum([glob.glob(os.path.join(a.images, e))
                        for e in ("*.jpg", "*.jpeg", "*.png", "*.bmp")], []))
    if not files:
        raise SystemExit(f"{a.images} 下没有图片")
    size = None
    for f in files:
        img = cv2.imread(f)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        size = gray.shape[::-1]
        ok, corners = cv2.findChessboardCorners(gray, pattern, None)
        if not ok:
            print(f"[跳过] 未找到完整棋盘: {os.path.basename(f)}")
            continue
        corners = cv2.cornerSubPix(
            gray, corners, (11, 11), (-1, -1),
            (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001))
        obj_points.append(objp)
        img_points.append(corners)
        print(f"[有效] {os.path.basename(f)}")

    if len(obj_points) < 10:
        raise SystemExit(f"有效棋盘 {len(obj_points)} 张，太少（建议 ≥ 10 张不同角度）")

    rms, K, D, _, _ = cv2.calibrateCamera(obj_points, img_points, size, None, None)
    fx, fy = K[0, 0], K[1, 1]
    cx, cy = K[0, 2], K[1, 2]
    print(f"重投影误差 RMS = {rms:.4f} px   fx={fx:.2f} fy={fy:.2f} cx={cx:.2f} cy={cy:.2f}")
    print("提示：RMS 明显大于 1 px 说明棋盘拿得不够平/角度太单一，重拍。")

    out = {
        "image_width": int(size[0]), "image_height": int(size[1]),
        "camera_name": "usb_cam",
        "camera_matrix": {"rows": 3, "cols": 3,
                          "data": [float(v) for v in K.reshape(-1)]},
        "distortion_model": "plumb_bob",
        "distortion_coefficients": {"rows": 1, "cols": 5,
                                    "data": [float(v) for v in D.reshape(-1)]},
        "reprojection_error": float(rms),
        "n_images": len(obj_points),
        "checkerboard": {"cols": a.cols, "rows": a.rows, "square_m": a.square},
    }
    with open(a.out, "w", encoding="utf-8") as f:
        yaml.safe_dump(out, f, allow_unicode=True, sort_keys=False)
    print(f"已写出 {a.out}（请备份！相机挪动即作废）")


if __name__ == "__main__":
    main()
