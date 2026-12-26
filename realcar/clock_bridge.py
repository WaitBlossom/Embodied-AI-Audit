#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clock_bridge.py —— 把板子消息的 MCU 上电时间戳改写成 ROS 系统时间。

固件 /s3_esp32 用 esp_timer 上电秒数给 /odom /scan /imu 打时间戳（如 210s），
而 ROS2/tf2 用 Unix 时间（~1.8e9s）。两者差 9 个数量级，tf2 缓冲会把刚到的
变换当成"早就过期"立刻清掉，导致 slam_toolbox 的 message filter 一直 queue full、
建不出图。本节点订阅原始话题、把 header.stamp 换成 ROS 时间，再以 *_ros 话题重发。

用法（domain 20）：
  export ROS_DOMAIN_ID=20
  python3 clock_bridge.py
"""
from collections import deque

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, LaserScan


class ClockBridge(Node):
    """时间戳 = 板子时间戳 + 共享偏移（offset = ROS时间 - 板子esp_timer）。

    板子的 /odom 与 /scan 都用 esp_timer 打戳，两者相对时序是准的；但 UDP/WiFi
    抖动（实测 4~100ms，偶发 ~1.6s 停顿后的成串突发）会让"到达时刻"偏离真实
    采样时刻。

    旧版用 EMA(到达 - 板子) 估计偏移（每条消息更新）：网络一停顿、一簇滞后消息
    涌进来时，offset 会被每条 2% 地往未来方向拽高，最多可达 ~1.6s；之后到达的
    扫描就被打上"未来"时间戳，slam_toolbox / AMCL 按扫描时刻查 TF 时只能报
    extrapolation into the future，等待超过一帧间隔就被 message filter 丢掉
    （实测每 ~2.6s 丢一帧，~6%）。

    现版改为「滑动窗口最小延迟」估计：
      off_i = 到达时刻_i - 板子时刻_i = 真实偏移 + 该包单程延迟（>= 0）
      取最近 WINDOW_NS 内所有消息 off 的最小值作为偏移（最接近真实偏移的下界，
      对应延迟最小的包）。突发/抖动只会让 off 变大，不会影响最小值；offset 只
      立即往下调到新的更小值，往上只做极慢的漂移跟随（时钟晶振偏差），并额外
      减去固定 SAFETY_LAG_NS 余量，保证时间戳永远落在"当前到达时刻"之前。
    板子重启：esp_timer 归零 → 板子时间戳比上一条回退 >1s，检测到即重置窗口。
    """
    WINDOW_NS = 20 * 10**9               # 滑动窗口长度 20s
    BOARD_RESET_BACKWARD_NS = 1 * 10**9  # 板子时间戳回退超过 1s 视为重启
    SAFETY_LAG_NS = 20 * 10**6           # 额外向后偏移 20ms，保证戳在过去
    UPWARD_RATE = 0.005                  # offset 允许的慢速上调系数（仅跟随晶振漂移）

    def __init__(self):
        super().__init__("clock_bridge")
        self.odom_pub = self.create_publisher(Odometry, "/odom_ros", 10)
        self.scan_pub = self.create_publisher(LaserScan, "/scan_ros", 10)
        self.imu_pub = self.create_publisher(Imu, "/imu_ros", 10)
        self.offset_ns = None
        self.last_board_ns = None
        self.samples = deque()  # (arrival_ns, off_ns)

        self.create_subscription(Odometry, "/odom", self.on_odom, 10)
        self.create_subscription(LaserScan, "/scan", self.on_scan, 10)
        # /imu 是 best_effort，用 best_effort 订阅才收得到（否则每条都 warn）
        be = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(Imu, "/imu", self.on_imu, be)
        self.get_logger().info("clock_bridge 就绪：/odom /scan /imu -> *_ros（板子时钟 + 窗口最小延迟偏移）")

    def _restamp(self, msg):
        stamp = msg.header.stamp
        board_ns = int(stamp.sec) * 10**9 + int(stamp.nanosec)
        now_ns = self.get_clock().now().nanoseconds
        off = now_ns - board_ns

        reset = self.offset_ns is None
        if not reset and board_ns + self.BOARD_RESET_BACKWARD_NS < self.last_board_ns:
            self.get_logger().warn("板子时间戳回退（重启？），重置偏移估计")
            reset = True
        if reset:
            self.samples.clear()
            self.last_board_ns = board_ns
        elif board_ns > self.last_board_ns:
            self.last_board_ns = board_ns

        # 只保留最近 WINDOW_NS 内的样本；窗口最小 off = 真实偏移 + 最小单程延迟
        self.samples.append((now_ns, off))
        while now_ns - self.samples[0][0] > self.WINDOW_NS:
            self.samples.popleft()
        target = min(o for _, o in self.samples)

        if reset or self.offset_ns is None:
            self.offset_ns = target
        elif target < self.offset_ns:
            self.offset_ns = target            # 向下（更靠过去）立即跟随
        else:
            self.offset_ns += int((target - self.offset_ns) * self.UPWARD_RATE)

        ros_ns = board_ns + self.offset_ns - self.SAFETY_LAG_NS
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
