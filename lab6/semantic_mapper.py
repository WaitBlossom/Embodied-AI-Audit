#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""semantic_mapper.py —— 第6课语义地图构建节点：把 /detections 的像素框，走完四跳变换链，登记进语义地图。
四跳变换链（像素是方向，不是位置），公式与符号约定见 geo.py（与卷尺抽查共用同一真源）：
  ① 像素 u → 方位角：bearing = atan2(cx - u, fx)      # cx、fx 来自标定
  ② 方向 + 距离带 r → base 系射线点：(r·cos b, r·sin b)
  ③ base → map：gx = x + r·cos(yaw + b)，gy = y + r·sin(yaw + b)
  ④ 登记/合并：同 label 且距离 ≤ merge_radius → 合并（坐标取均值、conf 取最大、刷新 last_seen、n_obs+1）
距离带 r 是教学近似（按 1.0 m 记），不是激光测距；误差分解见 tape_measure.py。
入口门：conf_th 沿用第5课实验5-2 判定的工作阈值（低于门槛的检测不进图）。
过期检测：age = t_now − last_seen，age > τ 则 state=stale。τ 按机动性类别：mobile 30 s ／ handheld 120 s ／ furniture 900 s。
用法（孪生侧无相机、无 tf，用固定位姿；strictly 只写文件、不接实车）：
  python3 semantic_mapper.py --pose-source fixed --fixed-pose 1.0 2.0 0.0 \
      --fx 554.3 --cx 320 --conf-th 0.5 --out semantic_map_v1_组4.json
用法（实车，位姿查 tf map→base_footprint）：
  python3 semantic_mapper.py --pose-source tf --conf-th 0.5 --out semantic_map_v1_组4.json
