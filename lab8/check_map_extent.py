import yaml
from pathlib import Path

y = Path("/home/lr/sim_ops/map_gt.yaml")
meta = yaml.safe_load(y.read_text())
raw = (y.parent / meta["image"]).read_bytes()

# P5 header: P5 <w> <h> <max>\n
parts = raw.split(b"\n", 3)
# skip possible comments
idx = 0
tokens = []
i = 0
while len(tokens) < 4:
    while i < len(raw) and raw[i:i+1].isspace():
        i += 1
    if raw[i:i+1] == b"#":
        while raw[i:i+1] not in (b"\n", b"\r"):
            i += 1
        continue
    s = i
    while i < len(raw) and not raw[i:i+1].isspace():
        i += 1
    tokens.append(raw[s:i])
i += 1
w, h = int(tokens[1]), int(tokens[2])
data = raw[i:i+w*h]
res = meta["resolution"]
ox, oy = meta["origin"][0], meta["origin"][1]

free = [(x, y) for y in range(h) for x in range(w) if data[y*w+x] >= 65]
occ = [(x, y) for y in range(h) for x in range(w) if data[y*w+x] < 65]
print("size", w, h, "res", res, "origin", ox, oy)
print("free cells", len(free), "non-free", len(occ))
print("free bbox px", min(p[0] for p in free), max(p[0] for p in free),
      min(p[1] for p in free), max(p[1] for p in free))
print("free bbox m", ox + min(p[0] for p in free)*res,
      ox + max(p[0] for p in free)*res,
      oy + min(p[1] for p in free)*res,
      oy + max(p[1] for p in free)*res)
print("corners", [data[v] for v in (0, w-1, (h-1)*w, h*w-1)])
