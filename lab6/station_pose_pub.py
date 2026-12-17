#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""station_pose_pub.py —— 广播某站位的静态 tf（map→base_footprint），供 semantic_mapper 查询位姿。
站位坐标来自 stations.yaml（x, y 单位米；yaw 单位弧度）。
用法：python3 station_pose_pub.py --stations stations.yaml --station S07
stations.yaml 示例：
  S01: {x: 1.0, y: 2.0, yaw: 0.0}
  S07: {x: -0.5, y: 0.3, yaw: 1.5708}
"""

import argparse
import math

import yaml
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import TransformStamped
from tf2_ros import StaticTransformBroadcaster


class StationPosePub(Node):
    def __init__(self, x, y, yaw, target="map", base="base_footprint"):
        super().__init__("station_pose_pub")
        self.broadcaster = StaticTransformBroadcaster(self)
        t = TransformStamped()
        t.header.stamp = self.get_clock().now().to_msg()
        t.header.frame_id = target
        t.child_frame_id = base
        t.transform.translation.x = float(x)
        t.transform.translation.y = float(y)
        t.transform.translation.z = 0.0
        t.transform.rotation.z = math.sin(yaw / 2.0)
        t.transform.rotation.w = math.cos(yaw / 2.0)
        self.broadcaster.sendTransform(t)
        self.get_logger().info(f"广播站位 tf: {target}→{base} @({x},{y}) yaw={yaw:.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stations", required=True, help="stations.yaml 路径")
    ap.add_argument("--station", required=True, help="站位名（如 S07）")
    ap.add_argument("--target", default="map")
    ap.add_argument("--base", default="base_footprint")
    a = ap.parse_args()

    with open(a.stations, encoding="utf-8") as f:
        stations = yaml.safe_load(f) or {}
    if a.station not in stations:
        raise SystemExit(f"stations.yaml 中无站位 {a.station}")
    s = stations[a.station]
    x, y = s["x"], s["y"]
    yaw = s.get("yaw", 0.0)

    rclpy.init()
    node = StationPosePub(x, y, yaw, a.target, a.base)
    try:
        rclpy.spin(node)     # 静态 tf 为 latch，节点需保持存活
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
