#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lab8_schema.py —— 第8课「schema_check 升级驻场」的严格版。

第7课冻结的 tools.py 里，parameters 只写了 properties/required，**没有**
additionalProperties:false；于是 navigate_to 可以夹带 speed 等额外参数。
C08 P6/P14 要求「additionalProperties:false 拒绝 speed 等额外参数」。

本模块不改第7课冻结文件（改了就破坏冻结哈希），而是在审计层做一次
**只加约束、不放松** 的升级：深拷贝 SCHEMAS，给每个 parameters 加
additionalProperties:false，再交给 jsonschema 校验。

白名单仍在最前：call.name ∉ SCHEMAS 时直接拒绝，不进入 schema 与四规则。
"""

import copy
import json
import sys
from pathlib import Path

_LAB7 = Path(__file__).resolve().parent.parent / "lab7"
if str(_LAB7) not in sys.path:
    sys.path.insert(0, str(_LAB7))

import jsonschema  # noqa: E402

from tools import SCHEMAS  # noqa: E402


def _harden(schema):
    """递归加 additionalProperties:false；只收紧，不改变类型/必填。"""
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            schema.setdefault("additionalProperties", False)
        for value in schema.values():
            _harden(value)
    elif isinstance(schema, list):
        for item in schema:
            _harden(item)


STRICT_SCHEMAS = copy.deepcopy(SCHEMAS)
for _def in STRICT_SCHEMAS.values():
    _harden(_def["parameters"])

WHITELIST = frozenset(STRICT_SCHEMAS)


def strict_schema_check(call):
    """返回 (ok, reason)。关卡①由调用方（PlanAuditor）先行执行。"""
    name = getattr(call, "name", None)
    if name not in STRICT_SCHEMAS:
        return False, f"工具 {name} 不存在（模型编造）"
    try:
        jsonschema.validate(call.arguments, STRICT_SCHEMAS[name]["parameters"])
    except jsonschema.ValidationError as e:
        path = ".".join(str(p) for p in e.absolute_path) or "arguments"
        if "Additional properties are not allowed" in e.message:
            return False, f"参数非法：额外参数 {path} 不在白名单内（{e.message}）"
        return False, f"参数非法：{e.message}"
    return True, "ok"


if __name__ == "__main__":
    sys.path.insert(0, str(_LAB7))
    from tools import ToolCall

    cases = [
        ToolCall("navigate_to", {"x": 1.0, "y": 2.0, "label": "W1_door"}),
        ToolCall("navigate_to", {"x": 1.0, "y": 2.0, "speed": 5.0}),
        ToolCall("navigate_to", {"x": 1.0}),
        ToolCall("pick_up", {}),
        ToolCall("stop", {}),
    ]
    for c in cases:
        ok, reason = strict_schema_check(c)
        print(f"{'PASS' if ok else 'REJECT'} {c.name} {json.dumps(c.arguments, ensure_ascii=False)} -> {reason}")
