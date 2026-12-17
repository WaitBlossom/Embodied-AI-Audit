#!/usr/bin/env python3
"""enc_watch.py — 实时显示 4 路编码器增量（借用 /imu 未用字段，见 main.c:533-538）

真正的 /imu 字段含义：
  linear_acceleration.x = ENC_L1 左前 H1 GPIO6/7
  linear_acceleration.y = ENC_L2 左后 H2 GPIO47/48
  angular_velocity.x    = ENC_R1 右前 H3 GPIO11/12
  angular_velocity.y    = ENC_R2 右后 H4 GPIO1/2
每帧 = 20ms 窗口增量。

用法：python3 enc_watch.py [秒数]
"""
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Imu

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0

# ⚠️ /imu 是 BEST_EFFORT 发布的（main.c:614 rclc_publisher_init_best_effort），
#    默认 RELIABLE 订阅收不到任何消息，只会打印 incompatible QoS。
QOS = QoSProfile(depth=50, history=HistoryPolicy.KEEP_LAST,
                 reliability=ReliabilityPolicy.BEST_EFFORT)


class Watch(Node):
    def __init__(self):
        super().__init__('enc_watch')
        self.create_subscription(Imu, '/imu', self.cb, QOS)
        self.t0 = time.time()
        self.n = 0

    def cb(self, m):
        self.n += 1
        l1 = m.linear_acceleration.x
        l2 = m.linear_acceleration.y
        r1 = m.angular_velocity.x
        r2 = m.angular_velocity.y
        t = time.time() - self.t0
        tag = ''
        if abs(l1) > 3:
            tag += ' <== 左前L1在动'
        if abs(l2) > 3:
            tag += ' <== 左后L2在动'
        if abs(r1) > 3:
            tag += ' <== 右前R1在动'
        if abs(r2) > 3:
            tag += ' <== 右后R2在动'
        # 只在有动作或每 1s 打一行，避免刷屏
        if tag or self.n % 50 == 0:
            print(f"[{t:6.2f}s] L1={l1:7.1f} L2={l2:7.1f} R1={r1:7.1f} R2={r2:7.1f}{tag}",
                  flush=True)
        if t > DUR:
            raise SystemExit


def main():
    rclpy.init()
    n = Watch()
    try:
        rclpy.spin(n)
    except SystemExit:
        pass
    finally:
        n.destroy_node()
        rclpy.shutdown()
    print(f"\n[enc_watch] 共收到 {n.n} 帧（{DUR}s，期望约 {DUR*32:.0f} 帧）")


if __name__ == '__main__':
    main()
