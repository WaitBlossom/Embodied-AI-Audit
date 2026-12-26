"""Rebuild this arena from stationary LaserScan samples and the uncropped SLAM prior."""
import argparse
from pathlib import Path
import numpy as np
import yaml
from PIL import Image


def rebuild(data, prior, meta):
    poses = data['poses']
    x, y, yaw = np.median(poses, axis=0)
    ranges = data['ranges'].astype(float)
    angles = data['angles']
    if (len(ranges) < 40 or np.unique(data['times']).size != len(ranges)
            or np.max(np.ptp(poses, axis=0)) > .005
            or np.max(np.ptp(data['odom'], axis=0)) > .005
            or not np.allclose(angles, angles[0])):
        raise ValueError('Need distinct stationary scans with stable TF and beam layout')
    start, step = angles[0]
    if step <= 0 or not np.isclose(step*(ranges.shape[1]-1), 2*np.pi):
        raise ValueError('Expected a full sweep including duplicate end bearing')
    # Reserve the last 15 sweeps for evaluation.
    train = ranges[:-15, :-1]
    med = np.zeros(train.shape[1])
    for i, column in enumerate(train.T):
        valid = column[(column >= .12) & (column < 12)]
        if len(valid) >= .4*len(column):
            value = np.median(valid)
            if np.mean(abs(valid-value) <= .02) >= .8:
                med[i] = value
    if np.count_nonzero(med) < 100:
        raise ValueError('Insufficient stable beams')

    row, col = np.indices((100, 100))
    X, Y = (col+.5)*.02, 2-(row+.5)*.02
    # Same frame estimate as crop_arena, without the 5 cm max pooling.
    c, s = np.cos(np.deg2rad(85)), np.sin(np.deg2rad(85))
    ox, oy, theta = meta['origin']
    if theta != 0 or meta['negate'] != 0:
        raise ValueError('Unsupported prior')
    u = np.floor((.06+c*(X-1)-s*(Y-1)-ox)/meta['resolution']).astype(int)
    v = len(prior)-1-np.floor((-2.09+s*(X-1)+c*(Y-1)-oy)/meta['resolution']).astype(int)
    out = np.full(X.shape, 205, np.uint8)
    inside = (u >= 0) & (u < prior.shape[1]) & (v >= 0) & (v < len(prior))
    out[inside] = prior[v[inside], u[inside]]

    beam = np.rint((np.arctan2(Y-y, X-x)-yaw-start)/step).astype(int) % len(med)
    depth = med[beam]
    distance = np.hypot(X-x, Y-y)
    out[distance < depth-.01] = 254
    # Near the visible surface, keep its shadow unknown, not a second black rim.
    shadow = (depth > 0) & (distance >= depth-.01) & (distance < depth+.10)
    for offset in range(-3, 4):
        nearby = med[(beam+offset) % len(med)]
        shadow |= (out == 0) & (nearby > 0) & (distance > nearby) & (distance < nearby+.35)
    out[shadow] = 205
    angle = yaw + start + np.arange(len(med))*step
    px, py = x+med*np.cos(angle), y+med*np.sin(angle)
    hit = (med > 0) & (px >= 0) & (px < 2) & (py >= 0) & (py < 2)
    out[99-(py[hit]/.02).astype(int), (px[hit]/.02).astype(int)] = 0
    # Connect only adjacent returns on the same surface, never across a missing beam.
    for i in np.flatnonzero(hit & np.roll(hit, 1)):
        if np.hypot(px[i]-px[i-1], py[i]-py[i-1]) < .045:
            xx = np.linspace(px[i-1], px[i], 6)
            yy = np.linspace(py[i-1], py[i], 6)
            out[99-(yy/.02).astype(int), (xx/.02).astype(int)] = 0
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('prior', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    pgm = args.output.with_suffix('.pgm')
    if args.output.suffix != '.yaml' or args.output.exists() or pgm.exists():
        parser.error('Supply an unused output YAML/PGM pair')
    meta = yaml.safe_load(args.prior.read_text())
    prior = np.array(Image.open(args.prior.parent / meta['image']))
    out = rebuild(np.load(args.capture), prior, meta)
    Image.fromarray(out).save(pgm)
    meta.update(image=pgm.name, resolution=.02, origin=[0., 0., 0.], free_thresh=.19)
    args.output.write_text(yaml.safe_dump(meta, default_flow_style=None, sort_keys=False))
