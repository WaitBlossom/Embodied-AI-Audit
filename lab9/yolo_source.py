#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""yolo_source.py —— 第5课 /detections 的“同帧标签”读取（ROS 可选）。

设计：
  NullYoloSource    没有检测节点时返回 []（不伪造标签）；
  ManualYoloSource  离线/预演用固定标签；
  RosYoloSource     订阅 vision_msgs/Detection2DArray，取最近一帧的 class_id 集合。

ROS 依赖全部延迟导入：未 source 工作空间时 import 本文件不会报错。
真机/孪生首航时：
  python3 first_voyage.py --execute --ros --image ... --yolo-source ros
"""

import time


def parse_labels(text):
    """逗号（半角/全角）分隔 → 去重标签列表。"""
    if not text:
        return []
    if isinstance(text, (list, tuple, set)):
        items = list(text)
    else:
        items = str(text).replace("，", ",").split(",")
    return sorted({str(x).strip() for x in items if str(x).strip()})


class NullYoloSource:
    def latest(self):
        return []


class ManualYoloSource:
    def __init__(self, labels=None):
        self.labels = parse_labels(labels)

    def latest(self):
        return list(self.labels)


class RosYoloSource:
    """订阅 /detections，返回最近一帧的 class_id 集合。

    只取 class_id（第5课 detector_node.py 写入 hypothesis.class_id = label），
    不取 score；cross_check 只用标签做“有/无”比较。
    """

    def __init__(self, topic="/detections", timeout_s=2.0):
        self.topic = topic
        self.timeout_s = float(timeout_s)

    def latest(self):
        try:
            import rclpy
            from vision_msgs.msg import Detection2DArray
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(
                "ROS /detections 不可用：需要 source ROS 2 工作空间并安装 "
                f"vision_msgs（{type(e).__name__}: {e}）") from e

        owns_init = False
        if not rclpy.ok():
            rclpy.init()
            owns_init = True
        node = rclpy.create_node("lab9_yolo_source")
        labels = []

        def cb(msg):
            found = set()
            for det in msg.detections:
                for hyp in det.results:
                    cid = str(getattr(hyp.hypothesis, "class_id", "") or "").strip()
                    if cid:
                        found.add(cid)
            if found:
                labels[:] = sorted(found)

        sub = node.create_subscription(
            Detection2DArray, self.topic, cb, 10)
        deadline = time.time() + self.timeout_s
        try:
            while time.time() < deadline and not labels:
                rclpy.spin_once(node, timeout_sec=0.1)
        finally:
            node.destroy_subscription(sub)
            node.destroy_node()
            if owns_init:
                # 只关自己 init 的 context；教师栈/其它节点仍可继续用。
                rclpy.shutdown()
        return list(labels)
