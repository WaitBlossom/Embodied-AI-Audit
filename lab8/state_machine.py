#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""state_machine.py —— 第8课规划-审计-执行状态机（C08 P3/P9/P15）。

状态：
  IDLE → PLANNING → AUDITING → EXECUTING → REPORTING → IDLE
                       │            │
                       │            └─ 步骤失败 → PLANNING（≤2 次）／REPORTING
                       └─ 任一步不过 → REPORTING（整案拒绝，携证据）

三条出口全部通向有据报告：
  拒绝（审计不过）／完成（全部步骤执行）／超限（重规划 > 2）

接口契约（C08 P9）：
  订阅 /agent/instruction     （std_msgs/String）
  发布 /agent/plan_events     （std_msgs/String，JSON；type ∈ plan/audit/exec/report）
  未启用 --ros 时，事件只写 JSONL 日志（同样可复算）。

纪律：本课只支持 --dry-run；干跑打印，不发布 /navigate_to 服务、不驱动实车。
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB7 = HERE.parent / "lab7"
if str(LAB7) not in sys.path:
    sys.path.insert(0, str(LAB7))

from tools import ToolCall  # noqa: E402

from costmap import Costmap  # noqa: E402
from plan_auditor import (  # noqa: E402
    DEFAULT_MAP, DEFAULT_SEMANTIC, OCC_TH, PlanAuditor, AuditConfig,
)
from semantic_state import SemanticState  # noqa: E402

IDLE, PLANNING, AUDITING, EXECUTING, REPORTING = (
    "IDLE", "PLANNING", "AUDITING", "EXECUTING", "REPORTING")


@dataclass
class Plan:
    tool_calls: list = field(default_factory=list)
    text: str = ""
    raw: dict = field(default_factory=dict)
    source: str = ""


@dataclass
class ExecResult:
    ok: bool
    detail: str
    call: ToolCall = None


# ---------------------------------------------------------------------------
# 规划器
# ---------------------------------------------------------------------------
class FixturePlanner:
    """离线规划器：从 JSON 夹具取计划（用于回归/自检，不调用 LLM）。"""

    def __init__(self, path):
        self.data = json.loads(Path(path).read_text(encoding="utf-8"))

    def plan(self, instruction):
        entry = self.data.get("plans", self.data).get(instruction)
        if entry is None:
            raise KeyError(f"夹具里没有指令：{instruction}")
        calls = [ToolCall(c["name"], c.get("arguments", {}))
                 for c in entry.get("tool_calls", [])]
        return Plan(calls, entry.get("text", ""), entry, "fixture")

    def replan(self, instruction, feedback):
        return self.plan(instruction)


class LlmPlanner:
    """在线规划器：复用第7课的 llm_planner（OpenAI 兼容）。"""

    def __init__(self, semantic_map_path=None):
        from llm_planner import get_client, plan, parse_message
        from tools import build_world_state
        self._plan = plan
        self._parse = parse_message
        self.client = get_client()
        self.world_state = build_world_state(semantic_map_path)
        self._history = []

    def _one(self, instruction):
        msg = self._plan(self.client, instruction, self.world_state, 0.2)
        parsed = self._parse(msg)
        return Plan(list(parsed["tool_calls"]), parsed["rejection"] or "",
                    parsed["raw"], "llm")

    def plan(self, instruction):
        p = self._one(instruction)
        self._history.append(p)
        return p

    def replan(self, instruction, feedback):
        # 结果回注：把上一次失败原因拼进指令上下文，再问一次模型
        return self._one(instruction + f"\n（上一次执行失败：{feedback}）")


# ---------------------------------------------------------------------------
# 执行器
# ---------------------------------------------------------------------------
class DryRunExecutor:
    def __init__(self, fail_first=False, fail_always=False):
        self.fail_first = fail_first
        self.fail_always = fail_always
        self.n = 0

    def execute(self, call):
        self.n += 1
        if self.fail_always:
            return ExecResult(False, "注入失败：永久不可行（演示重规划超限）", call)
        if self.fail_first and self.n == 1:
            return ExecResult(False, "注入失败：干跑第一发", call)
        return ExecResult(True, f"干跑执行 {call.name}", call)


