#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""first_voyage.py —— 第9课全栈首航：规划 → 审计 → 导航 → 拍照 → 三件套汇报。

链路（C09 P19）：
  plan()（第7课）→ audit（第8课）→ navigate_to（第4课；默认干跑）
  → capture_and_describe（本课 VLM）→ 三件套汇报（原图/VLM/YOLO/一致性）

纪律：
  - 默认 **干跑**：不调用 /navigate_to、不驱动底盘；只有显式 --execute 才真执行；
  - 本机无相机时用 --image 指定图片；没有 VLM 密钥时用 --mock-answer 验证链路；
  - 审计拒绝 → 不执行、不拍照，报告写拒绝理由；
  - 事件写 logs/first_voyage_G42.jsonl，字段 type ∈ plan/audit/exec/report，
    与第8课 /agent/plan_events 契约同名；--ros 时同时发布。

用法：
  # 离线干跑（推荐先跑这个）
  python3 first_voyage.py --image 预演/fixtures_images/01.jpg \
      --mock-answer "画面中未见人。依据：讲台区域为空。"

  # 孪生真执行（需 Nav2 + /navigate_to 在线）
  python3 first_voyage.py --execute --ros --image images/inbox/01.jpg \
      --instruction "去讲台看看有没有人" --service-name /navigate_to_twin

  # 在线规划（需第7课 LLM_* 环境变量）
  python3 first_voyage.py --live --image images/inbox/01.jpg