"""

import argparse
import json
import math
import os
import sys
import time

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CameraInfo
from vision_msgs.msg import Detection2DArray

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geo import DEFAULT_TAU, mobility_of, project, tau_of


class SemanticMapper(Node):
    def __init__(self, a):
        super().__init__("semantic_mapper")
        self.a = a
        self.objects = []                       # [{label,x,y,conf,last_seen,n_obs}]
        self.tau_table = {"mobile": a.tau_mobile, "handheld": a.tau_handheld,
                          "furniture": a.tau_furniture}

        self.fx, self.cx = a.fx, a.cx           # 孪生侧命令行给；实车侧由 /camera_info 覆盖
        if a.pose_source == "tf":
            import tf2_ros
            self.buffer = tf2_ros.Buffer()
            self.listener = tf2_ros.TransformListener(self.buffer, self)
            self.create_subscription(CameraInfo, a.camera_info, self.on_info, 1)

        if a.load and os.path.exists(a.load):
            with open(a.load, encoding="utf-8") as f:
                self.objects = json.load(f).get("objects", [])
            self.get_logger().info(f"载入既有地图 {a.load}：{len(self.objects)} 个目标")

        self.create_subscription(Detection2DArray, a.topic, self.on_dets, 10)
        self.create_timer(a.period, self.flush)     # 定期写盘 + 过期检查
        self.get_logger().info(
            f"conf_th(入口门)={a.conf_th}  r={a.r_assumed}m  merge_radius={a.merge_radius}m  "
            f"pose_source={a.pose_source}")

    def on_info(self, msg):
        self.fx = msg.k[0]
        self.cx = msg.k[2]

    def pose(self):
        """机器人位姿 (x, y, yaw)。tf 模式查 map→base_footprint；fixed 模式用命令行值。"""
        if self.a.pose_source == "fixed":
            return tuple(self.a.fixed_pose)
        try:
            tr = self.buffer.lookup_transform(
                self.a.map_frame, self.a.base_frame, rclpy.time.Time())
            t = tr.transform.translation
            q = tr.transform.rotation
            yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                             1.0 - 2.0 * (q.y * q.y + q.z * q.z))
            return t.x, t.y, yaw
        except Exception as e:                      # tf 还没到，本帧跳过并告警
            self.get_logger().warn(f"tf 查询失败，本帧跳过：{e}", once=True)
            return None

    def on_dets(self, msg):
        p = self.pose()
        if p is None:
            return
        now = time.time()
        for d in msg.detections:
            if not d.results:
                continue
            label = d.results[0].hypothesis.class_id
            conf = float(d.results[0].hypothesis.score)
            if conf < self.a.conf_th:               # 入口门：第5课工作阈值
                continue
            gx, gy = project(d.bbox.center.position.x, self.cx, self.fx, self.a.r_assumed, p)   # ①②③
            self.register(label, gx, gy, conf, now)                                     # ④

    def register(self, label, gx, gy, conf, now):
        """④ 合并规则：同 label 且距离 ≤ merge_radius → 合并；否则新增。"""
        best, best_d = None, self.a.merge_radius
        for o in self.objects:
            if o["label"] != label:
                continue
            d = math.hypot(o["x"] - gx, o["y"] - gy)
            if d <= best_d:
                best, best_d = o, d
        if best is None:
            self.objects.append({"label": label, "x": gx, "y": gy, "conf": conf,
                                 "last_seen": now, "n_obs": 1})
            return
        n = best["n_obs"]                           # 按观测数加权 ＝ 累计均值
        best["x"] = (best["x"] * n + gx) / (n + 1)
        best["y"] = (best["y"] * n + gy) / (n + 1)
        best["conf"] = max(best["conf"], conf)      # conf 取最大
        best["last_seen"] = now                     # 刷新新鲜度
        best["n_obs"] = n + 1

    def snapshot(self):
        """导出快照：5 个必需字段（label,x,y,conf,last_seen）+ n_obs，另附派生的 age_s/state。"""
        now = time.time()
        objs = []
        for o in self.objects:
            age = now - o["last_seen"]
            tau = tau_of(o["label"], self.tau_table)
            objs.append({
                "label": o["label"],
                "x": round(o["x"], 3), "y": round(o["y"], 3),
                "conf": round(o["conf"], 3),
                "last_seen": round(o["last_seen"], 2),
                "n_obs": o["n_obs"],
                "age_s": round(age, 1),                                 # 派生
                "mobility": mobility_of(o["label"]),                    # 派生
                "tau_s": tau,                                           # 派生
                "state": "stale" if age > tau else "fresh",             # 派生
            })
        return {
            "frame_id": self.a.map_frame,
            "stamp": round(now, 2),
            "params": {"conf_th": self.a.conf_th, "r_assumed": self.a.r_assumed,
                       "merge_radius": self.a.merge_radius,
                       "fx": self.fx, "cx": self.cx,
                       "pose_source": self.a.pose_source},
            "objects": objs,
        }

    def flush(self):
        snap = self.snapshot()
        with open(self.a.out, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
        fresh = sum(1 for o in snap["objects"] if o["state"] == "fresh")
        stale = len(snap["objects"]) - fresh
        self.get_logger().info(
            f"写入 {self.a.out}：{len(snap['objects'])} 个目标（fresh {fresh} / stale {stale}）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="/detections")
    ap.add_argument("--out", default="semantic_map_v1.json")
    ap.add_argument("--load", default="", help="载入既有地图继续累加")
    ap.add_argument("--conf-th", type=float, default=0.5, help="入口门＝第5课工作阈值")
    ap.add_argument("--r-assumed", type=float, default=1.0, help="距离带（米，教学近似）")
    ap.add_argument("--merge-radius", type=float, default=1.0, help="合并半径（米）")
    ap.add_argument("--fx", type=float, default=554.3, help="焦距（像素），无 camera_info 时用")
    ap.add_argument("--cx", type=float, default=320.0, help="主点列（像素）")
    ap.add_argument("--camera-info", default="/camera_info")
    ap.add_argument("--pose-source", choices=["tf", "fixed"], default="tf")
    ap.add_argument("--fixed-pose", type=float, nargs=3, default=[0.0, 0.0, 0.0],
                    metavar=("X", "Y", "YAW"), help="孪生侧固定位姿（米、米、弧度）")
    ap.add_argument("--map-frame", default="map")
    ap.add_argument("--base-frame", default="base_footprint")
    ap.add_argument("--tau-mobile", type=float, default=DEFAULT_TAU["mobile"])
    ap.add_argument("--tau-handheld", type=float, default=DEFAULT_TAU["handheld"])
    ap.add_argument("--tau-furniture", type=float, default=DEFAULT_TAU["furniture"])
    ap.add_argument("--period", type=float, default=1.0, help="写盘/过期检查周期（秒）")
    a = ap.parse_args()

    rclpy.init()
    node = SemanticMapper(a)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.flush()
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
