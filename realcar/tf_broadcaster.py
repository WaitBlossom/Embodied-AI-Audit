#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tf_broadcaster.py —— 实车 TF 树广播器。

固件 /s3_esp32 只发 /odom /imu /scan 话题，不发 TF。slam_toolbox / nav2 需要 TF 树：
    odom -> base_footprint (动态，来自 /odom)
    base_footprint -> base_link (静态，底盘到本体)
    base_link -> laser_frame (静态，本体到雷达)

用法（domain 20）：
  export ROS_DOMAIN_ID=20
  python3 tf_broadcaster.py
"""
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
from tf2_ros import StaticTransformBroadcaster, TransformBroadcaster


def make_static(parent, child, x=0.0, y=0.0, z=0.0, roll=0.0, pitch=0.0, yaw=0.0):
    t = TransformStamped()
    t.header.frame_id = parent
    t.child_frame_id = child
    t.transform.translation.x = x
    t.transform.translation.y = y
    t.transform.translation.z = z
    # 只支持 roll/pitch/yaw 三欧拉角（本车静态偏移基本是 0 或绕 z）
    import math
    cy, sy = math.cos(yaw / 2.0), math.sin(yaw / 2.0)
    cp, sp = math.cos(pitch / 2.0), math.sin(pitch / 2.0)
    cr, sr = math.cos(roll / 2.0), math.sin(roll / 2.0)
    t.transform.rotation.w = cr * cp * cy + sr * sp * sy
    t.transform.rotation.x = sr * cp * cy - cr * sp * sy
    t.transform.rotation.y = cr * sp * cy + sr * cp * sy
    t.transform.rotation.z = cr * cp * sy - sr * sp * cy
    return t


class TfBroadcaster(Node):
    def __init__(self):
        super().__init__("tf_broadcaster")
        self.tf = TransformBroadcaster(self)
        self.stf = StaticTransformBroadcaster(self)

        # 静态偏移（2026-12-26 实测）：车体 23cm(长×x) × 15cm(宽×y)，base_footprint=车体中心；
        # 雷达距车前面 12cm → x = 0.23/2 - 0.12 = -0.005 m；
        # 雷达距车右面 8cm → y = -0.15/2 + 0.08 = +0.005 m；z≈0.10 m。
        self.stf.sendTransform([
            make_static("base_footprint", "base_link", 0.0, 0.0, 0.0),
            make_static("base_link", "laser_frame", -0.005, 0.005, 0.10),
        ])

        self.create_subscription(Odometry, "/odom_ros", self.on_odom, 10)
        self.get_logger().info("TF 广播就绪：odom->base_footprint (动态) + 两条静态")

    def on_odom(self, msg):
        t = TransformStamped()
        t.header.stamp = msg.header.stamp
        t.header.frame_id = msg.header.frame_id          # "odom"
        t.child_frame_id = msg.child_frame_id            # "base_footprint"
        t.transform.translation.x = msg.pose.pose.position.x
        t.transform.translation.y = msg.pose.pose.position.y
        t.transform.translation.z = msg.pose.pose.position.z
        t.transform.rotation = msg.pose.pose.orientation
        self.tf.sendTransform(t)


def main():
    rclpy.init()
    node = TfBroadcaster()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