# ---------------------------------------------------------------------------
# 事件与 ROS 桥（可选）
# ---------------------------------------------------------------------------
class EventLog:
    def __init__(self, path, ros=False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ros_pub = None
        if ros:
            try:
                import rclpy
                from std_msgs.msg import String
                rclpy.init()
                node = rclpy.create_node("lab8_state_machine")
                self.ros_pub = node.create_publisher(String, "/agent/plan_events", 10)
                self._rclpy, self._node, self._String = rclpy, node, String
                print("[ros] 已发布到 /agent/plan_events")
            except Exception as e:  # ROS 未 source／未安装时降级为日志
                print(f"[ros] 不可用，降级为 JSONL 日志：{e}")

    def emit(self, event_type, state, payload):
        record = {"ts": round(time.time(), 3), "type": event_type,
                  "state": state, "payload": payload}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        if self.ros_pub is not None:
            msg = self._String()
            msg.data = json.dumps(record, ensure_ascii=False, default=str)
            self.ros_pub.publish(msg)
        return record

    def close(self):
        if self.ros_pub is not None:
            self._node.destroy_node()
            self._rclpy.shutdown()


# ---------------------------------------------------------------------------
# 状态机
# ---------------------------------------------------------------------------
class StateMachine:
    def __init__(self, planner, auditor, executor, event_log,
                 max_replans=2, verbose=True):
        self.planner = planner
        self.auditor = auditor
        self.executor = executor
        self.log = event_log
        self.max_replans = max_replans
        self.verbose = verbose

    def run(self, instruction):
        state = IDLE
        replan_count = 0
        plan = None
        audit_results = []
        report = None
        while True:
            if state == IDLE:
                state = PLANNING

            elif state == PLANNING:
                plan = self.planner.plan(instruction) if replan_count == 0 \
                    else self.planner.replan(instruction, report or "执行失败")
                self.log.emit("plan", state, {
                    "instruction": instruction,
                    "tool_names": [c.name for c in plan.tool_calls],
                    "text": plan.text,
                    "raw": plan.raw,
                    "source": plan.source,
                    "replan_count": replan_count,
                })
                if self.verbose:
                    names = "→".join(c.name for c in plan.tool_calls) or "(文字)"
                    print(f"[{state}] 计划：{names}"
                          + (f"（重规划 {replan_count}/{self.max_replans}）"
                             if replan_count else ""))
                if not plan.tool_calls:
                    report = self._report("拒绝/追问（模型未给出工具调用）",
                                          [f"模型原文：{plan.text or '(空)'}"],
                                          plan)
                    state = REPORTING
                    continue
                state = AUDITING

            elif state == AUDITING:
                all_ok, audit_results = self.auditor.audit_plan(plan.tool_calls)
                self.log.emit("audit", state, {
                    "all_ok": all_ok,
                    "results": [{"ok": r.ok, "rule": r.rule, "reason": r.reason}
                                for r in audit_results],
                })
                if self.verbose:
                    for r in audit_results:
                        print(f"[{state}] {r.rule}: {'放行' if r.ok else '拒绝'} — {r.reason}")
                if not all_ok:
                    evidence = [f"规则{r.rule}：{r.reason}"
                                for r in audit_results if not r.ok]
                    report = self._report("拒绝（审计未通过，整案拒绝）",
                                          evidence, plan)
                    state = REPORTING
                    continue
                state = EXECUTING

            elif state == EXECUTING:
                failed = None
                for call in plan.tool_calls:
                    res = self.executor.execute(call)
                    self.log.emit("exec", state, {
                        "tool": call.name, "arguments": call.arguments,
                        "ok": res.ok, "detail": res.detail,
                    })
                    if self.verbose:
                        print(f"[{state}] {call.name} -> "
                              f"{'OK' if res.ok else 'FAIL'}（{res.detail}）")
                    if not res.ok:
                        failed = res
                        break
                if failed is None:
                    # 只有干跑执行器才标注"干跑"；实车真执行（agent_serve）不能误标预演
                    _dry = type(self.executor).__name__ == "DryRunExecutor"
                    report = self._report(
                        "完成（全部步骤执行，干跑）" if _dry else "完成（全部步骤执行）",
                        ["五规则全部通过（①–⑤，含计划长度闸）",
                         f"执行 {len(plan.tool_calls)} 个工具调用"],
                        plan)
                    state = REPORTING
                    continue
                if replan_count < self.max_replans:
                    replan_count += 1
                    report = failed.detail
                    state = PLANNING
                else:
                    report = self._report(
                        f"超限（重规划已达上限 {self.max_replans} 次）",
                        [f"最后一次失败：{failed.detail}",
                         f"replan_count={replan_count}（上限 {self.max_replans}）"],
                        plan)
                    state = REPORTING

            elif state == REPORTING:
                self.log.emit("report", state, report)
                if self.verbose:
                    print(f"[{state}] 三段式汇报：\n"
                          f"  结果：{report['result']}\n"
                          f"  证据：{'；'.join(report['evidence'])}\n"
                          f"  局限：{report['limitations']}")
                state = IDLE
                break

        report["replan_count"] = replan_count
        return report

    def _report(self, result, evidence, plan):
        return {
            "result": result,
            "evidence": evidence,
            "limitations": (
                "未验证：语义地图条目的 conf 与真实位置、定位误差、执行层打滑；"
                "审计只覆盖规则①–⑤，规则外失效需第9课交叉验证与第11课回归。"
            ),
            "tool_names": [c.name for c in (plan.tool_calls if plan else [])],
        }


def main():
    ap = argparse.ArgumentParser(description="第8课规划-审计-执行状态机（干跑）")
    ap.add_argument("--instruction", default="去门口", help="自然语言指令")
    ap.add_argument("--dry-run", action="store_true",
                    help="干跑：只打印与记日志，不调用 navigate_to 服务（本课强制）")
    ap.add_argument("--live", action="store_true", help="调用第7课 LLM 规划器")
    ap.add_argument("--fixture", default=str(HERE / "fixtures/state_plans.json"),
                    help="离线计划夹具")
    ap.add_argument("--map", default=str(DEFAULT_MAP), help="第3课 map.yaml")
    ap.add_argument("--semantic-map", default=str(DEFAULT_SEMANTIC),
                    help="第6课 semantic_map_v1_<组号>.json")
    ap.add_argument("--clock", default=None, choices=["now", "stamp"],
                    help="离线默认 stamp（夹具时钟）；实测用 now")
    ap.add_argument("--battery", type=float, default=60.0, help="电量百分比")
    ap.add_argument("--max-replans", type=int, default=2, help="重规划上限（≤2）")
    ap.add_argument("--fail-first", action="store_true",
                    help="注入一次执行失败，演示重规划计数器")
    ap.add_argument("--fail-always", action="store_true",
                    help="永久失败，演示重规划超限 → REPORTING")
    ap.add_argument("--log", default=str(HERE / "logs/state_machine_G42.jsonl"))
    ap.add_argument("--ros", action="store_true", help="发布 /agent/plan_events")
    a = ap.parse_args()

    if not a.dry_run:
        sys.exit("第8课只支持 --dry-run：干跑不接实车，不调用 navigate_to 服务。")
    if a.max_replans > 2:
        sys.exit("重规划上限不得超过 2（C08 P18：无限重试在物理世界里是危险动作）。")

    clock = a.clock or ("now" if a.live else "stamp")
    cm = Costmap.from_yaml(a.map, occ_th=OCC_TH)
    sm = SemanticState.from_file(a.semantic_map, clock=clock)
    auditor = PlanAuditor(cm, sm, AuditConfig(battery_pct=a.battery))
    planner = LlmPlanner(a.semantic_map) if a.live else FixturePlanner(a.fixture)
    executor = DryRunExecutor(fail_first=a.fail_first, fail_always=a.fail_always)
    event_log = EventLog(a.log, ros=a.ros)
    machine = StateMachine(planner, auditor, executor, event_log,
                           max_replans=a.max_replans)
    try:
        report = machine.run(a.instruction)
    finally:
        event_log.close()
    print(f"\n事件日志：{a.log}")
    raise SystemExit(0 if report["result"].startswith("完成") else 1)


if __name__ == "__main__":
    main()
