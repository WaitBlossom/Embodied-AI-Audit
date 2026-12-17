#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""det_inject.py —— 第6课孪生侧合成检测注入：向 /detections 发一条合成 Detection2D，验几何链（孪生无相机）。
bbox 按原图 640×480 像素空间给出（与 camera_info 标定分辨率一致，D2）。
用法：
  python3 det_inject.py --u 320 --label cup       # 正前（u=cx=320）
  python3 det_inject.py --u 220 --label bottle    # 左侧（u<cx → bearing>0）
  python3 det_inject.py --u 420 --label backpack  # 右侧（u>cx → bearing<0）
  python3 det_inject.py --u 320 --label cup       # 重复 cup → semantic_mapper 应合并 n_obs=2
"""

import argparse
import rclpy
from rclpy.node import Node
from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose


class DetInject(Node):
    def __init__(self, u, v, label, conf, w, h, frame):
        super().__init__("det_inject")
        self.pub = self.create_publisher(Detection2DArray, "/detections", 10)
        self.u, self.v = float(u), float(v)
        self.label, self.conf = label, float(conf)
        self.w, self.h = float(w), float(h)
        self.frame = frame

    def fire(self):
        d = Detection2D()
        d.bbox.center.position.x = self.u
        d.bbox.center.position.y = self.v
        d.bbox.size_x = self.w
        d.bbox.size_y = self.h
        hyp = ObjectHypothesisWithPose()
        hyp.hypothesis.class_id = self.label
        hyp.hypothesis.score = self.conf
        d.results.append(hyp)

        msg = Detection2DArray()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self.frame
        msg.detections.append(d)
        self.pub.publish(msg)
        self.get_logger().info(f"注入 {self.label} @u={self.u} conf={self.conf}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--u", type=float, required=True, help="bbox 中心列（原图 640 空间；cx=320 为正前）")
    ap.add_argument("--label", type=str, required=True, help="类别标签")
    ap.add_argument("--v", type=float, default=240.0, help="bbox 中心行（原图 480 空间）")
    ap.add_argument("--conf", type=float, default=0.9, help="置信度（默认高于门槛）")
    ap.add_argument("--w", type=float, default=40.0, help="框宽（像素）")
    ap.add_argument("--h", type=float, default=40.0, help="框高（像素）")
    ap.add_argument("--frame", default="camera_optical", help="header frame_id")
    a = ap.parse_args()

    rclpy.init()
    node = DetInject(a.u, a.v, a.label, a.conf, a.w, a.h, a.frame)
    node.fire()
    rclpy.spin_once(node, timeout_sec=0.5)   # 让消息真正送出
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
