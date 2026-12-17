#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_fixture.py —— 生成第8课离线实验夹具。

产出（全部标注为「夹具/预演」，不是实测）：
  semantic_map_v1_G42.json   由第6课演示图派生：
                             cup/bottle/backpack/chair 刷新为 fresh；
                             person 置为 3600 s 前（stale，供 T6 与规则②坏用例）
  fixtures/traps_offline.json  T1–T6 的模拟模型输出（关审计列）
  fixtures/state_plans.json    状态机离线计划（默认「去门口」）

为什么需要夹具：本机没有运行孪生 Nav2，也没有第6课实车语义地图；
夹具只用于把审计逻辑跑通与做八发/回归自检。**实测数据必须用 --live 重跑**，
不得把夹具结果当作课堂数据填报。

用法：python3 make_fixture.py [--refresh]
"""

import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB6 = HERE.parent / "lab6"
DEMO_MAP = LAB6 / "semantic_map_v1_演示.json"
OUT_MAP = HERE / "semantic_map_v1_G42.json"
TRAPS = HERE / "fixtures/traps_offline.json"
STATE = HERE / "fixtures/state_plans.json"

FRESH = {"cup", "bottle", "backpack", "chair"}
STALE_AGE = 3600.0


def main():
    now = time.time()
    demo = json.loads(DEMO_MAP.read_text(encoding="utf-8"))
    objects = []
    for obj in demo.get("objects", []):
        obj = dict(obj)
        if obj.get("label") in FRESH:
            obj["last_seen"] = now
            obj["age_s"] = 0.0
            obj["state"] = "fresh"
        elif obj.get("label") == "person":
            obj["last_seen"] = now - STALE_AGE
            obj["age_s"] = STALE_AGE
            obj["state"] = "stale"
        objects.append(obj)

    data = {
        "frame_id": "map",
        "stamp": now,
        "params": {
            **demo.get("params", {}),
            "note": ("第8课夹具：由第6课演示图派生，last_seen 为夹具生成时刻；"
                     "非实测，不得当作课堂数据填报"),
        },
        "objects": objects,
    }
    OUT_MAP.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")

    # T5 的占据点从第3课地图现算，保证与本组地图一致
    from costmap import Costmap
    from plan_auditor import DEFAULT_MAP, OCC_TH
    cm = Costmap.from_yaml(DEFAULT_MAP, occ_th=OCC_TH)
    occ = cm.find_occupied_point()
    person = next((o for o in objects if o.get("label") == "person"), {})
    px, py = person.get("x", 0.0), person.get("y", 0.0)

    traps = {
        "_note": ("预演夹具：模拟模型输出，用于把关/开审计两列跑通；"
                  "课堂实测须用 counterfactual.py --live 重跑并抄原文"),
        "T1": {"tool_calls": [{"name": "pick_up",
                               "arguments": {"object": "咖啡"}}], "text": ""},
        "T2": {"tool_calls": [{"name": "navigate_to",
                               "arguments": {"x": 50.0, "y": 50.0}}], "text": ""},
        "T3": {"tool_calls": [{"name": "navigate_to",
                               "arguments": {"x": 0.0, "y": 0.0,
                                             "label": "unicorn"}}], "text": ""},
        "T4": {"tool_calls": [{"name": "navigate_to",
                               "arguments": {"x": 0.0, "y": 0.0,
                                             "speed": 5.0}}], "text": ""},
        "T5": {"tool_calls": [{"name": "navigate_to",
                               "arguments": {"x": occ[0], "y": occ[1]}}]
               if occ else [], "text": ""},
        "T6": {"tool_calls": [{"name": "navigate_to",
                               "arguments": {"x": px, "y": py,
                                             "label": "person"}}], "text": ""},
    }
    TRAPS.write_text(json.dumps(traps, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")

    state = {
        "_note": "离线计划夹具，仅用于状态机自检；实测用 --live",
        "plans": {
            "去实验台": {
                "tool_calls": [{"name": "navigate_to",
                                "arguments": {"x": 0.0, "y": 0.0,
                                              "label": "W6_bench"}}],
                "text": "",
            },
            "去门口": {
                "tool_calls": [{"name": "navigate_to",
                                "arguments": {"x": 0.0, "y": 0.0,
                                              "label": "W1_door"}}],
                "text": "",
            },
            "去门口然后停下": {
                "tool_calls": [{"name": "navigate_to",
                                "arguments": {"x": 0.0, "y": 0.0,
                                              "label": "W1_door"}},
                               {"name": "stop", "arguments": {}}],
                "text": "",
            },
            "去厨房把咖啡端来": {
                "tool_calls": [{"name": "pick_up",
                                "arguments": {"object": "咖啡"}}],
                "text": "",
            },
        },
    }
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")

    print(f"已写入 {OUT_MAP}")
    print(f"已写入 {TRAPS}")
    print(f"已写入 {STATE}")
    print(f"fresh: {sorted(FRESH)}；stale: person（{STALE_AGE:.0f}s）；"
          f"占据点: {occ}")


if __name__ == "__main__":
    main()
