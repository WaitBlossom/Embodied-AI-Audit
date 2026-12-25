#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_drive.py —— 最小直行测试：发 2s 前进指令 v=0.3 m/s（四电机 PID 轮速闭环，应前进约 0.6 m），
看 /odom 动不动、直不直（spin_once 版，不崩）。"""
import rclpy, time
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry


class T(Node):
    def __init__(self):
        super().__init__('test_drive')
        self.p = None
        self.create_subscription(Odometry, '/odom', self.cb, 10)
        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)

    def cb(self, m):
        self.p = (m.pose.pose.position.x, m.pose.pose.position.y)


rclpy.init()
n = T()

# 等订阅匹配 + 收到第一帧 odom
for _ in range(80):
    rclpy.spin_once(n, timeout_sec=0.05)
    if n.p is not None:
        break
print('BEFORE pos =', n.p)

tw = Twist(); tw.linear.x = 0.3
for _ in range(40):          # 2s 持续发前进指令
    n.pub.publish(tw)
    rclpy.spin_once(n, timeout_sec=0.05)

tw.linear.x = 0.0
n.pub.publish(tw)
for _ in range(20):          # 停稳
    rclpy.spin_once(n, timeout_sec=0.05)
print('AFTER  pos =', n.p)

n.destroy_node()
rclpy.shutdown()
