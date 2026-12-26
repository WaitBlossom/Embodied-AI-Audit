#!/usr/bin/env python3
"""Realcar map checks, RViz point calibration and explicit delivery export."""
import argparse
import json
import math
import shutil
import sys
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lab8'))
from costmap import Costmap


def load_map(path):
    path = Path(path).resolve()
    meta = yaml.safe_load(path.read_text())
    if meta.get('negate', 0) != 0 or meta.get('mode', 'trinary') != 'trinary':
        raise ValueError('目前实车工具仅支持 negate=0 的 trinary 地图')
    if abs(float(meta['origin'][2])) > 1e-9:
        raise ValueError('审计器目前仅支持 origin yaw=0')
    cm = Costmap.from_yaml(path)
    if cm.resolution <= 0:
        raise ValueError('resolution 必须为正')
    return cm, meta


def check_point(cm, x, y):
    if not cm.in_bounds(x, y):
        raise ValueError('航点越出地图域')
    col, row = cm.world_to_cell(x, y)
    # Conservative known-free test, also rejects unknown grey 205.
    if cm.pixels[row * cm.width + col] / cm.maxval < 0.96:
        raise ValueError('航点不在确定的自由栅格中')


def validate(data, cm):
    expected = {w['id'] for w in yaml.safe_load((ROOT / 'lab7/waypoints.yaml').read_text())['waypoints']}
    rows = data['waypoints']
    if len(rows) != 8 or {w['id'] for w in rows} != expected:
        raise ValueError('必须包含无重复的 W1–W8 标准 ID')
    for w in rows:
        if not w.get('calibrated'):
            raise ValueError(f"尚未现场标定：{w['id']}")
        pose = w['pose']
        if not all(math.isfinite(float(pose[k])) for k in ('x', 'y', 'yaw')):
            raise ValueError('坐标或朝向非有限数值')
        check_point(cm, pose['x'], pose['y'])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('command', choices=['check-map', 'capture', 'export', 'validate'])
    ap.add_argument('--map', required=True)
    ap.add_argument('--size', type=float, help='要求地图两边均为该长度（米）')
    ap.add_argument('--waypoints', default=str(ROOT / 'realcar/waypoints.yaml'))
    ap.add_argument('--id')
    ap.add_argument('--yaw', type=float, default=0.0, help='现场测量的 map 朝向，弧度')
    ap.add_argument('--out', help='新建交付目录；存在则拒绝覆盖')
    args = ap.parse_args()
    cm, meta = load_map(args.map)
    if args.size is not None and not all(math.isclose(n * cm.resolution, args.size, abs_tol=1e-6) for n in (cm.width, cm.height)):
        raise ValueError(f'地图必须为 {args.size}m × {args.size}m')
    print('map domain:', cm.domain(), 'resolution:', cm.resolution)
    if args.command == 'check-map':
        return
    path = Path(args.waypoints)
    data = yaml.safe_load(path.read_text())
    if args.command == 'capture':
        if args.id not in {w['id'] for w in data['waypoints']} or not math.isfinite(args.yaw):
            ap.error('需要有效 --id 和有限 --yaw')
        import rclpy
        from geometry_msgs.msg import PointStamped
        rclpy.init()
        node = rclpy.create_node('calibrate_waypoint')
        done = False
        def receive(msg):
            nonlocal done
            try:
                if msg.header.frame_id != 'map':
                    raise ValueError('RViz Fixed Frame 必须是 map')
                check_point(cm, msg.point.x, msg.point.y)
                for w in data['waypoints']:
                    if w['id'] == args.id:
                        w.update(pose=dict(x=msg.point.x, y=msg.point.y, yaw=args.yaw), calibrated=True)
                temp = path.with_suffix('.yaml.tmp')
                temp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
                temp.replace(path)
                done = True
            except ValueError as exc:
                node.get_logger().error(str(exc))
        node.create_subscription(PointStamped, '/clicked_point', receive, 10)
        print('在 RViz Publish Point 点击一次；Ctrl+C 取消。')
        try:
            while not done:
                rclpy.spin_once(node, timeout_sec=0.5)
        finally:
            node.destroy_node(); rclpy.shutdown()
        return
    validate(data, cm)
    if args.command == 'validate':
        return
    if not args.out:
        ap.error('export 需要 --out 新目录')
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    src = Path(args.map).resolve()
    image = Path(meta['image'])
    if not image.is_absolute(): image = src.parent / image
    shutil.copy2(image, out / 'map.pgm')
    meta['image'] = 'map.pgm'
    (out / 'map.yaml').write_text(yaml.safe_dump(meta, sort_keys=False))
    (out / 'waypoints.yaml').write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    (out / 'semantic_map.json').write_text(json.dumps({'objects': [], 'note': '无实测物体；命名航点来自独立标定表'}, ensure_ascii=False))
    print('exported:', out.resolve())

if __name__ == '__main__':
    main()