"""

import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB7 = HERE.parent / "lab7"
LAB8 = HERE.parent / "lab8"
for _p in (str(LAB7), str(LAB8)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools import NAMED_POINTS, ToolCall  # noqa: E402
from costmap import Costmap  # noqa: E402
from plan_auditor import AuditConfig, PlanAuditor  # noqa: E402
from semantic_state import SemanticState  # noqa: E402
from state_machine import ExecResult, FixturePlanner, LlmPlanner  # noqa: E402

from vlm_client import (  # noqa: E402
    CallCounter, CallLimitExceeded, VLMClient, VLMConfigError,
    format_three_piece,
)
from yolo_source import ManualYoloSource, RosYoloSource, parse_labels  # noqa: E402

DEFAULT_MAP = LAB8.parent / "lab3/maps/sim_G42_slip0.yaml"
DEFAULT_SEMANTIC = LAB8 / "semantic_map_v1_G42.json"
DEFAULT_WAYPOINTS = LAB8 / "waypoints_twin.yaml"
DEFAULT_FIXTURE = HERE / "fixtures/first_voyage_plan.json"
DEFAULT_LOG = HERE / "logs/first_voyage_G42.jsonl"
DEFAULT_COUNTER = HERE / "logs/vlm_calls_G42.jsonl"


def parse_pose(text):
    try:
        x, y = [float(v) for v in str(text).replace("，", ",").split(",")[:2]]
        return (x, y)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("--current-pose 需要 x,y，例如 1.97,6.02")


def call_to_dict(call):
    return {"name": getattr(call, "name", ""),
            "arguments": dict(getattr(call, "arguments", {}) or {})}


class EventLog:
    """JSONL 事件日志；--ros 时同时发布到 /agent/plan_events（std_msgs/String）。"""

    def __init__(self, path, ros=False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.publisher = None
        if ros:
            try:
                self.publisher = RosEventPublisher()
            except Exception as e:  # noqa: BLE001
                print(f"[ros] 事件发布不可用，降级为 JSONL：{e}",
                      file=sys.stderr)

    def emit(self, event_type, payload):
        record = {
            "ts": round(time.time(), 3),
            "type": event_type,
            "payload": payload,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            f.flush()
        if self.publisher is not None:
            self.publisher.publish(record)
        return record

    def close(self):
        if self.publisher is not None:
            self.publisher.close()


class RosEventPublisher:
    def __init__(self):
        import rclpy
        from std_msgs.msg import String
        self._rclpy = rclpy
        self._owns_init = False
        if not rclpy.ok():
            rclpy.init()
            self._owns_init = True
        self._node = rclpy.create_node("lab9_first_voyage_events")
        self._pub = self._node.create_publisher(String, "/agent/plan_events", 10)
        self._String = String

    def publish(self, record):
        msg = self._String()
        msg.data = json.dumps(record, ensure_ascii=False, default=str)
        self._pub.publish(msg)

    def close(self):
        try:
            self._node.destroy_node()
        finally:
            if self._owns_init and self._rclpy.ok():
                self._rclpy.shutdown()


def load_plan(args):
    if args.live:
        try:
            planner = LlmPlanner(semantic_map_path=args.semantic_map)
            return planner.plan(args.instruction)
        except SystemExit as e:
            raise SystemExit(f"在线规划缺少环境：{e}")
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"在线规划失败：{type(e).__name__}: {e}")

    planner = FixturePlanner(args.fixture)
    try:
        return planner.plan(args.instruction)
    except KeyError:
        data = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
        plans = data.get("plans", data)
        raise SystemExit(
            f"夹具里没有指令：{args.instruction!r}；可用：{list(plans)}")


def audit_calls(calls, args, costmap, sm, resolver):
    auditor = PlanAuditor(
        costmap, sm,
        AuditConfig(
            battery_pct=args.battery,
            current_pose=args.current_pose,
        ),
        waypoint_ids=NAMED_POINTS,
    )
    resolved = []
    results = []
    for call in calls:
        rc = resolver.resolve_tool_call(call)
        resolved.append(rc)
        results.append(auditor.audit_detail(rc))
    return resolved, results


def main():
    ap = argparse.ArgumentParser(description="第9课全栈首航（默认干跑）")
    ap.add_argument("--instruction", default="去讲台看看有没有人")
    ap.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    ap.add_argument("--live", action="store_true",
                    help="用第7课 LLM 现场规划（需 LLM_* 环境变量）")
    ap.add_argument("--image", default=None,
                    help="拍照段图片（无相机时必填）")
    ap.add_argument("--camera", action="store_true",
                    help="无 --image 时尝试相机")
    ap.add_argument("--mock-answer", default=None,
                    help="不联网，用给定回答验证三件套链路")
    ap.add_argument("--config", choices=("loose", "strict"), default="strict")
    ap.add_argument("--yolo-labels", default="",
                    help="同帧 YOLO 标签（逗号分隔）；--yolo-source ros 时忽略")
    ap.add_argument("--yolo-source", choices=("manual", "ros"), default="manual")
    ap.add_argument("--map", default=str(DEFAULT_MAP))
    ap.add_argument("--semantic-map", default=str(DEFAULT_SEMANTIC))
    ap.add_argument("--waypoints", default=str(DEFAULT_WAYPOINTS))
    ap.add_argument("--current-pose", type=parse_pose, default=(1.97, 6.02))
    ap.add_argument("--battery", type=float, default=60.0)
    ap.add_argument("--execute", action="store_true",
                    help="真正调用 /navigate_to（默认干跑，不驱动底盘）")
    ap.add_argument("--service-name", default="/navigate_to")
    ap.add_argument("--timeout", type=float, default=90.0)
    ap.add_argument("--ros", action="store_true",
                    help="把事件发布到 /agent/plan_events")
    ap.add_argument("--log", default=str(DEFAULT_LOG))
    ap.add_argument("--counter", default=str(DEFAULT_COUNTER))
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--capture-dir", default=str(HERE / "captures"))
    ap.add_argument("--json", action="store_true", help="逐事件打印 JSON")
    a = ap.parse_args()

    if a.image is None and not a.camera:
        print("本机无相机：请用 --image 指定图片；确有相机时加 --camera。",
              file=sys.stderr)
        return 2
    if a.execute and not a.ros:
        print("[提示] --execute 已启用：将真调 /navigate_to；建议同时加 --ros 记录事件。")

    log = EventLog(a.log, ros=a.ros)
    try:
        plan = load_plan(a)
        print(f"[plan] source={plan.source}")
        for c in plan.tool_calls:
            print("  " + json.dumps(call_to_dict(c), ensure_ascii=False))
        if not plan.tool_calls:
            log.emit("plan", {"instruction": a.instruction, "source": plan.source,
                              "tool_calls": [], "text": plan.text})
            log.emit("report", {"outcome": "无计划", "text": plan.text})
            print("[report] 规划器未给出 tool_calls")
            return 0
        log.emit("plan", {"instruction": a.instruction, "source": plan.source,
                          "tool_calls": [call_to_dict(c) for c in plan.tool_calls],
                          "text": plan.text})

        costmap = Costmap.from_yaml(a.map)
        sm = SemanticState.from_file(a.semantic_map, clock="now")
        from service_executor import TargetResolver  # 延迟导入，干跑不依赖 ROS
        resolver = TargetResolver(
            waypoints_path=a.waypoints, semantic_state=sm)
        resolved, audits = audit_calls(plan.tool_calls, a, costmap, sm, resolver)
        audit_payload = {
            "ok": all(r.ok for r in audits),
            "results": [dataclasses.asdict(r) for r in audits],
        }
        log.emit("audit", audit_payload)
        for rc, r in zip(resolved, audits):
            print(f"[audit] {rc.name} -> {'PASS' if r.ok else 'REJECT'} "
                  f"[{r.rule}] {r.reason}")
        if not audit_payload["ok"]:
            log.emit("report", {
                "outcome": "审计拒绝",
                "reasons": [r.reason for r in audits if not r.ok],
            })
            print("[report] 审计拒绝：不执行、不拍照")
            return 0

        # 导航段
        executor = None
        if a.execute:
            from service_executor import ServiceExecutor, shutdown_ros_if_owner
            executor = ServiceExecutor(
                resolver, service_name=a.service_name,
                timeout_s=a.timeout)
        nav_ok = True
        try:
            for rc in resolved:
                if rc.name != "navigate_to":
                    continue
                if executor is None:
                    res = ExecResult(True, "干跑：未调用 /navigate_to（默认）", rc)
                else:
                    res = executor.execute(rc)
                log.emit("exec", {
                    "name": rc.name,
                    "arguments": dict(rc.arguments or {}),
                    "ok": res.ok,
                    "detail": res.detail,
                })
                print(f"[exec] navigate_to -> {'OK' if res.ok else 'FAIL'} "
                      f"{res.detail}")
                if not res.ok:
                    nav_ok = False
                    break
        finally:
            if executor is not None:
                executor.close()
                shutdown_ros_if_owner()

        if not nav_ok:
            log.emit("report", {"outcome": "执行失败", "detail": "导航未成功"})
            print("[report] 导航失败：不拍照，不写“完成”")
            return 1

        # 拍照段
        capture = next((c for c in plan.tool_calls
                        if c.name == "capture_and_describe"), None)
        if capture is None:
            log.emit("report", {"outcome": "无拍照调用"})
            print("[report] 计划中没有 capture_and_describe，无法生成三件套")
            return 0

        question = str((capture.arguments or {}).get("question", "")).strip()
        if not question:
            question = "画面中有几个人？"
        if a.yolo_source == "ros":
            yolo = RosYoloSource().latest()
        else:
            yolo = ManualYoloSource(parse_labels(a.yolo_labels)).latest()

        try:
            client = VLMClient(
                counter=CallCounter(a.counter, limit=a.limit),
                mock_answer=a.mock_answer,
            )
            record = client.describe(
                image_path=a.image,
                question=question,
                config=a.config,
                yolo_labels=yolo,
                photo_id="first_voyage",
                save_dir=a.capture_dir,
                mock_answer=a.mock_answer,
            )
        except (VLMConfigError, CallLimitExceeded) as e:
            log.emit("report", {"outcome": "拍照失败", "detail": str(e)})
            print(f"[report] 拍照失败：{e}", file=sys.stderr)
            return 2

        log.emit("report", {
            "outcome": "三件套汇报",
            "answer": record["answer"],
            "yolo": record["yolo"],
            "consistent": record["consistent"],
            "image_path": record["image_path"],
            "detail": record["detail"],
            "calls": record["calls"],
        })
        print("\n" + format_three_piece(record))
        print(f"调用序号：{record['calls']}（{record['source']}）")
        if a.json:
            print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
