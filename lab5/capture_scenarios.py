#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""capture_scenarios.py —— 第5课实验5-2 场景拍照：20 场景（10 公开 + 10 自选）各拍一张。

交互式：摆好第 i 个场景 → 回车拍一张（存 scenarios/01.jpg ... 20.jpg）；q 提前退出。
注意文件名顺序必须与 labels.csv 的 scenario/image 列一一对应（01.jpg 对应 01 行）。

用法（domain 20，直接订阅压缩流）：
  export ROS_DOMAIN_ID=20
  python3 capture_scenarios.py --out scenarios --n 20
"""

import argparse
import os
import sys
import threading
import time

import cv2
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
from sensor_msgs.msg import Image, CompressedImage
from cv_bridge import CvBridge


class Capture(Node):
    def __init__(self, src, out, n, start=1):
        super().__init__("capture_scenarios")
        self.bridge = CvBridge()
        self.out, self.n = out, n
        self.last_frame = None
        self.idx = start - 1
        os.makedirs(out, exist_ok=True)
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         history=HistoryPolicy.KEEP_LAST)
        if src == "compressed":
            self.create_subscription(CompressedImage, "/espRos/esp32camera",
                                     self.on_compressed, qos)
        else:
            self.create_subscription(Image, "/image_raw", self.on_raw, qos)
        self.get_logger().info(f"回车拍一张（共 {n} 张，存 {out}/），q 退出")

    def on_compressed(self, msg):
        try:
            self.last_frame = self.bridge.compressed_imgmsg_to_cv2(msg)
        except Exception:
            pass

    def on_raw(self, msg):
        try:
            self.last_frame = self.bridge.imgmsg_to_cv2(msg, "bgr8")
        except Exception:
            pass

    def snap(self):
        if self.last_frame is None:
            self.get_logger().warn("还没收到帧，稍等再回车")
            return False
        self.idx += 1
        path = os.path.join(self.out, f"{self.idx:02d}.jpg")
        frame = cv2.flip(self.last_frame, -1)   # 与 bridge/detector 方向一致
        cv2.imwrite(path, frame)
        self.get_logger().info(f"[{self.idx}/{self.n}] 存 {path}")
        return self.idx >= self.n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", choices=["compressed", "raw"], default="compressed")
    ap.add_argument("--out", default="scenarios")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--start", type=int, default=1,
                    help="起始编号（续拍用：--start 16 从 16.jpg 开始，不覆盖前 15 张）")
    ap.add_argument("--interval", type=float, default=0.0,
                    help=">0 自动每隔 N 秒拍一张；0=回车触发")
    a = ap.parse_args()

    rclpy.init()
    node = Capture(a.src, a.out, a.n, a.start)

    t = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    t.start()

    if a.interval > 0:
        print(f"自动模式：每 {a.interval}s 拍一张，共 {a.n} 张")
        try:
            while True:
                time.sleep(a.interval)
                if node.snap():
                    break
        except KeyboardInterrupt:
            pass
    else:
        print("按回车拍下一张，q 退出")
        try:
            for line in sys.stdin:
                if line.strip() == "q":
                    break
                if node.snap():
                    break
        finally:
            pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
