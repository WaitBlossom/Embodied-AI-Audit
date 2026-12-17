#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""twin_run.py —— 第8课孪生真执行链入口（不修改冻结的 state_machine.py）。

一条指令的完整链路：
  --instruction / /agent/instruction
    → LlmPlanner（或夹具规划器）
    → ResolvingAuditor：label 先解析成已标定坐标，再走白名单/schema/四规则
    → ServiceExecutor：/navigate_to → 第4课服务 → Nav2 /navigate_to_pose
    → TwinEventLog：JSONL + /agent/plan_events
    → 三段式报告（结果/证据/局限）

与 state_machine.py 的关系：
  复用其 StateMachine / Plan / ExecResult / EventLog，
  只替换审计器（先解析 label）、执行器（真调服务）、事件日志（避免 rclpy 双 init）。
  冻结文件 state_machine.py 一个字节都不改。

安全开关：
  * 必须显式 --execute 才会调用 /navigate_to；否则只做预检并退出。
  * 默认拒绝“8 个点位全 0”的占位表；--allow-zero-waypoints 只用于桌面检查。
  * --fail-first / --fail-always 是注入失败，不产生物理运动。
"""

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB7 = HERE.parent / "lab7"
if str(LAB7) not in sys.path:
    sys.path.insert(0, str(LAB7))

import tools as lab7_tools  # noqa: E402
from tools import ToolCall, load_waypoints  # noqa: E402

from costmap import Costmap  # noqa: E402
from plan_auditor import (  # noqa: E402
    DEFAULT_MAP, DEFAULT_SEMANTIC, OCC_TH, AuditConfig, PlanAuditor,
)
from semantic_state import SemanticState  # noqa: E402
from state_machine import (  # noqa: E402
    DryRunExecutor, EventLog, FixturePlanner, LlmPlanner, StateMachine,
)
from service_executor import (  # noqa: E402
    ServiceExecutor, TargetResolver, ensure_ros, shutdown_ros_if_owner,
)


# ---------------------------------------------------------------------------
# 事件日志：JSONL（复用 EventLog）＋ 自己发布 /agent/plan_events
# ---------------------------------------------------------------------------
class TwinEventLog:
    """EventLog(ros=False) + 独立 publisher。

    不能直接用 EventLog(ros=True)：它在构造函数里无条件 rclpy.init()，
    与 ServiceExecutor 的 init 叠加会触发 “rclpy.init() called twice” 类错误。
    """

    def __init__(self, path, ros=True):
        self.base = EventLog(path, ros=False)
        self.replan_count = 0
        self._node = None
        self._rclpy = None
        self._String = None
        self.ros_pub = None
        if ros:
            try:
                from std_msgs.msg import String
                rclpy = ensure_ros()
                self._rclpy = rclpy
                self._String = String
                self._node = rclpy.create_node("lab8_twin_run")
                self.ros_pub = self._node.create_publisher(
                    String, "/agent/plan_events", 10)
                print("[ros] 事件将发布到 /agent/plan_events")
            except Exception as e:  # noqa: BLE001
                print(f"[ros] 不可用，仅写 JSONL：{e}")
                self._node = None

    def emit(self, event_type, state, payload):
        # 冻结的状态机在 REPORTING 之后才把 replan_count 补进返回对象，
        # 这里跟踪 plan 事件，把同一个计数补进 report 事件，录屏证据才完整。
        if event_type == "plan" and isinstance(payload, dict):
            self.replan_count = int(payload.get("replan_count",
                                                self.replan_count))
        if event_type == "report" and isinstance(payload, dict):
            payload = dict(payload)
            payload.setdefault("replan_count", self.replan_count)
        record = self.base.emit(event_type, state, payload)
        if self.ros_pub is not None:
            msg = self._String()
            msg.data = json.dumps(record, ensure_ascii=False, default=str)
            self.ros_pub.publish(msg)
        return record

    def close(self):
        if self._node is not None:
            try:
                self._node.destroy_node()
            finally:
                self._node = None


# ---------------------------------------------------------------------------
# 先解析、后审计
# ---------------------------------------------------------------------------
class ResolvingAuditor:
    """把 label 解析成标定坐标后，再交给真正的 PlanAuditor。"""

    def __init__(self, auditor, resolver):
        self.auditor = auditor
        self.resolver = resolver

    def audit_plan(self, calls):
        resolved = [self.resolver.resolve_tool_call(c) for c in calls]
        return self.auditor.audit_plan(resolved)


# ---------------------------------------------------------------------------
# 报告措辞：冻结文件把完成文案写成“干跑”，在孪生入口改回“孪生真执行”
# ---------------------------------------------------------------------------
class TwinStateMachine(StateMachine):
    def _report(self, result, evidence, plan):
        report = super()._report(result, evidence, plan)
        report["result"] = report["result"].replace("干跑", "孪生真执行")
        report["mode"] = "twin-real-execution"
        return report


# ---------------------------------------------------------------------------
# 世界状态：临时把 lab7/tools 的点位表换成孪生标定表
# ---------------------------------------------------------------------------
def build_twin_world_state(semantic_map_path, waypoints_path, battery, pose):
    """注入给模型的世界状态，必须与审计/执行使用同一张标定表。

    tools.build_world_state 读取模块级 WAYPOINTS/ADJACENCY/DEFAULT_POSITION，
    这里临时替换、调用、再恢复；不落盘、不改 lab7 的冻结文件。
    """
    wps, adjacency, default_position = load_waypoints(waypoints_path)
    saved = (lab7_tools.WAYPOINTS, lab7_tools.ADJACENCY,
             lab7_tools.DEFAULT_POSITION,
             getattr(lab7_tools, "NAMED_POINTS", None))
    lab7_tools.WAYPOINTS = wps
    lab7_tools.ADJACENCY = adjacency
    lab7_tools.DEFAULT_POSITION = default_position
    lab7_tools.NAMED_POINTS = [w["id"] for w in wps if w.get("id")]
    try:
        return lab7_tools.build_world_state(
            str(semantic_map_path), battery=battery, pose=pose)
    finally:
        (lab7_tools.WAYPOINTS, lab7_tools.ADJACENCY,
         lab7_tools.DEFAULT_POSITION, named) = saved
        if named is not None:
            lab7_tools.NAMED_POINTS = named


def wait_for_instruction(timeout_s=120.0):
    """从 /agent/instruction 收一条 std_msgs/String。"""
    from std_msgs.msg import String
    rclpy = ensure_ros()
    node = rclpy.create_node("lab8_instruction_listener")
    box = []

    def _cb(msg):
        box.append(msg.data)
        print(f"[ros] 收到 /agent/instruction：{msg.data}")

    sub = node.create_subscription(String, "/agent/instruction", _cb, 10)
    print("等待 /agent/instruction ...（Ctrl-C 取消）")
    started = time.time()
    try:
        while not box:
            rclpy.spin_once(node, timeout_sec=0.2)
            if timeout_s and time.time() - started > timeout_s:
                raise TimeoutError(
                    f"{timeout_s:.0f}s 内没有收到 /agent/instruction")
    finally:
        node.destroy_node()
        del sub
    return box[0]


# ---------------------------------------------------------------------------
# 预检
# ---------------------------------------------------------------------------
def preflight_waypoints(resolver, auditor):
    """逐点审计标定表：证明点位本身过得了规则①/②/③。

    预检的职责是检查“标定坐标是否可用”，不是检查当前电量。若把规则④
    也算进来，--battery 10 的规则④拦截演示会在预检阶段就把 8 个点全部
    标红并退出，录不到 plan→audit→report。因此预检使用忽略资源约束的
    审计配置；真正的计划仍由原 auditor 按电量/预算完整审计。
    """
    import dataclasses
    cfg = dataclasses.replace(
        auditor.cfg, battery_pct=100.0, time_budget_s=float("inf"))
    spatial = PlanAuditor(auditor.costmap, auditor.sm, cfg,
                          waypoint_ids=auditor.waypoint_ids)
    rows = []
    for wid, pose in resolver.waypoints.items():
        call = ToolCall("navigate_to",
                        {"x": pose["x"], "y": pose["y"], "label": wid})
        result = spatial.audit_detail(call)
        rows.append((wid, pose, result))
    print(f"\n{'点位':<12} {'坐标':<22} {'审计':<6} 规则／理由")
    all_ok = True
    for wid, pose, result in rows:
        all_ok &= result.ok
        coord = f"({pose['x']:.2f},{pose['y']:.2f},yaw={pose['yaw']:.2f})"
        print(f"{wid:<12} {coord:<22} "
              f"{'放行' if result.ok else '拒绝':<6} "
              f"{result.rule}｜{result.reason}")
    return all_ok


def parse_current_pose(text, ap):
    try:
        parts = [float(v.strip()) for v in text.split(",")]
    except ValueError:
        ap.error("--current-pose 格式应为 'x,y'，例如 '0.0,0.0'")
    if len(parts) != 2:
        ap.error("--current-pose 格式应为 'x,y'，例如 '0.0,0.0'")
    return parts[0], parts[1]


def main():
    ap = argparse.ArgumentParser(
        description="第8课孪生真执行链（规划→审计→/navigate_to→报告）")
    ap.add_argument("--instruction", default="去实验台", help="自然语言指令")
    ap.add_argument("--listen", action="store_true",
                    help="从 /agent/instruction 收一条指令（需要 ROS）")
    ap.add_argument("--listen-timeout", type=float, default=120.0,
                    help="等待 /agent/instruction 的超时秒数；0 表示一直等")
    ap.add_argument("--execute", action="store_true",
                    help="确认真调 /navigate_to；不加只做预检并退出")
    ap.add_argument("--audit-only", action="store_true",
                    help="只跑规划+审计+干跑执行，不调用 /navigate_to；"
                         "录审计拦截时优先用这个，避免误动底盘")
    ap.add_argument("--preflight-only", action="store_true",
                    help="只审计标定表并退出，不规划、不调服务")
    ap.add_argument("--live", action="store_true",
                    help="调用第7课 LLM 规划器；缺省用夹具计划")
    ap.add_argument("--fixture", default=str(HERE / "fixtures/state_plans.json"),
                    help="离线计划夹具")
    ap.add_argument("--waypoints", default=str(HERE / "waypoints_twin.yaml"),
                    help="孪生标定航点表（不要改 lab7/waypoints.yaml）")
    ap.add_argument("--allow-zero-waypoints", action="store_true",
                    help="允许全 0 占位表（只用于桌面检查，真执行会开到原点）")
    ap.add_argument("--map", default=str(DEFAULT_MAP), help="孪生地图 map.yaml")
    ap.add_argument("--semantic-map", default=str(DEFAULT_SEMANTIC),
                    help="语义地图 JSON")
    ap.add_argument("--clock", default="now", choices=["now", "stamp"],
                    help="语义地图新鲜度时钟；孪生实测用 now")
    ap.add_argument("--battery", type=float, default=60.0, help="电量百分比")
    ap.add_argument("--current-pose", default="0.0,0.0",
                    help="当前位姿 x,y（用于规则④预估用时；从 RViz 读取）")
    ap.add_argument("--max-replans", type=int, default=2,
                    help="重规划上限（C08：≤2）")
    ap.add_argument("--fail-first", action="store_true",
                    help="注入第一发失败，演示一次重规划")
    ap.add_argument("--fail-always", action="store_true",
                    help="永久注入失败，演示重规划超限出口")
    ap.add_argument("--service-name", default="/navigate_to",
                    help="第4课导航服务名")
    ap.add_argument("--timeout", type=float, default=90.0,
                    help="等待服务返回的秒数（服务内部预算 60 s）")
    ap.add_argument("--log", default=str(HERE / "logs/twin_run_G42.jsonl"))
    ap.add_argument("--ros", action="store_true",
                    help="发布 /agent/plan_events")
    a = ap.parse_args()

    if a.audit_only and a.execute:
        ap.error("--audit-only 与 --execute 互斥：要么只审计，要么真执行。")
    if a.max_replans > 2:
        sys.exit("重规划上限不得超过 2（C08 P18：无限重试在物理世界里是危险动作）。")
    if a.max_replans < 0:
        sys.exit("--max-replans 不能为负。")

    waypoints_path = Path(a.waypoints)
    if not waypoints_path.exists():
        sys.exit(
            f"缺少孪生标定表：{waypoints_path}\n"
            "先复制并标定：cp ../lab7/waypoints.yaml waypoints_twin.yaml\n"
            "标定方法见《孪生真执行链录屏操作手册.md》第 2 节。")

    cx, cy = parse_current_pose(a.current_pose, ap)
    semantic_map_path = Path(a.semantic_map)
    if not semantic_map_path.exists():
        sys.exit(f"语义地图不存在：{semantic_map_path}")

    clock = a.clock
    sm = SemanticState.from_file(semantic_map_path, clock=clock)
    resolver = TargetResolver(str(waypoints_path), semantic_state=sm)
    if resolver.all_zero_poses() and not a.allow_zero_waypoints:
        sys.exit(
            "waypoints_twin.yaml 的 8 个点位全是 (0,0) 占位，真执行会全部开到原点。\n"
            "先用 RViz 的 Publish Point 标定；只做桌面检查可加 "
            "--allow-zero-waypoints。")

    cm = Costmap.from_yaml(a.map, occ_th=OCC_TH)
    auditor = PlanAuditor(
        cm, sm,
        AuditConfig(battery_pct=a.battery, current_pose=(cx, cy)),
        waypoint_ids=list(resolver.waypoints))

    print(f"地图：{a.map}")
    print(f"语义地图：{semantic_map_path}（clock={clock}）")
    print(f"航点表：{waypoints_path}（{len(resolver.waypoints)} 个点位）")
    print(f"当前位姿：({cx:.2f}, {cy:.2f})  电量：{a.battery:.0f}%")

    waypoints_ok = preflight_waypoints(resolver, auditor)
    if a.preflight_only:
        raise SystemExit(0 if waypoints_ok else 1)
    if not waypoints_ok:
        sys.exit("\n标定表里有目标过不了审计；先改点位（可能在障碍物内/出界），"
                 "否则录到的会是“审计拒绝”而不是成功链。")

    if not (a.execute or a.audit_only):
        print("\n预检模式：未加 --execute / --audit-only，不会规划，也不会调用 /navigate_to。")
        print("录审计拦截用 --audit-only；真执行用 --execute。")
        raise SystemExit(0)

    if a.live and not all(__import__("os").environ.get(k) for k in
                          ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL")):
        sys.exit("--live 需要 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL；"
                 "先 source ../lab7/set_env.sh")

    instruction = a.instruction
    if a.listen:
        try:
            instruction = wait_for_instruction(a.listen_timeout)
        except TimeoutError as e:
            sys.exit(str(e))

    if a.live:
        planner = LlmPlanner(str(semantic_map_path))
        planner.world_state = build_twin_world_state(
            semantic_map_path, waypoints_path, a.battery,
            f"({cx:.2f}, {cy:.2f})")
    else:
        planner = FixturePlanner(a.fixture)

    event_log = TwinEventLog(a.log, ros=a.ros)
    if a.audit_only:
        # 录审计拦截：用干跑执行器，审计不过就没有任何服务调用；
        # 即使审计意外放行，也不会动底盘（报告会明确写“干跑”）。
        executor = DryRunExecutor(fail_first=a.fail_first,
                                  fail_always=a.fail_always)
        machine = StateMachine(
            planner, ResolvingAuditor(auditor, resolver), executor, event_log,
            max_replans=a.max_replans)
    else:
        executor = ServiceExecutor(
            resolver, service_name=a.service_name, timeout_s=a.timeout,
            fail_first=a.fail_first, fail_always=a.fail_always)
        machine = TwinStateMachine(
            planner, ResolvingAuditor(auditor, resolver), executor, event_log,
            max_replans=a.max_replans)

    try:
        if not a.audit_only and not a.fail_always:
            # 提前失败好过“审计过了才发现服务没起”。
            try:
                executor.preflight()
            except RuntimeError as e:
                print(f"\n[预检失败] {e}", file=sys.stderr)
                raise SystemExit(2)
        mode = "审计干跑" if a.audit_only else "孪生真执行链"
        print(f"\n开始{mode}：{instruction}\n")
        report = machine.run(instruction)
    finally:
        if hasattr(executor, "close"):
            executor.close()
        event_log.close()
        shutdown_ros_if_owner()

    print(f"\n最终 replan_count={report.get('replan_count', 0)}")
    print(f"事件日志：{a.log}")
    raise SystemExit(0 if report["result"].startswith("完成") else 1)


if __name__ == "__main__":
    main()
