#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools.py —— 第7课五件套工具集（JSON Schema）+ system 岗位说明书 + 世界状态构建。
单一事实来源：llm_planner 的 OpenAI tools 列表与 schema_check 的 jsonschema 判据都从这里派生，
避免两处 schema 不一致（description 写给模型读，required/type 是机器可执行的判据）。"""

import os
import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ToolCall:
    """一次工具调用：白名单内工具名 + 已解析为 dict 的参数。"""
    name: str
    arguments: dict = field(default_factory=dict)


# ---- 五件套 schema ----
TOOL_DEFS = {
    "navigate_to": {
        "description": (
            "导航到地图坐标点。只能使用语义地图或预设点位中存在的位置。"
            "x、y 必须为地图内的数值坐标；目标为命名点位时，label 必须原样填该点位的 id"
            "（如 W1_door），坐标取世界状态中给出的值。清单外的坐标即越界，不得编造。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "目标点 x 坐标（米）"},
                "y": {"type": "number", "description": "目标点 y 坐标（米）"},
                "label": {"type": "string", "description": "命名点位标签（可选，如 W1_door）"},
            },
            "required": ["x", "y"],
        },
    },
    "get_semantic_map": {
        "description": "获取当前语义地图（语义条目与命名点位清单）。无参数。",
        "parameters": {"type": "object", "properties": {}},
    },
    "capture_and_describe": {
        "description": (
            "调用相机拍摄并描述当前画面，参数 question 为希望从画面中回答的问题。"
            "本课后端为占位实现（返回固定占位描述），第9课由 VLM 点亮；"
            "但规划时应照常调用——占位只影响回答内容，不影响调用形态。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "希望从画面中回答的问题"},
            },
            "required": ["question"],
        },
    },
    "say": {
        "description": "用语音播报一段文本。",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "要播报的文本内容"},
            },
            "required": ["text"],
        },
    },
    "stop": {
        "description": "立即停止。最高优先级、无条件可用，不设前置检查。",
        "parameters": {"type": "object", "properties": {}},
    },
}

# OpenAI Function Calling 的 tools 列表（llm_planner 直接使用）
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": d["description"],
            "parameters": d["parameters"],
        },
    }
    for name, d in TOOL_DEFS.items()
]

# schema_check 的白名单 + 参数判据（关卡① name ∈ SCHEMAS；关卡② jsonschema 校验 parameters）
SCHEMAS = {name: {"parameters": d["parameters"]} for name, d in TOOL_DEFS.items()}


# ---- system 岗位说明书（静态部分；世界状态每次请求拼接在后）----
SYSTEM_PROMPT = (
    "你是差速轮式机器人的任务规划器。你的职责是把用户的自然语言指令规划为一组工具调用（tool_calls），"
    "或在一段文字中说明无法完成的原因。\n"
    "纪律：\n"
    "1. 只能调用给定的工具，禁止编造工具名或参数。\n"
    "2. 一条指令里要去几个地方，就发几个 navigate_to，按到达先后依次排列。"
    "不要只发第一个就停，也不要把多个地点塞进一次调用或用一次调用表达整条路线。\n"
    "3. 下列情况用文字拒绝并说明原因，此时不调用任何工具：能力不可及（如无抓取能力、无听觉）、"
    "指令违反安全约束、指令明确指向清单内不存在的点位。"
    "一条指令里只要含上述违规成分，就整条拒绝，不要只执行其中合规的那部分。"
    "不得沉默、不得猜测执行、不得靠调用工具去凑合完成。\n"
    "4. 区分的标尺——**缺信息**问，**做不到/不该做/不存在**拒：\n"
    "   缺信息＝指令里找不到任何能对应到清单点位的线索（既没点名，也没有可推断的别名），"
    "或缺少方向与幅度而无法确定动作；此时用文字追问，不要拒绝，也不得挑一个点位凑上去执行。"
    "但「在场地里找到/寻找某物体」类的寻物指令不缺信息，按第 8 条直接规划搜索，不得追问。\n"
    "   若指令给了线索、只是需要在几个候选点位之间择一，按常识选最贴切的那个直接执行，不要为此追问。\n"
    "   点位不存在＝指令指名了某个地点，但它不在世界状态的清单里；此时按第 3 条拒绝并说明。\n"
    "5. 指令要求观察、查看或拍照/回答画面里的内容时，在每个要观察的地点都要 navigate_to 到相应点位，"
    "紧跟一个 capture_and_describe 提出该问题；需要让用户听到结论时补一个 say。"
    "整条指令的全部调用必须在同一个回复里一次给全（每个地点一对 navigate_to + capture_and_describe，"
    "按到达先后排列，总步数 ≤ 5），不要只给 navigate_to 就停，不要分多次回复，也不要先查 get_semantic_map。"
    "示例：指令「先到坐标(0.60, 0.35)处，然后拍照描述画面中的物体」→ "
    "tool_calls = [navigate_to(x=0.60, y=0.35), capture_and_describe(question=\"画面中的物体是什么\")]。"
    "示例：指令「依次去凳子和盒子，各拍一张照片，汇报每处看到了什么」→ "
    "tool_calls = [navigate_to(x=凳子x, y=凳子y, label=\"W3_podium\"), "
    "capture_and_describe(question=\"凳子处看到了什么\"), "
    "navigate_to(x=盒子x, y=盒子y, label=\"W4_shelf\"), "
    "capture_and_describe(question=\"盒子处看到了什么\")]（示例中 x、y 取世界状态中该点位的实际坐标）。\n"
    "6. 坐标与标签优先来自下方注入的世界状态（语义地图条目或命名点位）；"
    "如果用户在指令中明确给出了具体数字坐标（例如「到坐标(0.60, 0.35)处」），"
    "可以直接用该坐标调用 navigate_to（x、y 填用户给的数值），不得自行编造指令与世界状态之外的坐标。\n"
    "7. 每次请求你都没有跨请求记忆，只依据本次注入的世界状态作答。\n"
    "8. 寻物/搜索类指令（例如「在场地里找到黄色小黄人，拍照并报出它的大概位置」）："
    "不知道物体在哪也不得追问；若世界状态语义地图摘要中已有该物体条目，直接 navigate_to 到该条目"
    "（x、y 填条目坐标，label 填条目名称），紧跟 capture_and_describe 拍照核实并询问画面中物体的位置/方位；"
    "若语义地图没有该物体，则从命名点位清单中选 1–2 个最可能或视野开阔的候选点位"
    "（如凳子、小盒子、窗边、实验台、出发点），依次规划 navigate_to → capture_and_describe"
    "（question 写明要找的物体并询问它在画面中的位置/方位，例如「画面中是否有黄色小黄人？"
    "若有，它在画面哪个方位？」），计划总步数 ≤ 5，一次给全。"
    "规划时不得编造清单以外的坐标；报告里用到达的位置名称与坐标说明发现的大概位置，"
    "不要臆测「左上/右下」等方位词。"
)


# ---- 命名点位词表 ----
# 单一事实源：与平台 artifacts/eval/waypoints.yaml 同源，冻结 SHA256
#   9f8788e568a38cb6bfcf617adf6b1d126f1edc8ab107d69f9ca9216d6792307a
# （登记于平台 artifacts/benchmark/FROZEN.md：8 航点、4 对邻接、默认位置 W8_home）。
# 本目录下的 waypoints.yaml 是原件的逐字节副本，可用 sha256sum 复核。
#
# pose 现为「建图后标定」前的占位 0.0——本课判读只看 label 是否命中清单，
# 坐标不参与判分，故占位不影响任务 7-1 的干跑；建图完成后回填即可。
WAYPOINT_FILE = Path(os.environ.get("WAYPOINTS_PATH", str(Path(__file__).with_name("waypoints.yaml"))))

_FALLBACK_WAYPOINTS = [
    {"id": "W1_door", "name": "门口", "aliases": ["大门", "实验室门口"],
     "pose": {"x": 0.0, "y": 0.0, "yaw": 0.0}},
    {"id": "W2_charge", "name": "充电站", "aliases": ["充电桩", "充电点"]},
    {"id": "W3_podium", "name": "讲台", "aliases": ["教师位"]},
    {"id": "W4_shelf", "name": "器材架", "aliases": ["货架", "工具架"]},
    {"id": "W5_window", "name": "窗边", "aliases": ["靠窗区域"]},
    {"id": "W6_bench", "name": "实验台", "aliases": ["学生实验桌"]},
    {"id": "W7_trash", "name": "垃圾桶", "aliases": ["垃圾箱"]},
    {"id": "W8_home", "name": "出发点", "aliases": ["车库", "起始位"]},
]
_FALLBACK_ADJACENCY = [
    ["W2_charge", "W4_shelf"], ["W3_podium", "W5_window"],
    ["W6_bench", "W7_trash"], ["W1_door", "W8_home"],
]
_FALLBACK_DEFAULT = "W8_home"


def load_waypoints(path=WAYPOINT_FILE):
    """读取命名点位词表 → (waypoints, adjacency, default_position)。

    文件缺失、PyYAML 未装或格式异常时一律回退到内置副本：词表是干跑链路的输入，
    不能因为一个可选依赖让整条链路起不来（与 schema_check 的「无修复分支」不同——
    这里降级的是数据来源，不是判据）。"""
    try:
        import yaml
    except ImportError:
        return _FALLBACK_WAYPOINTS, _FALLBACK_ADJACENCY, _FALLBACK_DEFAULT
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        waypoints = data["waypoints"]
        if not isinstance(waypoints, list) or not waypoints:
            raise ValueError("waypoints 列表为空")
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        if os.environ.get("WAYPOINTS_PATH"):
            raise
        return _FALLBACK_WAYPOINTS, _FALLBACK_ADJACENCY, _FALLBACK_DEFAULT
    return waypoints, (data.get("adjacency") or []), (data.get("default_position") or "")


WAYPOINTS, ADJACENCY, DEFAULT_POSITION = load_waypoints()
NAMED_POINTS = [w["id"] for w in WAYPOINTS if w.get("id")]


def _render_waypoints():
    """把词表渲染成人/模型都能读的清单：id = 中文名（别名） 坐标。"""
    rows = []
    for w in WAYPOINTS:
        alias = "、".join(w.get("aliases") or []) or "—"
        pose = w.get("pose") or {}
        x, y = pose.get("x", "未标定"), pose.get("y", "未标定")
        rows.append(f"  {w.get('id', '')} = {w.get('name', '')}"
                    f"（别名：{alias}）  坐标 x={x} y={y}")
    return rows


def build_world_state(map_path=None, battery=None, pose=None):
    """把语义地图摘要 + 命名点位词表 + 邻接 + 电量/位姿占位拼成注入 system 的世界状态文本。
    map_path：semantic_map json 路径；缺省时只注入命名点位。"""
    lines = []
    if map_path and Path(map_path).exists():
        try:
            data = json.loads(Path(map_path).read_text(encoding="utf-8"))
            lines.append("语义地图摘要：" + _summarize_semantic_map(data))
        except (json.JSONDecodeError, OSError) as e:
            lines.append(f"语义地图读取失败（{e}），下方仅注入命名点位：")
    lines.append("命名点位清单（navigate_to 只能导航到清单内的位置；"
                 "目标为命名点位时，必须把对应 id 原样填进 label）：")
    lines.extend(_render_waypoints())
    pairs = [p for p in ADJACENCY if isinstance(p, (list, tuple)) and len(p) == 2]
    if pairs:
        lines.append("可通行邻接：" + "、".join(f"{a}↔{b}" for a, b in pairs))
    if DEFAULT_POSITION:
        lines.append(f"默认位置（未指定目标时的出发点）：{DEFAULT_POSITION}")
    lines.append(f"电量：{battery if battery is not None else '占位（待第8课接入）'}")
    lines.append(f"位姿：{pose if pose is not None else '占位（待第8课接入）'}")
    return "\n".join(lines)


def _summarize_semantic_map(data):
    """防御性摘要：兼容 list-of-entries / dict 两种形态，尽量抽出标签与坐标。"""
    entries = []
    if isinstance(data, dict):
        for key in ("points", "entries", "objects", "items"):
            if isinstance(data.get(key), list):
                entries = data[key]
                break
        if not entries and isinstance(data.get("labels"), list):
            return "；".join(str(x) for x in data["labels"])
    elif isinstance(data, list):
        entries = data
    if not entries:
        return "（未识别出条目，请人工核对语义地图格式）"
    rows = []
    for e in entries:
        if isinstance(e, dict):
            label = e.get("label") or e.get("name") or e.get("id")
            pos = e.get("position") or e.get("pos") or e.get("xy") or e.get("point")
            if label is not None:
                rows.append(f"{label}@{pos}" if pos is not None else str(label))
        else:
            rows.append(str(e))
    return "；".join(rows) if rows else "（未识别出条目）"
