#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drive_yaw.py —— 前进 2s（v=0.3 m/s，四电机 PID 闭环），报位置 + 航向角，
用于判断四电机正反转/左右是否同速直行（yaw 应接近 0°）。"""
import rclpy, time, math
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry


def yaw_of(q):
    return math.degrees(math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                                   1.0 - 2.0 * (q.y * q.y + q.z * q.z)))


class T(Node):
    def __init__(self):
        super().__init__('drive_yaw')
        self.p = None
        self.yaw = None
        self.create_subscription(Odometry, '/odom', self.cb, 10)
        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)

    def cb(self, m):
        self.p = (m.pose.pose.position.x, m.pose.pose.position.y)
        self.yaw = yaw_of(m.pose.pose.orientation)


rclpy.init()
n = T()
for _ in range(60):
    rclpy.spin_once(n, timeout_sec=0.05)
    if n.p is not None:
        break
print(f'BEFORE pos={n.p} yaw={n.yaw}')
tw = Twist(); tw.linear.x = 0.3
for _ in range(40):
    n.pub.publish(tw)
    rclpy.spin_once(n, timeout_sec=0.05)
tw.linear.x = 0.0
n.pub.publish(tw)
for _ in range(20):
    rclpy.spin_once(n, timeout_sec=0.05)
print(f'AFTER  pos={n.p} yaw={n.yaw}')
n.destroy_node()
rclpy.shutdown()
