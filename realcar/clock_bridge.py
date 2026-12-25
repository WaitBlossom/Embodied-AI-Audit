#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clock_bridge.py —— 把板子消息的 MCU 上电时间戳改写成 ROS 系统时间。

固件 /s3_esp32 用 esp_timer 上电秒数给 /odom /scan /imu 打时间戳（如 210s），
而 ROS2/tf2 用 Unix 时间（~1.8e9s）。两者差 9 个数量级，tf2 缓冲会把刚到的
变换当成"早就过期"立刻清掉，导致 slam_toolbox 的 message filter 一直 queue full、
建不出图。本节点订阅原始话题、把 header.stamp 换成 ROS now，再以 *_ros 话题重发。

用法（domain 20）：
  export ROS_DOMAIN_ID=20
  python3 clock_bridge.py
"""
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, LaserScan


class ClockBridge(Node):
    """时间戳 = 板子时间戳 + 共享偏移（offset = ROS时间 - 板子esp_timer）。

    板子的 /odom 与 /scan 都用 esp_timer 打戳，两者相对时序是准的；旧版直接用
    "收到时刻 now()" 重打戳，会把 UDP/WiFi 抖动（几十 ms）带进时间戳，导致
    slam_toolbox 的 message filter 偶发丢帧、TF 内插偏差、scan matching 漂移。
    这里用慢速 EMA 估计一次共享偏移，保留原始相对时序。
    """
    EMA = 0.02
    RESET_NS = 5 * 10**9

    def __init__(self):
        super().__init__("clock_bridge")
        self.odom_pub = self.create_publisher(Odometry, "/odom_ros", 10)
        self.scan_pub = self.create_publisher(LaserScan, "/scan_ros", 10)
        self.imu_pub = self.create_publisher(Imu, "/imu_ros", 10)
        self.offset_ns = None

        self.create_subscription(Odometry, "/odom", self.on_odom, 10)
        self.create_subscription(LaserScan, "/scan", self.on_scan, 10)
        # /imu 是 best_effort，用 best_effort 订阅才收得到（否则每条都 warn）
        be = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(Imu, "/imu", self.on_imu, be)
        self.get_logger().info("clock_bridge 就绪：/odom /scan /imu -> *_ros（板子时钟 + 共享偏移）")

    def _restamp(self, msg):
        stamp = msg.header.stamp
        board_ns = int(stamp.sec) * 10**9 + int(stamp.nanosec)
        now_ns = self.get_clock().now().nanoseconds
        off = now_ns - board_ns
        if self.offset_ns is None or abs(off - self.offset_ns) > self.RESET_NS:
            self.offset_ns = off          # 首帧 / 板子重启（esp_timer 归零）
        else:
            self.offset_ns += (off - self.offset_ns) * self.EMA
        ros_ns = board_ns + int(self.offset_ns)
        msg.header.stamp.sec = ros_ns // 10**9
        msg.header.stamp.nanosec = ros_ns % 10**9

    def on_odom(self, msg):
        self._restamp(msg)
        self.odom_pub.publish(msg)

    def on_scan(self, msg):
        self._restamp(msg)
        self.scan_pub.publish(msg)

    def on_imu(self, msg):
        self._restamp(msg)
        self.imu_pub.publish(msg)


def main():
    rclpy.init()
    node = ClockBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
