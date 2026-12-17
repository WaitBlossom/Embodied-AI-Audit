#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""detector_node.py —— 第5课检测节点：ONNX YOLO 边端推理（CPUExecutionProvider）。
数据流：/image_raw(队列 1，天然跳帧) → resize 320×320 → ONNX Runtime(CPU) → parse_and_nms(两道门) → /detections(Detection2DArray)。
两道门：conf_th（置信度阈值，管“信不信这里有东西”）→ NMS（非极大值抑制，管“一个杯子不许有五个框”），后处理见 yolo_post.py。
bbox 一律发布为原图像素空间（640×480）：320 空间的框按比例缩放回原图——第6课方位角换算依赖此约定。
三档回放只改参数不改代码：-p conf_th:=0.3 / 0.5 / 0.7。
用法：
  python3 detector_node.py --ros-args -p conf_th:=0.5 -p model:=yolo_n_320.onnx
"""

import numpy as np
import onnxruntime as ort
import cv2
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge
from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose

from yolo_post import parse_and_nms, scale_to_orig


class Detector(Node):
    def __init__(self):
        super().__init__("detector_node")
        self.declare_parameter("conf_th", 0.5)           # 第一道门（工作阈值，三档回放改这里）
        self.declare_parameter("model", "yolo_n_320.onnx")
        self.declare_parameter("input_size", 320)
        self.declare_parameter("nms_iou", 0.45)          # 第二道门 NMS 的 IoU 阈值
        model = self.get_parameter("model").value
        self.input_size = self.get_parameter("input_size").value
        self.nms_iou = self.get_parameter("nms_iou").value

        # 边端推理：CPU 执行算子融合 / 内存复用
        self.sess = ort.InferenceSession(model, providers=["CPUExecutionProvider"])
        self.input_name = self.sess.get_inputs()[0].name
        self.bridge = CvBridge()

        self.create_subscription(Image, "/image_raw", self.cb, 1)   # 队列深度 1 ＝ 天然跳帧
        self.pub = self.create_publisher(Detection2DArray, "/detections", 10)
        self.get_logger().info(
            f"加载 {model}，输入 {self.input_size}，conf_th={self.get_parameter('conf_th').value}")

    def cb(self, msg):
        img = self.bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
        orig_h, orig_w = img.shape[:2]

        # resize 在推理前（320×320）；BGR→RGB（YOLO 输入通道序）
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        blob = cv2.resize(rgb, (self.input_size, self.input_size)).astype(np.float32) / 255.0
        blob = blob.transpose(2, 0, 1)[None, ...]                  # [1,3,320,320]

        out = self.sess.run(None, {self.input_name: blob})[0]
        conf_th = self.get_parameter("conf_th").value             # 运行时可改
        dets = scale_to_orig(parse_and_nms(out, conf_th, self.nms_iou),
                             self.input_size, orig_w, orig_h)
        self.pub.publish(self.to_msg(dets, msg.header))

    def to_msg(self, dets, header):
        """dets 已在原图像素空间，原样封成 Detection2DArray，透传原图 header。"""
        msg = Detection2DArray()
        msg.header = header
        for d in dets:
            det = Detection2D()
            det.bbox.center.position.x = (d["x1"] + d["x2"]) / 2.0
            det.bbox.center.position.y = (d["y1"] + d["y2"]) / 2.0
            det.bbox.size_x = d["x2"] - d["x1"]
            det.bbox.size_y = d["y2"] - d["y1"]
            hyp = ObjectHypothesisWithPose()
            hyp.hypothesis.class_id = d["label"]
            hyp.hypothesis.score = d["score"]
            det.results.append(hyp)
            msg.detections.append(det)
        return msg


def main():
    rclpy.init()
    node = Detector()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
