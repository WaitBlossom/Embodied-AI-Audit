#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从课程 RViz 配置派生第8课孪生录屏配置。

新增：
  - MarkerArray /waypoints_markers：8 个标定点、朝向、邻接线、服务区
  - Path /plan：Nav2 规划路径
调整：
  - 隐藏不存在的 /map_gt 叠加层
  - 俯视视角居中到 5 m × 5 m 地图
用法：
  python3 make_twin_rviz_config.py \
    --base ~/sim_ops/lesson3_mapping.rviz --out twin_visual.rviz
"""
import argparse
from pathlib import Path

import yaml


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(Path.home() / "sim_ops/lesson3_mapping.rviz"))
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "twin_visual.rviz"))
    a = ap.parse_args()

    cfg = yaml.safe_load(Path(a.base).read_text(encoding="utf-8"))
    vm = cfg["Visualization Manager"]
    displays = vm["Displays"]

    for d in displays:
        topic = ((d.get("Topic") or {}).get("Value") or "")
        if topic == "/map":
            d["Name"] = "Map /map (map_gt.yaml)"
            d["Alpha"] = 1.0
        elif topic == "/map_gt":
            d["Enabled"] = False
            d["Name"] = "Map-GT（本栈未发布，已隐藏）"

    names = {d.get("Name") for d in displays}
    if "Twin waypoints" not in names:
        displays.append({
            "Class": "rviz_default_plugins/MarkerArray",
            "Enabled": True,
            "Name": "Twin waypoints",
            "Namespaces": {},
            "Topic": {
                "Depth": 1,
                "Durability Policy": "Transient Local",
                "History Policy": "Keep Last",
                "Reliability Policy": "Reliable",
                "Value": "/waypoints_markers",
            },
            "Value": True,
        })
    if "Nav2 plan" not in names:
        displays.append({
            "Alpha": 1.0,
            "Buffer Length": 1,
            "Class": "rviz_default_plugins/Path",
            "Color": "0; 230; 120",
            "Enabled": True,
            "Head Diameter": 0.3,
            "Head Length": 0.2,
            "Length": 0.3,
            "Line Style": {"Line Width": 0.06, "Value": "Lines"},
            "Name": "Nav2 plan",
            "Normalize Path": True,
            "Offset": {"X": 0, "Y": 0, "Z": 0},
            "Pose Color": "255; 85; 255",
            "Pose Style": "None",
            "Radius": 0.03,
            "Shaft Diameter": 0.1,
            "Shaft Length": 0.1,
            "Topic": {
                "Depth": 5,
                "Durability Policy": "Volatile",
                "Filter size": 10,
                "History Policy": "Keep Last",
                "Reliability Policy": "Reliable",
                "Value": "/plan",
            },
            "Value": True,
        })

    vm["Global Options"]["Background Color"] = "32; 32; 36"
    # Orbit 俯视：Focal Point 是米制坐标，能稳定居中到地图中心 (5,5)
    vm["Views"]["Current"] = {
        "Angle": 0.0,
        "Class": "rviz_default_plugins/TopDownOrtho",
        "Enable Stereo Rendering": {
            "Stereo Eye Separation": 0.06,
            "Stereo Focal Distance": 1.0,
            "Swap Stereo Eyes": False,
            "Value": False,
        },
        "Invert Z Axis": False,
        "Name": "Current View",
        "Near Clip Distance": 0.01,
        "Scale": 55,
        "Target Frame": "<Fixed Frame>",
        "Value": "TopDownOrtho (rviz_default_plugins)",
        "X": 5.0,
        "Y": 5.0,
    }

    Path(a.out).write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
        encoding="utf-8")
    print(f"写入 {a.out}")


if __name__ == "__main__":
    main()
