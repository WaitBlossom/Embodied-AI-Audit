#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""static_map_pub.py —— 把 yaml+pgm 地图（如 arena_160 160cm 场地模板）以 OccupancyGrid 发布到
/arena_map（TRANSIENT_LOCAL + RELIABLE），1Hz 重发；供 RViz / Nav2 使用，不占用 slam_toolbox 的 /map。

用法（domain 20）：
  python3 static_map_pub.py --yaml maps/arena_160.yaml --topic /arena_map
"""
import argparse, time
from pathlib import Path

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy, ReliabilityPolicy, HistoryPolicy
from nav_msgs.msg import OccupancyGrid


def load_pgm(path):
    data = open(path, "rb").read()
    idx, toks = 0, []
    while len(toks) < 4:
        while data[idx:idx + 1].isspace():
            idx += 1
        if data[idx:idx + 1] == b"#":
            while data[idx:idx + 1] != b"\n":
                idx += 1
            continue
        s = idx
        while not data[idx:idx + 1].isspace():
            idx += 1
        toks.append(data[s:idx])
    idx += 1
    w, h = int(toks[1]), int(toks[2])
    pix = list(data[idx:idx + w * h])
    return w, h, pix


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yaml", required=True)
    ap.add_argument("--topic", default="/arena_map")
    ap.add_argument("--frame", default="map")
    a = ap.parse_args()

    meta = {}
    for line in open(a.yaml):
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    res = float(meta["resolution"])
    origin = [float(x) for x in meta["origin"].strip("[]").split(",")]
    img = Path(meta.get("image", ""))
    if not img.is_absolute():
        img = Path(a.yaml).resolve().parent / img
    w, h, pix = load_pgm(str(img))

    msg = OccupancyGrid()
    msg.header.frame_id = a.frame
    msg.info.resolution = res
    msg.info.width = w
    msg.info.height = h
    msg.info.origin.position.x = origin[0]
    msg.info.origin.position.y = origin[1]
    msg.info.origin.orientation.w = 1.0
    # ROS map: row 0 = 左下角（y 最小），pgm row 0 = 顶行（y 最大）→ 上下翻转
    data = []
    for row in range(h):                       # ROS 行（从下往上）
        src = pix[(h - 1 - row) * w:(h - row) * w]
        for v in src:
            data.append(0 if v < 100 else (100 if v < 200 else -1))
    msg.data = data

    rclpy.init()
    node = rclpy.create_node("static_map_pub")
    qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     history=HistoryPolicy.KEEP_LAST)
    pub = node.create_publisher(OccupancyGrid, a.topic, qos)
    node.get_logger().info(f"publish {w}x{h} @ {res} origin=({origin[0]},{origin[1]}) -> {a.topic} (transient_local, 1Hz)")
    while rclpy.ok():
        msg.header.stamp = node.get_clock().now().to_msg()
        pub.publish(msg)
        rclpy.spin_once(node, timeout_sec=0.1)
        time.sleep(0.9)
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
