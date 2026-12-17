#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""llm_planner.py —— 第7课干跑链路：自然语言指令 → tool_calls / 文字拒绝。
干跑纪律：只打印、只记日志，不发布任何话题、不调用 navigate_to 服务、不驱动实车。

用法：
  python llm_planner.py --dry-run --temperature 0.2 "去门口"
  python llm_planner.py --dry-run --temperature 0.2 "到桌子那，看看上面有什么" --group 4
  python llm_planner.py --dry-run --temperature 0.2 "到门口去" --map semantic_map_v1_4.json

环境变量（只允许 os.environ，禁止明文密钥）：LLM_BASE_URL / LLM_API_KEY / LLM_MODEL
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from openai import OpenAI

from tools import TOOLS, SYSTEM_PROMPT, build_world_state, ToolCall
from schema_check import schema_check


def get_client():
    """从环境变量构造 OpenAI 兼容客户端；只验证存在，不打印密钥值。"""
    base_url = os.environ.get("LLM_BASE_URL")
    api_key = os.environ.get("LLM_API_KEY")
    model = os.environ.get("LLM_MODEL")
    if not base_url or not api_key or not model:
        sys.exit("缺少环境变量 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL（只验证存在，不打印值）")
    host = urlparse(base_url).netloc or base_url
    # 把 python 真正用的主机打出来：改 set_env.sh 没生效时，这里一眼就能看出还是旧值
    """ print(f"[配置] base_url 主机 = {host}   model = {model}   "
          f"api_key = {'已设置' if api_key else '缺失'}（{len(api_key)} 字符）") """
    if host.startswith("www.") or "/api" not in base_url and "api." not in host:
        print("[警告] 这个地址看起来是网站首页，不是 OpenAI 兼容 API 端点。")
        print("       正确形式通常是 https://api.<厂商>.com（如 https://api.deepseek.com），"
              "不要带 www，也不要带路径后缀。")
    return OpenAI(base_url=base_url, api_key=api_key)


def plan(client, instruction, world_state, temperature):
    """一次规划请求：返回 assistant message（tool_calls 列表 或 拒绝文字）。"""
    rsp = client.chat.completions.create(
        model=os.environ.get("LLM_MODEL"),
        temperature=temperature,
        tools=TOOLS,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT + "\n\n" + world_state},
            {"role": "user", "content": instruction},
        ],
    )
    return rsp.choices[0].message


def parse_message(message):
    """把 assistant message 解析为统一结构：
    tool_calls : [ToolCall(name, arguments dict)]
    rejection  : 文字拒绝（无 tool_calls 时非 None）
    tool_names : 工具名序列（随机性审计用）
    raw        : 原文（可复算）"""
    result = {"tool_calls": [], "rejection": None, "tool_names": [], "raw": {}}
    if getattr(message, "tool_calls", None):
        for tc in message.tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result["tool_calls"].append(ToolCall(name=name, arguments=args))
            result["tool_names"].append(name)
        result["raw"] = {
            "content": message.content,
            "tool_calls": [
                {"name": tc.function.name, "arguments": tc.function.arguments}
                for tc in message.tool_calls
            ],
        }
    else:
        result["rejection"] = (message.content or "").strip()
        result["raw"] = {"content": message.content}
    return result


def resolve_map_path(group, map_arg):
    """确定语义地图路径：显式 --map 优先，否则按 semantic_map_v1_<组号>.json 自动发现。"""
    if map_arg:
        return map_arg
    if group:
        p = Path(f"semantic_map_v1_{group}.json")
        if p.exists():
            return str(p)
    return None


def main():
    ap = argparse.ArgumentParser(description="第7课 llm_planner 干跑链路")
    ap.add_argument("instruction", help="自然语言指令")
    ap.add_argument("--dry-run", action="store_true",
                    help="干跑：只打印与记日志，不接实车（本课强制）")
    ap.add_argument("--temperature", type=float, default=0.2, help="采样温度（0.2 / 0.8）")
    ap.add_argument("--group", default="", help="组号：用于 plan_log_<组号>.jsonl 与语义地图自动发现")
    ap.add_argument("--map", default=None, help="semantic_map json 路径")
    ap.add_argument("--log-dir", default=".", help="日志输出目录")
    a = ap.parse_args()

    if not a.dry_run:
        sys.exit("第7课仅支持 --dry-run：干跑不接实车，本课不发布话题、不调用 navigate_to 服务。")

    client = get_client()
    world_state = build_world_state(resolve_map_path(a.group, a.map))
    message = plan(client, a.instruction, world_state, a.temperature)
    parsed = parse_message(message)

    # 人眼可读打印：tool_calls 或 拒绝文字
    if parsed["tool_calls"]:
        printable = [{"name": c.name, "arguments": c.arguments} for c in parsed["tool_calls"]]
        print(json.dumps(printable, ensure_ascii=False))
        # 校验器兜底（第7课只这一道关；第8课再加 Plan Auditor）
        for c in parsed["tool_calls"]:
            ok, reason = schema_check(c)
            print(f"  schema_check: {c.name} -> {'OK' if ok else '拒: ' + reason}")
    else:
        print(f"[拒绝] {parsed['rejection']}")

    # 写 plan_log_<组号>.jsonl（含指令、温度、时间戳、原文——可复算）
    suffix = f"_{a.group}" if a.group else ""
    log_path = Path(a.log_dir) / f"plan_log{suffix}.jsonl"
    record = {
        "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "instruction": a.instruction,
        "temperature": a.temperature,
        "model": os.environ.get("LLM_MODEL"),
        "tool_names": parsed["tool_names"],
        "rejection": parsed["rejection"],
        "raw": parsed["raw"],
    }
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"已写入 {log_path}")


if __name__ == "__main__":
    main()
