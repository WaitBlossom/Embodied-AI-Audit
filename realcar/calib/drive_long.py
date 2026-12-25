#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drive_long.py —— 持续前进 10s（v=0.3 m/s，四电机 PID 闭环），
用于观察四个轮子是否都在同步转 / 万用表量单路 PWM 脚
（M1 正转=GPIO5, M2=GPIO16, M3=GPIO9, M4=GPIO13）。"""
import rclpy, time
from rclpy.node import Node
from geometry_msgs.msg import Twist


class D(Node):
    def __init__(self):
        super().__init__('drive_long')
        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)


rclpy.init()
n = D()
print('等 5 秒准备...', flush=True)
time.sleep(5.0)
print('开始前进 10 秒（四电机 PID），可量 PWM 脚/看轮子！', flush=True)
tw = Twist(); tw.linear.x = 0.3
end = time.time() + 10.0
while time.time() < end:
    n.pub.publish(tw)
    rclpy.spin_once(n, timeout_sec=0.05)
tw.linear.x = 0.0
n.pub.publish(tw)
print('已停止。', flush=True)
n.destroy_node()
rclpy.shutdown()
