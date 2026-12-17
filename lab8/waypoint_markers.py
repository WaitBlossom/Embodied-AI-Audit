#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""waypoint_markers.py —— 把 waypoints_twin.yaml 画成 RViz 叠加标注。

为什么不做一张“新地图”：
  Nav2 与审计用的是 map_gt.yaml 的真实占据栅格；换一张示意图会让
  已标定的 8 个点和实际可通行区域对不上。这里只在真实地图上叠加：
    - 每个点位一个彩色圆点 + 半透明服务区
    - 点位 ID（默认只写 W1_door…，避免中文字体缺字）
    - 朝向箭头（yaw）
    - adjacency 邻接线
    - 地图边界框
发布话题：/waypoints_markers（MarkerArray，Transient Local，晚开 RViz 也能收到）。

用法：
  source /opt/ros/humble/setup.bash
  python3 waypoint_markers.py --waypoints waypoints_twin.yaml
"""
import argparse
import math
from pathlib import Path

import rclpy
import yaml
from geometry_msgs.msg import Point
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import ColorRGBA
from visualization_msgs.msg import Marker, MarkerArray

PALETTE = [
    (0.20, 0.62, 1.00),   # 蓝
    (0.25, 0.85, 0.40),   # 绿
    (0.75, 0.45, 1.00),   # 紫
    (1.00, 0.55, 0.15),   # 橙
    (0.15, 0.90, 0.95),   # 青
    (1.00, 0.30, 0.55),   # 玫红
    (0.95, 0.85, 0.20),   # 黄
    (0.85, 0.85, 0.85),   # 白
]


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--waypoints", default="waypoints_twin.yaml")
    ap.add_argument("--map", default="/home/lr/sim_ops/map_gt.yaml")
    ap.add_argument("--frame", default="map")
    ap.add_argument("--rate", type=float, default=1.0, help="re-publish Hz")
    ap.add_argument("--label-mode", default="id",
                    choices=["id", "name", "both"],
                    help="id 最稳；name 需要 RViz 字体含中文字形")
    ap.add_argument("--no-zones", action="store_true")
    ap.add_argument("--no-boundary", action="store_true")
    return ap.parse_args()


def load_waypoints(path):
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("waypoints"), list):
        raise SystemExit(f"{path} 缺少 waypoints 列表")
    pts = []
    for w in data["waypoints"]:
        wid = w.get("id")
        pose = w.get("pose") or {}
        if not wid or "x" not in pose or "y" not in pose:
            raise SystemExit(f"{path} 的 {wid or '?'} 缺少 id/pose.x/pose.y")
        pts.append({
            "id": wid,
            "name": w.get("name") or wid,
            "x": float(pose["x"]),
            "y": float(pose["y"]),
            "yaw": float(pose.get("yaw", 0.0)),
        })
    adjacency = data.get("adjacency") or []
    return pts, adjacency


def pgm_size(path):
    """读 PGM P5 头，返回 (width, height)；解析失败返回 None。"""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None
    tokens, i = [], 0
    while len(tokens) < 4 and i < len(raw):
        while i < len(raw) and raw[i:i + 1].isspace():
            i += 1
        if raw[i:i + 1] == b"#":
            while i < len(raw) and raw[i:i + 1] not in (b"\n", b"\r"):
                i += 1
            continue
        start = i
        while i < len(raw) and not raw[i:i + 1].isspace():
            i += 1
        tokens.append(raw[start:i])
    if len(tokens) < 4 or tokens[0] != b"P5":
        return None
    try:
        return int(tokens[1]), int(tokens[2])
    except ValueError:
        return None


def map_bounds(map_yaml):
    """返回 (xmin, ymin, xmax, ymax) 或 None。"""
    try:
        meta = yaml.safe_load(Path(map_yaml).read_text(encoding="utf-8"))
        image = (Path(map_yaml).parent / meta["image"]).resolve()
        size = pgm_size(image)
        if size is None:
            return None
        res = float(meta["resolution"])
        ox, oy = float(meta["origin"][0]), float(meta["origin"][1])
        return ox, oy, ox + size[0] * res, oy + size[1] * res
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        return None


def color(r, g, b, a=1.0):
    return ColorRGBA(r=float(r), g=float(g), b=float(b), a=float(a))


def point(x, y, z):
    p = Point()
    p.x, p.y, p.z = float(x), float(y), float(z)
    return p


def make_marker(ns, mid, mtype, frame, stamp):
    m = Marker()
    m.header.frame_id = frame
    m.header.stamp = stamp
    m.ns = ns
    m.id = mid
    m.type = mtype
    m.action = Marker.ADD
    m.pose.orientation.w = 1.0
    m.lifetime = Duration(seconds=0).to_msg()
    return m


def build_markers(pts, adjacency, args, stamp):
    out = MarkerArray()
    ids = {p["id"]: p for p in pts}

    if not args.no_boundary:
        b = map_bounds(args.map)
        if b is not None:
            xmin, ymin, xmax, ymax = b
            m = make_marker("map", 1, Marker.LINE_STRIP, args.frame, stamp)
            m.scale.x = 0.02
            m.color = color(0.75, 0.75, 0.75, 0.55)
            m.points = [point(xmin, ymin, 0.01), point(xmax, ymin, 0.01),
                        point(xmax, ymax, 0.01), point(xmin, ymax, 0.01),
                        point(xmin, ymin, 0.01)]
            out.markers.append(m)

    # 邻接线
    m = make_marker("adjacency", 1, Marker.LINE_LIST, args.frame, stamp)
    m.scale.x = 0.035
    m.color = color(0.70, 0.70, 0.70, 0.75)
    used = False
    for a, b in adjacency:
        if a in ids and b in ids:
            m.points += [point(ids[a]["x"], ids[a]["y"], 0.04),
                         point(ids[b]["x"], ids[b]["y"], 0.04)]
            used = True
    if used:
        out.markers.append(m)

    for i, p in enumerate(pts):
        rgb = PALETTE[i % len(PALETTE)]

        if not args.no_zones:
            z = make_marker("zones", 100 + i, Marker.CYLINDER, args.frame, stamp)
            z.pose.position = point(p["x"], p["y"], 0.006)
            z.scale.x = z.scale.y = 1.25
            z.scale.z = 0.012
            z.color = color(*rgb, 0.13)
            out.markers.append(z)

        s = make_marker("points", 200 + i, Marker.SPHERE, args.frame, stamp)
        s.pose.position = point(p["x"], p["y"], 0.10)
        s.scale.x = s.scale.y = s.scale.z = 0.26
        s.color = color(*rgb, 1.0)
        out.markers.append(s)

        # 朝向箭头：ARROW 从点位沿 +X 伸出，再按 yaw 旋转
        a = make_marker("yaw", 300 + i, Marker.ARROW, args.frame, stamp)
        a.pose.position = point(p["x"], p["y"], 0.14)
        a.pose.orientation.z = math.sin(p["yaw"] / 2.0)
        a.pose.orientation.w = math.cos(p["yaw"] / 2.0)
        a.scale.x = 0.42
        a.scale.y = 0.055
        a.scale.z = 0.055
        a.color = color(*rgb, 0.95)
        out.markers.append(a)

        if args.label_mode == "id":
            text = p["id"]
        elif args.label_mode == "name":
            text = p["name"]
        else:
            text = f"{p['id']}\n{p['name']}"
        t = make_marker("labels", 400 + i, Marker.TEXT_VIEW_FACING,
                        args.frame, stamp)
        t.pose.position = point(p["x"], p["y"], 0.62)
        t.scale.z = 0.42
        t.color = color(1.0, 1.0, 1.0, 1.0)
        t.text = text
        out.markers.append(t)

    return out


class WaypointMarkerNode(Node):
    def __init__(self, pts, adjacency, args):
        super().__init__("lab8_waypoint_markers")
        self.pts = pts
        self.adjacency = adjacency
        self.args = args
        qos = QoSProfile(
            depth=1,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
            reliability=ReliabilityPolicy.RELIABLE,
        )
        self.pub = self.create_publisher(MarkerArray, "/waypoints_markers", qos)
        self.timer = self.create_timer(1.0 / max(args.rate, 0.1), self.publish)
        self.publish()

    def publish(self):
        stamp = self.get_clock().now().to_msg()
        self.pub.publish(build_markers(
            self.pts, self.adjacency, self.args, stamp))


def main():
    args = parse_args()
    pts, adjacency = load_waypoints(args.waypoints)
    rclpy.init()
    node = WaypointMarkerNode(pts, adjacency, args)
    node.get_logger().info(
        f"发布 {len(pts)} 个点位到 /waypoints_markers（frame={args.frame}）")
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
