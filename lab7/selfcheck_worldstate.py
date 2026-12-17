#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck_worldstate.py —— 干跑链路的世界状态自检（不联网、不调 LLM）。

校验三件事：
  ① waypoints.yaml 的 SHA256 与冻结登记值一致（词表没被改过）；
  ② 从文件读到的词表与内置回退副本一致（两条来源不分叉）；
  ③ 世界状态文本里 8 个 id、中文名、别名、邻接、默认位置全部在场
     ——否则模型看不到「门口」，S1「去门口」就无从落到 W1_door。

用法：python3 selfcheck_worldstate.py
"""

import hashlib
import sys
from pathlib import Path

from tools import (
    ADJACENCY,
    DEFAULT_POSITION,
    NAMED_POINTS,
    WAYPOINT_FILE,
    WAYPOINTS,
    _FALLBACK_ADJACENCY,
    _FALLBACK_DEFAULT,
    _FALLBACK_WAYPOINTS,
    build_world_state,
)

FROZEN_SHA = "9f8788e568a38cb6bfcf617adf6b1d126f1edc8ab107d69f9ca9216d6792307a"

failures = []


def check(desc, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {desc}")
    if not ok:
        failures.append(desc)


# ① 词表文件哈希
if WAYPOINT_FILE.exists():
    digest = hashlib.sha256(WAYPOINT_FILE.read_bytes()).hexdigest()
    check(f"waypoints.yaml SHA256 == 冻结登记值（{digest[:16]}…）", digest == FROZEN_SHA)
else:
    check(f"waypoints.yaml 存在（{WAYPOINT_FILE}）", False)

# ② 文件来源与内置副本一致
f_ids = [w["id"] for w in _FALLBACK_WAYPOINTS]
check("词表 = 8 个航点", len(WAYPOINTS) == 8 and len(f_ids) == 8)
check("文件词表与内置副本 id 一致", NAMED_POINTS == f_ids)
check("邻接 4 对且与内置副本一致", ADJACENCY == _FALLBACK_ADJACENCY)
check("默认位置 = W8_home", DEFAULT_POSITION == _FALLBACK_DEFAULT == "W8_home")

# ③ 世界状态文本可读性：模型必须看得到中文名与别名
text = build_world_state()
for w in WAYPOINTS:
    want = [w["id"], w["name"]] + list(w.get("aliases") or [])
    missing = [t for t in want if t not in text]
    check(f"{w['id']} 的名称/别名进入世界状态（{w['name']}）", not missing)
check("邻接关系进入世界状态", all(f"{a}↔{b}" in text for a, b in ADJACENCY))
check("默认位置进入世界状态", "W8_home" in text and "默认位置" in text)

print("\n自检结果：", "全部通过" if not failures else f"{len(failures)} 项失败")
sys.exit(0 if not failures else 1)
