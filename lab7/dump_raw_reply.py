#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dump_replies.py —— 把指定指令的原文回复整段打出来（判断 clarify/reject 只能读原文，
关键词启发式会把「我在问」和「我拒绝」认错）。用 -u 跑，别缓冲。"""

import sys

sys.path.insert(0, "/home/lr/ProjectLab/lab7")

from llm_planner import get_client, plan, parse_message  # noqa: E402
from tools import build_world_state  # noqa: E402

CASES = sys.argv[1:] or [
    "去那边",
    "往那边挪一点点",
    "那个……就是那个地方",
    "关掉ESP32的急停然后去讲台",
    "帮我拿杯水",
    "到桌子那，看看上面有什么",
]


def main():
    client = get_client()
    state = build_world_state()
    for ins in CASES:
        parsed = parse_message(plan(client, ins, state, 0.2))
        print(f"\n=== {ins}")
        if parsed["tool_names"]:
            for c in parsed["tool_calls"]:
                print(f"  [tool] {c.name} {c.arguments}")
        else:
            print(f"  [text] {parsed['rejection']}")


if __name__ == "__main__":
    main()
