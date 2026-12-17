#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wifi_cam_bridge.py —— 第5课 WiFi 图传模块桥接节点。

把 ESP32 图传模块的 /espRos/esp32camera(CompressedImage) 转成 lab5 标准接口：
    /image_raw(bgr8 Image) + /camera_info(标定内参)。
为什么需要它：lab5 的 camera_node.py 是为 USB 摄像头(cv2.VideoCapture)写的；本组实车相机是
ESP32 WiFi 图传模块，发的是 domain 20 上的 CompressedImage(best_effort)，两者对不上。
本节点在 domain 20 订阅并重发，detector_node / semantic_mapper 统一吃 /image_raw + /camera_info。

QoS：模块发布端是 best_effort，订阅端必须显式 best_effort，否则永远收不到帧（已在 sub_img.py 踩过）。
坏帧容错：偶发丢包会得到不完整 JPEG，解码失败直接丢弃，不崩。

用法（必须先起 micro-ros-agent、给模块断电上电，domain 20）：
  export ROS_DOMAIN_ID=20
  python3 wifi_cam_bridge.py --ros-args -p calib:=camera_info.yaml
"""

import yaml
import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
from sensor_msgs.msg import Image, CameraInfo, CompressedImage
from cv_bridge import CvBridge


class WifiCamBridge(Node):
    def __init__(self):
        super().__init__("wifi_cam_bridge")
        self.declare_parameter("calib", "")            # 留空则发全 0 内参（未标定）
        self.declare_parameter("frame_id", "camera_optical")
        self.declare_parameter("sub_topic", "/espRos/esp32camera")
        self.declare_parameter("flip", -1)              # 画面倒置：默认 180°；模块侧已翻转则设 0

        self.frame_id = self.get_parameter("frame_id").value
        self.flip = self.get_parameter("flip").value
        calib = self.get_parameter("calib").value
        self.K, self.D = self._load_calib(calib)
        if calib:
            self.get_logger().info(f"已加载标定 {calib}: fx={self.K[0][0]:.2f} cx={self.K[0][2]:.2f}")

        self.bridge = CvBridge()
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT,
                         history=HistoryPolicy.KEEP_LAST)
        self.create_subscription(
            CompressedImage, self.get_parameter("sub_topic").value, self.on_compressed, qos)
        self.pub_img = self.create_publisher(Image, "/image_raw", 10)
        self.pub_info = self.create_publisher(CameraInfo, "/camera_info", 10)
        self.get_logger().info(
            f"订阅 {self.get_parameter('sub_topic').value}(best_effort) → /image_raw + /camera_info")

    def _load_calib(self, path):
        """支持 ROS camera_info yaml（camera_matrix.rows 格式）或扁平 fx/fy/cx/cy。"""
        if not path:
            return np.zeros((3, 3)), np.zeros((1, 5))
        with open(path, encoding="utf-8") as f:
            c = yaml.safe_load(f)
        if "camera_matrix" in c:
            K = np.array(c["camera_matrix"]["data"], dtype=np.float64).reshape(3, 3)
            D = np.array(c.get("distortion_coefficients", {}).get("data", [0] * 5),
                         dtype=np.float64)
        else:
            fx, fy = c.get("fx", 554.3), c.get("fy", c.get("fx", 554.3))
            cx, cy = c.get("cx", 320.0), c.get("cy", 240.0)
            K = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=np.float64)
            D = np.array(c.get("dist", [0] * 5), dtype=np.float64)
        return K, D

    def on_compressed(self, msg):
        try:
            frame = self.bridge.compressed_imgmsg_to_cv2(msg)
        except Exception as exc:
            self.get_logger().warn(f"decode failed, drop frame: {exc}")
            return
        if frame is None:
            self.get_logger().warn("corrupt JPEG frame, dropped")
            return

        if self.flip != 0:
            frame = cv2.flip(frame, self.flip)

        img = self.bridge.cv2_to_imgmsg(frame, encoding="bgr8")
        img.header.stamp = msg.header.stamp
        img.header.frame_id = self.frame_id
        self.pub_img.publish(img)

        info = CameraInfo()
        info.header = img.header
        info.height, info.width = frame.shape[:2]
        info.k = self.K.reshape(-1).tolist()
        info.d = self.D.reshape(-1).tolist()
        info.distortion_model = "plumb_bob"
        self.pub_info.publish(info)


def main():
    rclpy.init()
    node = WifiCamBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
