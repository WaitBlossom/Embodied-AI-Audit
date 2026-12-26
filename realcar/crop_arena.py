"""Rotate a trinary SLAM map into the 2 m arena frame (origin at bottom left)."""
import argparse
import math
from pathlib import Path

import numpy as np
import yaml
from PIL import Image


def crop(grid, origin, resolution, center, angle):
    """angle is the arena +X direction in SLAM, counterclockwise in degrees."""
    if origin[2] != 0 or not np.isfinite([*origin, resolution, *center, angle]).all():
        raise ValueError("Expected finite coordinates and zero input yaw")
    if not 0.01 <= resolution <= 0.05 or not np.isin(grid, [0, 205, 254, 255]).all():
        raise ValueError("Expected a 1–5 cm trinary map")
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    # Sample each 5 cm cell on a 5 x 5 grid. PGM rows run downward.
    row, col = np.indices((200, 200))
    x, y = (col + .5) / 100 - 1, 1 - (row + .5) / 100
    u = np.floor((center[0] + c*x - s*y - origin[0]) / resolution).astype(int)
    v = len(grid) - 1 - np.floor((center[1] + s*x + c*y - origin[1]) / resolution).astype(int)
    inside = (u >= 0) & (u < grid.shape[1]) & (v >= 0) & (v < len(grid))
    samples = np.full(u.shape, 205, dtype=np.uint8)
    samples[inside] = grid[v[inside], u[inside]]
    # Occupied takes precedence. Require a majority of free samples for free.
    cells = samples.reshape(40, 5, 40, 5)
    result = np.where((cells >= 254).sum(axis=(1, 3)) > 12, 254, 205)
    result[(cells == 0).any(axis=(1, 3))] = 0
    return result.astype(np.uint8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--map', type=Path, required=True, help='input YAML')
    parser.add_argument('--out', type=Path, required=True, help='new output YAML')
    parser.add_argument('--center', type=float, nargs=2, required=True)
    parser.add_argument('--angle', type=float, required=True, help='arena +X in SLAM (deg CCW)')
    args = parser.parse_args()
    meta = yaml.safe_load(args.map.read_text())
    if meta['mode'] != 'trinary' or meta['negate'] != 0:
        parser.error('Expected non-negated trinary map')
    pgm = args.out.with_suffix('.pgm')
    if args.out.suffix != '.yaml' or pgm.exists() or args.out.exists():
        parser.error('Choose an unused .yaml/.pgm pair')
    grid = np.array(Image.open(args.map.parent / meta['image']).convert('L'))
    out = crop(grid, meta['origin'], meta['resolution'], args.center, args.angle)
    if not (out == 254).any():
        parser.error('No free cells in crop')
    args.out.parent.mkdir(exist_ok=True, parents=True)
    Image.fromarray(out).save(pgm)
    meta.update(image=pgm.name, resolution=0.05, origin=[0.0, 0.0, 0.0])
    args.out.write_text(yaml.safe_dump(meta, sort_keys=False, default_flow_style=None))


if __name__ == '__main__':
    main()
