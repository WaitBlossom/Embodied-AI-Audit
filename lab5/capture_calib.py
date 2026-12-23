#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""capture_calib.py —— 标定拍照：自动检测棋盘格，只在看到完整 8×6 棋盘时存图。

你只需把棋盘格在镜头前慢慢转角度、改变远近/倾斜，脚本自动在「能看到完整棋盘」的时刻存图，
存满 --n 张后自动停。这样每张都是有效棋盘，标定质量高、不用事后删废图。
存图前会做 180° 翻转，方向与 detector 看到的 /image_raw 一致（cx 才对齐）。

用法（domain 20，相机已上电、agent 在跑）：
  export ROS_DOMAIN_ID=20
  python3 capture_calib.py --out calib_imgs --n 15 --interval 2
"""

import argparse
import os
import time

import cv2
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
from sensor_msgs.msg import Image, CompressedImage
from cv_bridge import CvBridge


class Capture(Node):
    def __init__(self, src, out, n, interval, flip, cols, rows):
        super().__init__("capture_calib")
        self.bridge = CvBridge()
        self.out, self.n = out, n
        self.flip = flip
        self.pattern = (cols, rows)
        self.last_frame = None
        self.saved = 0
        self.min_gap = interval
        self.last_save_t = 0.0
        self.done = False
        os.makedirs(out, exist_ok=True)
        # 相机重连后发布端 QoS 实测为 RELIABLE（2026-12-23），订阅端必须匹配 RELIABLE，
        # 否则永远收不到帧（best_effort 订阅端 + reliable 发布端在 FastDDS 下不匹配）。
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         history=HistoryPolicy.KEEP_LAST)
        if src == "compressed":
            self.create_subscription(CompressedImage, "/espRos/esp32camera", self.on_compressed, qos)
        else:
            self.create_subscription(Image, "/image_raw", self.on_raw, qos)
        self.get_logger().info(
            f"自动抓取完整 {cols}x{rows} 棋盘 → {out}/，目标 {n} 张，最小间隔 {interval}s")

    def on_compressed(self, msg):
        try:
            self.last_frame = self.bridge.compressed_imgmsg_to_cv2(msg)
            self.try_save()
        except Exception:
            pass

    def on_raw(self, msg):
        try:
            self.last_frame = self.bridge.imgmsg_to_cv2(msg, "bgr8")
            self.try_save()
        except Exception:
            pass

    def try_save(self):
        if self.done or self.last_frame is None:
            return
        now = time.monotonic()
        if now - self.last_save_t < self.min_gap:
            return
        gray = cv2.cvtColor(self.last_frame, cv2.COLOR_BGR2GRAY)
        ok, _ = cv2.findChessboardCorners(gray, self.pattern, None)
        if not ok:
            return
        self.saved += 1
        self.last_save_t = now
        frame = cv2.flip(self.last_frame, self.flip) if self.flip != 0 else self.last_frame
        path = os.path.join(self.out, f"calib_{self.saved:03d}.jpg")
        cv2.imwrite(path, frame)
        self.get_logger().info(f"[{self.saved}/{self.n}] 存 {path}")
        if self.saved >= self.n:
            self.get_logger().info("已存满目标张数，Ctrl+C 结束")
            self.done = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", choices=["compressed", "raw"], default="compressed")
    ap.add_argument("--out", default="calib_imgs")
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--interval", type=float, default=2.0, help="两次存图最小间隔（秒）")
    ap.add_argument("--flip", type=int, default=-1,
                    help="-1=180°（与 detector 的 /image_raw 方向一致）；模块侧已翻转则 0")
    ap.add_argument("--cols", type=int, default=8)
    ap.add_argument("--rows", type=int, default=6)
    a = ap.parse_args()

    rclpy.init()
    node = Capture(a.src, a.out, a.n, a.interval, a.flip, a.cols, a.rows)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
