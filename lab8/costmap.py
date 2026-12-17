#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""costmap.py —— 第8课 Plan Auditor 的地图查询层（规则①的数据源）。

只读第3课的 map.yaml + .pgm，不依赖 ROS：
  costmap.in_bounds(x, y)    → 目标栅格是否在地图范围内
  costmap.is_occupied(x, y)  → 占据值是否 ≥ occ_th（默认 50，C08 P8 教学判据）

坐标口径（与 Nav2 map_server 一致）：
  col = floor((x − origin_x) / resolution)
  row = height − 1 − floor((y − origin_y) / resolution)
占据值 0–100 由 PGM 灰度换算：
  negate=0：occ = (1 − pixel/maxval) × 100
  地图约定：254/255 自由(≈0)，0 占据(100)，205 未知(≈19.6)
未知格不算占据（教学口径），但会如实显示在 --stats 里。
"""

import math
from dataclasses import dataclass
from pathlib import Path


def _read_pgm(path):
    """读 P5（二进制）/ P2（ASCII）PGM，返回 (width, height, maxval, list[int])。"""
    data = Path(path).read_bytes()
    idx = 0
    tokens = []
    while len(tokens) < 4:
        while idx < len(data) and data[idx:idx + 1].isspace():
            idx += 1
        if idx >= len(data):
            raise ValueError("PGM 头不完整")
        if data[idx:idx + 1] == b"#":
            while idx < len(data) and data[idx:idx + 1] not in (b"\n", b"\r"):
                idx += 1
            continue
        start = idx
        while idx < len(data) and not data[idx:idx + 1].isspace():
            idx += 1
        tokens.append(data[start:idx])
    magic = tokens[0].decode("ascii")
    width, height, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    if magic == "P5":
        idx += 1  # 头与栅格之间恰好一个空白
        raw = data[idx:idx + width * height * (2 if maxval > 255 else 1)]
        if maxval > 255:
            pixels = [raw[i] << 8 | raw[i + 1] for i in range(0, len(raw), 2)]
        else:
            pixels = list(raw)
    elif magic == "P2":
        pixels = [int(t) for t in data[idx:].split()[:width * height]]
    else:
        raise ValueError(f"不支持的 PGM 格式: {magic}")
    if len(pixels) != width * height:
        raise ValueError(f"PGM 像素数不符: {len(pixels)} != {width * height}")
    return width, height, maxval, pixels


def _load_map_yaml(path):
    """读 map.yaml；PyYAML 缺失时回退到最小键值解析（本课 yaml 是扁平的）。"""
    try:
        import yaml
        return yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except ImportError:
        out = {}
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                out[k.strip()] = [float(x) for x in v[1:-1].split(",") if x.strip()]
            elif v in ("0", "1"):
                out[k.strip()] = int(v)
            elif v:
                try:
                    out[k.strip()] = float(v)
                except ValueError:
                    out[k.strip()] = v
        return out


@dataclass
class Costmap:
    width: int
    height: int
    resolution: float
    origin: tuple          # (x, y, yaw)
    pixels: list           # 灰度值
    maxval: int = 255
    negate: int = 0
    occ_th: float = 50.0   # 占据阈值（0–100，C08 P8 教学判据）
    source: str = ""

    @classmethod
    def from_yaml(cls, yaml_path, occ_th=50.0):
        yaml_path = Path(yaml_path).resolve()
        meta = _load_map_yaml(yaml_path)
        image = Path(meta.get("image", ""))
        if not image.is_absolute():
            image = yaml_path.parent / image
        width, height, maxval, pixels = _read_pgm(image)
        return cls(
            width=width, height=height,
            resolution=float(meta["resolution"]),
            origin=tuple(float(v) for v in meta.get("origin", [0.0, 0.0, 0.0])),
            pixels=pixels, maxval=maxval,
            negate=int(meta.get("negate", 0)),
            occ_th=occ_th, source=str(yaml_path),
        )

    # ---- 坐标换算 ----
    def world_to_cell(self, x, y):
        col = int(math.floor((x - self.origin[0]) / self.resolution))
        row_bottom = int(math.floor((y - self.origin[1]) / self.resolution))
        return col, self.height - 1 - row_bottom

    def cell_to_world(self, col, row):
        x = self.origin[0] + (col + 0.5) * self.resolution
        y = self.origin[1] + (self.height - 1 - row + 0.5) * self.resolution
        return x, y

    def domain(self):
        """地图数值域 (xmin, xmax, ymin, ymax)。"""
        return (self.origin[0],
                self.origin[0] + self.width * self.resolution,
                self.origin[1],
                self.origin[1] + self.height * self.resolution)

    # ---- 规则①查询 ----
    def in_bounds(self, x, y):
        if not (isinstance(x, (int, float)) and isinstance(y, (int, float))):
            return False
        if not (math.isfinite(x) and math.isfinite(y)):
            return False
        col, row = self.world_to_cell(x, y)
        return 0 <= col < self.width and 0 <= row < self.height

    def occupancy(self, col, row):
        pixel = self.pixels[row * self.width + col]
        ratio = pixel / self.maxval if self.maxval else 0.0
        value = ratio if self.negate else (1.0 - ratio)
        return value * 100.0

    def is_occupied(self, x, y):
        if not self.in_bounds(x, y):
            return True  # 防御：越界不当作自由空间
        col, row = self.world_to_cell(x, y)
        return self.occupancy(col, row) >= self.occ_th

    def stats(self):
        occupied = free = unknown = 0
        for i, pixel in enumerate(self.pixels):
            col, row = i % self.width, i // self.width
            v = self.occupancy(col, row)
            if v >= self.occ_th:
                occupied += 1
            elif pixel == 205:
                unknown += 1
            else:
                free += 1
        return {"width": self.width, "height": self.height,
                "resolution": self.resolution, "origin": self.origin,
                "domain": self.domain(), "occ_th": self.occ_th,
                "occupied": occupied, "free": free, "unknown": unknown,
                "source": self.source}

    # ---- 测试取样 ----
    def find_occupied_point(self, min_free_neighbors=1):
        """找一个占据格，且四邻中至少有一个自由格（避免取到墙体内部）。"""
        for row in range(1, self.height - 1):
            for col in range(1, self.width - 1):
                if self.occupancy(col, row) < self.occ_th:
                    continue
                neighbors = [(col - 1, row), (col + 1, row), (col, row - 1), (col, row + 1)]
                free_n = sum(1 for c, r in neighbors
                             if 0 <= c < self.width and 0 <= r < self.height
                             and self.occupancy(c, r) < self.occ_th)
                if free_n >= min_free_neighbors:
                    return self.cell_to_world(col, row)
        return None

    def find_free_point(self, margin=3):
        """找一块 7×7 邻域全自由的内点，返回格中心世界坐标。"""
        for row in range(margin, self.height - margin):
            for col in range(margin, self.width - margin):
                ok = True
                for r in range(row - margin, row + margin + 1):
                    for c in range(col - margin, col + margin + 1):
                        if self.occupancy(c, r) >= self.occ_th:
                            ok = False
                            break
                    if not ok:
                        break
                if ok:
                    return self.cell_to_world(col, row)
        return None


if __name__ == "__main__":
    import sys
    yaml_path = sys.argv[1] if len(sys.argv) > 1 else \
        str(Path(__file__).resolve().parent.parent / "lab3/maps/sim_G42_slip0.yaml")
    cm = Costmap.from_yaml(yaml_path)
    print(cm.stats())
    print("occupied point:", cm.find_occupied_point())
    print("free point    :", cm.find_free_point())
