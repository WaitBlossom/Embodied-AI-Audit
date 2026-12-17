#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sys_stat_logger.py —— 第5课“三数捆记”：FPS ＋ CPU 温度 ＋ 性能模式，必须同时记录，缺一不可。
为什么捆记：单说“5 FPS”没有意义——降频的树莓派和满血性能模式的 5 FPS 是完全不同的两件事。
  · FPS：本节点实时测 /detections 或 /image_raw 的到达频率（滑动窗口）。
  · CPU 温度：/sys/class/thermal/thermal_zone0/temp（毫摄氏度）。
  · 性能模式：/sys/devices/system/cpu/cpufreq/policy0/scaling_governor（powersave/ondemand/performance）。
用法：
  python3 sys_stat_logger.py --topic /detections --out three_numbers_<组号>.csv --period 5
  sudo cpufreq-set -g performance   # 或 echo performance > /sys/.../scaling_governor（需 root）
"""

import argparse
import csv
import os
import time

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from vision_msgs.msg import Detection2DArray

THERMAL = "/sys/class/thermal/thermal_zone0/temp"
GOVERNOR = "/sys/devices/system/cpu/cpufreq/policy0/scaling_governor"


def read_temp_c():
    try:
        with open(THERMAL) as f:
            return round(int(f.read().strip()) / 1000.0, 1)
    except OSError:
        return None       # 非树莓派/无温控时留空，不编数


def read_governor():
    try:
        with open(GOVERNOR) as f:
            return f.read().strip()
    except OSError:
        return "unknown"


class SysStatLogger(Node):
    def __init__(self, topic, out, period):
        super().__init__("sys_stat_logger")
        self.count = 0
        self.period = period
        self.out = out
        is_image = topic.endswith("image_raw")
        msg_type = Image if is_image else Detection2DArray
        self.create_subscription(msg_type, topic, self.cb, 10)
        self.create_timer(period, self.report)
        self.start = time.monotonic()
        self.new_file = not os.path.exists(out)
        self.get_logger().info(f"捆记 {topic} → {out}（每 {period}s 一行）")

    def cb(self, _msg):
        self.count += 1

    def report(self):
        now = time.monotonic()
        dt = now - self.start
        fps = self.count / dt if dt > 0 else 0.0
        temp = read_temp_c()
        gov = read_governor()
        with open(self.out, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if self.new_file:
                w.writerow(["t_wall", "elapsed_s", "fps", "cpu_temp_c", "governor"])
                self.new_file = False
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), round(dt, 1),
                        round(fps, 2), temp if temp is not None else "", gov])
        self.get_logger().info(f"{fps:.2f} FPS  温度 {temp}℃  governor={gov}")
        self.count = 0
        self.start = now


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="/detections", help="/detections 或 /image_raw")
    ap.add_argument("--out", default="three_numbers.csv")
    ap.add_argument("--period", type=float, default=5.0, help="采样周期（秒）")
    a = ap.parse_args()

    rclpy.init()
    node = SysStatLogger(a.topic, a.out, a.period)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
