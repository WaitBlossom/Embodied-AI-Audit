#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""camera_node.py —— 第5课相机接入：把 USB 相机图像发成 /image_raw，标定结果发成 /camera_info。
纪律：标定文件备份、相机别挪。相机一旦挪动，标定作废（fx、cx 全变，第6课方位角直接歪）。
用法：
  python3 camera_node.py --ros-args -p device:=0 -p width:=640 -p height:=480 -p fps:=30 \
      -p calib:=camera_info.yaml
"""

import yaml
import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image, CameraInfo
from cv_bridge import CvBridge


class CameraNode(Node):
    def __init__(self):
        super().__init__("camera_node")
        self.declare_parameter("device", 0)
        self.declare_parameter("width", 640)
        self.declare_parameter("height", 480)
        self.declare_parameter("fps", 30)
        self.declare_parameter("calib", "")      # 留空则发全 0 的 camera_info（未标定）
        self.declare_parameter("frame_id", "camera_optical")

        w = self.get_parameter("width").value
        h = self.get_parameter("height").value
        self.frame_id = self.get_parameter("frame_id").value

        calib = self.get_parameter("calib").value
        self.K, self.D = self._load_calib(calib, w, h)
        if calib:
            self.get_logger().info(f"已加载标定 {calib}: fx={self.K[0][0]:.2f} cx={self.K[0][2]:.2f}")

        self.cap = cv2.VideoCapture(self.get_parameter("device").value)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        self.cap.set(cv2.CAP_PROP_FPS, self.get_parameter("fps").value)
        if not self.cap.isOpened():
            raise RuntimeError("打不开相机设备，检查 USB 连接与 /dev/video*")

        self.bridge = CvBridge()
        self.pub_img = self.create_publisher(Image, "/image_raw", 10)
        self.pub_info = self.create_publisher(CameraInfo, "/camera_info", 10)
        self.create_timer(1.0 / self.get_parameter("fps").value, self.tick)

    def _load_calib(self, path, w, h):
        """支持 ROS camera_info yaml（camera_matrix.rows 格式）或扁平 fx/fy/cx/cy。"""
        if not path:
            return np.zeros((3, 3)), np.zeros((1, 5))
        with open(path, encoding="utf-8") as f:
            c = yaml.safe_load(f)
        if "camera_matrix" in c:
            K = np.array(c["camera_matrix"]["data"], dtype=np.float64).reshape(3, 3)
            D = np.array(c.get("distortion_coefficients", {}).get("data", [0] * 5), dtype=np.float64)
        else:
            fx, fy = c.get("fx", w), c.get("fy", c.get("fx", h))
            cx, cy = c.get("cx", w / 2.0), c.get("cy", h / 2.0)
            K = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=np.float64)
            D = np.array(c.get("dist", [0] * 5), dtype=np.float64)
        return K, D

    def tick(self):
        ok, frame = self.cap.read()
        if not ok:
            self.get_logger().warn("读帧失败")
            return
        now = self.get_clock().now().to_msg()

        img = self.bridge.cv2_to_imgmsg(frame, encoding="bgr8")
        img.header.stamp = now
        img.header.frame_id = self.frame_id
        self.pub_img.publish(img)

        info = CameraInfo()
        info.header = img.header
        info.width, info.height = frame.shape[1], frame.shape[0]
        info.k = self.K.reshape(-1).tolist()
        info.d = self.D.reshape(-1).tolist()
        info.distortion_model = "plumb_bob"
        self.pub_info.publish(info)


def main():
    rclpy.init()
    node = CameraNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.cap.release()
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
