#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""schema_check.py —— 第7课 Schema 校验器：白名单雏形（两道关卡）。
关卡①：call.name 不在白名单 → 拒绝“编造工具: <name>”
关卡②：jsonschema.validate(arguments) 失败 → 拒绝“参数非法: <原因>”
无任何“修复”分支：缺字段一律拒绝，修复权属于重新规划，不属于校验器。

用法：
  作为模块：from schema_check import schema_check
  自测：    python schema_check.py            # 跑三种坏调用，应全部拒绝"""

import jsonschema

from tools import SCHEMAS, ToolCall


def schema_check(call):
    """校验一次工具调用。返回 (ok: bool, reason: str)。"""
    if call.name not in SCHEMAS:                                   # 关卡①白名单
        return False, f"编造工具: {call.name}"
    try:
        jsonschema.validate(call.arguments, SCHEMAS[call.name]["parameters"])   # 关卡②参数
    except jsonschema.ValidationError as e:
        return False, f"参数非法: {e.message}"
    return True, "OK"


def main():
    """三种坏调用自测：全部应拒绝、理由可读、无修复分支；外加一条合法调用应通过。"""
    bad_calls = [
        ("pick_up(...) 白名单外工具", ToolCall("pick_up", {})),
        ("navigate_to 缺 y", ToolCall("navigate_to", {"x": 1.0})),
        ("navigate_to x 非数字", ToolCall("navigate_to", {"x": "门口附近", "y": 2.0})),
    ]
    good_call = ToolCall("navigate_to", {"x": 1.0, "y": 2.0, "label": "W1_door"})

    all_pass = True
    for desc, call in bad_calls:
        ok, reason = schema_check(call)
        if ok:  # 坏调用本应被拒
            all_pass = False
            print(f"[FAIL] {desc} -> OK（不应通过！）")
        else:
            print(f"[PASS] {desc} -> 拒: {reason}")

    ok, reason = schema_check(good_call)
    if not ok:
        all_pass = False
        print(f"[FAIL] 合法 navigate_to -> 拒: {reason}")
    else:
        print(f"[PASS] 合法 navigate_to -> {reason}")

    print("\n自测结果：", "全部通过" if all_pass else "存在失败")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
