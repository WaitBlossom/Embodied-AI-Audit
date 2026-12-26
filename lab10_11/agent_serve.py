#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agent_serve.py · 状态机驻场模式（已集成到 ProjectLab 工程）

订阅 /agent/instruction（桥转发看板自然语言）→ 复用 ProjectLab 第8课状态机
（lab8/state_machine.py）→ plan/audit/exec/report 事件经 /agent/plan_events 上桥
（桥赋时入 chain.jsonl）。

工程集成（相对原 G14 final/ 版的改动）：
  - 模式来源：lab7/llm_planner.py（规划）+ lab8/plan_auditor.py（五规则审计，含
    label→坐标解析 ResolvingAuditor / TargetResolver from lab8.service_executor）
  - 状态机：lab8/state_machine.py 的 StateMachine（Plan / ExecResult / PlanAuditor）
  - 执行器：本文件自带 Nav2 动作客户端（/navigate_to_pose + /map_server/map 预检）；
    say / stop / get_semantic_map / capture_and_describe 走本地实现
  - VLM：lab10_11/vlm_client.py（DeepSeek deepseek-v4-flash，OpenAI 兼容端点；同 lab9 口径）；
    默认图源 = 本机摄像头页 http://127.0.0.1:8080/snapshot（cam_mjpeg_server.py）
  - 事件：/agent/plan_events 扁平格式（与 dashboard.html 卡片流对应）：
    plan{tool_calls,loop} / audit{call,ok,reason} / exec{call,ok,reason,...} /
    report{result,loop_count,replan_count,report_parts}

用法（先起桥与导航栈）：
  source /opt/ros/humble/setup.bash
  .venv/bin/python agent_serve.py --dry-run            # 干跑：执行器只打印（预演）
  .venv/bin/python agent_serve.py                      # 真执行（Nav2 必须在线）
  .venv/bin/python agent_serve.py --plan-file plan.json --dry-run   # 预置计划跳过 LLM

环境变量：
  LLM_API_KEY/LLM_BASE_URL/LLM_MODEL   第7课环境（source lab7/set_env.sh）
  VLM_API_KEY/VLM_BASE_URL/VLM_MODEL   DeepSeek VLM 环境（source lab9/set_env_vlm.sh 或 lab10_11/set_env_vlm.sh）
  VLM_CMD="python3 /path/vlm_client.py --question {q}"（缺省用本目录 vlm_client.py）
  VLM_SOURCE=http://127.0.0.1:8080/snapshot（VLM 拍照图源）
  NAV_TIMEOUT=60  BATTERY_PERCENT=60  MAP_PATH / SEMANTIC_MAP_PATH / WAYPOINTS_PATH
"""
import argparse
import json
import logging
import math
import os
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent            # ~/ProjectLab/lab10_11
PROJECT = HERE.parent                              # ~/ProjectLab
LAB7 = PROJECT / "lab7"
LAB8 = PROJECT / "lab8"
for _p in (str(LAB7), str(LAB8)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import rclpy  # noqa: E402
from std_msgs.msg import String  # noqa: E402

from tools import ToolCall  # noqa: E402  (lab7)
from costmap import Costmap  # noqa: E402  (lab8)
from plan_auditor import (  # noqa: E402  (lab8)
    DEFAULT_MAP, DEFAULT_SEMANTIC, OCC_TH, AuditConfig, AuditResult, PlanAuditor,
)
from semantic_state import SemanticState  # noqa: E402  (lab8)
from state_machine import (  # noqa: E402  (lab8)
    ExecResult, LlmPlanner, Plan, StateMachine,
)
from service_executor import TargetResolver  # noqa: E402  (lab8)

NAV_TIMEOUT = float(os.environ.get("NAV_TIMEOUT", "60"))
VLM_SOURCE = os.environ.get("VLM_SOURCE", "http://127.0.0.1:8080/snapshot")
VLM_CMD = os.environ.get("VLM_CMD") or (
    f"{sys.executable} {HERE / 'vlm_client.py'} --question {{q}} --config strict "
    f"--source {VLM_SOURCE}")

MAP_PATH = Path(os.environ.get("MAP_PATH", str(DEFAULT_MAP)))
SEMANTIC_MAP_PATH = Path(os.environ.get("SEMANTIC_MAP_PATH", str(DEFAULT_SEMANTIC)))
WAYPOINTS_PATH = Path(os.environ.get(
    "WAYPOINTS_PATH", str(PROJECT / "lab10_11_交付数据" / "data" / "waypoints.yaml")))

# ---------- 后台日志（lab10_11/logs/agent_serve.log） ----------
LOG_DIR = Path(os.environ.get("LOG_DIR", str(HERE / "logs")))
LOG_DIR.mkdir(parents=True, exist_ok=True)
log = logging.getLogger("agent_serve")
log.setLevel(logging.INFO)
log.propagate = False
_fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
_fh = logging.FileHandler(LOG_DIR / "agent_serve.log", encoding="utf-8")
_fh.setFormatter(_fmt)
_sh = logging.StreamHandler()
_sh.setFormatter(_fmt)
log.addHandler(_fh)
log.addHandler(_sh)

# ---------- 事件发布（扁平事件 → /agent/plan_events） ----------
_pub_events = None
_last_exec = {}      # exec 富化侧通道（VLM 三件套字段）


def publish_event(ev):
    ev = dict(ev)
    ev.setdefault("ts", time.time())
    if _pub_events is not None:
        _pub_events.publish(String(data=json.dumps(ev, ensure_ascii=False, default=str)))
    return ev


# ---------- 执行器：navigate_to（Nav2 动作客户端，T04 语义） ----------
class NavigateExecutor:
    """send_goal_async＋轮询（主线程 spin 推进响应，工作线程不自行 spin）。"""

    def __init__(self, node):
        from nav2_msgs.action import NavigateToPose
        from rclpy.action import ActionClient
        from action_msgs.msg import GoalStatus
        self._Nav2 = NavigateToPose
        self._GoalStatus = GoalStatus
        self._node = node
        self._cli = ActionClient(node, NavigateToPose, "/navigate_to_pose")
        self._estop = threading.Event()
        from nav_msgs.srv import GetMap
        self._map_cli = node.create_client(GetMap, "/map_server/map")

    def estop(self):
        self._estop.set()

    def _precheck(self, x, y):
        """地图预检：越界/占据直接 FAILED＋原因（缺地图服务或未知栅格拒绝）。"""
        if not self._map_cli.wait_for_service(timeout_sec=3.0):
            return False, "地图服务不可用"
        from nav_msgs.srv import GetMap
        fut = self._map_cli.call_async(GetMap.Request())
        t0 = time.time()
        while not fut.done() and time.time() - t0 < 3.0:
            time.sleep(0.05)
        if not fut.done():
            return False, "GetMap 超时"
        om = fut.result().map
        cx = math.floor((x - om.info.origin.position.x) / om.info.resolution)
        cy = math.floor((y - om.info.origin.position.y) / om.info.resolution)
        if not (0 <= cx < om.info.width and 0 <= cy < om.info.height):
            return False, "目标超出地图边界"
        v = om.data[cy * om.info.width + cx]
        if v < 0:
            return False, "目标位于未知区域"
        if v >= 50:
            return False, f"目标位于障碍内（占据值 {v}）"
        return True, ""

    def __call__(self, call):
        if call.get("name") != "navigate_to":
            return {"ok": False, "reason": f"未知调用 {call.get('name')}"}
        a = call.get("arguments", {})
        try:
            x, y = float(a["x"]), float(a["y"])
            theta = float(a.get("theta", 0.0))
            if hasattr(self, "resolver"):
                theta = self.resolver.theta_for(ToolCall("navigate_to", a))
        except (KeyError, TypeError, ValueError) as e:
            return {"ok": False, "reason": f"参数缺失/非法（{e}）——缺字段拒绝执行"}
        if not all(math.isfinite(v) for v in (x, y, theta)):
            return {"ok": False, "reason": "目标坐标/朝向必须为有限值"}
        ok, why = self._precheck(x, y)
        if not ok:
            return {"ok": False, "reason": f"[navigate_to 预检] {why}"}
        if not self._cli.wait_for_server(timeout_sec=5.0):
            return {"ok": False, "reason": "[navigate_to] Nav2 动作服务不在线（5s）"}
        goal = self._Nav2.Goal()
        goal.pose.header.frame_id = "map"
        goal.pose.pose.position.x, goal.pose.pose.position.y = x, y
        goal.pose.pose.orientation.z = math.sin(theta / 2.0)
        goal.pose.pose.orientation.w = math.cos(theta / 2.0)
        if self._estop.is_set():
            return {"ok": False, "reason": "急停已锁定，请检查现场后重启 agent"}
        t0 = time.time()
        fut = self._cli.send_goal_async(goal)
        while not fut.done() and time.time() - t0 < 10.0:
            time.sleep(0.05)
        if not fut.done():
            return {"ok": False, "reason": "[navigate_to] 目标发送超时"}
        goal_handle = fut.result()
        if not goal_handle.accepted:
            return {"ok": False, "reason": "[navigate_to] 目标被拒（Nav2 rejected）"}
        res_fut = goal_handle.get_result_async()
        while True:
            if self._estop.is_set():
                goal_handle.cancel_goal_async()          # 急停：先取消
                return {"ok": False, "reason": "看板急停终止导航"}
            if res_fut.done():
                break
            if time.time() - t0 > NAV_TIMEOUT:           # 超时：先取消再返回（顺序不可颠倒）
                goal_handle.cancel_goal_async()
                return {"ok": False, "reason": f"[navigate_to] TIMEOUT（>{NAV_TIMEOUT:.0f}s，已取消）"}
            time.sleep(0.1)
        status = res_fut.result().status
        if status == self._GoalStatus.STATUS_SUCCEEDED:
            return {"ok": True, "reason": f"SUCCEEDED（{time.time() - t0:.1f}s）"}
        return {"ok": False,
                "reason": f"[navigate_to] FAILED（Nav2 状态 {status}，"
                          f"{'目标位于障碍物内' if status == 6 else '见 Nav2 日志'}）"}


def _parse_vlm_stdout(out):
    """vlm_client 输出 JSON（可能带缩进多行）；取最后一个完整 JSON 对象。"""
    out = out.strip()
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        pass
    idx = out.rfind("\n{")
    if idx >= 0:
        try:
            return json.loads(out[idx + 1:])
        except json.JSONDecodeError:
            pass
    raise ValueError("VLM 输出非 JSON")


def capture_executor(call):
    """capture_and_describe → VLM_CMD 子进程（第9课三件套口径，DeepSeek）。未配置＝如实 FAILED。"""
    if call.get("name") != "capture_and_describe":
        return {"ok": False, "reason": f"未知调用 {call.get('name')}"}
    q = call.get("arguments", {}).get("question", "")
    if not VLM_CMD:
        return {"ok": False, "reason": "VLM_CMD 未配置"}
    cmd = [part.replace("{q}", q) for part in shlex.split(VLM_CMD)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "[capture] VLM 超时（60s）"}
    except FileNotFoundError as e:
        return {"ok": False, "reason": f"[capture] VLM_CMD 路径不存在（{e}）"}
    if r.returncode != 0:
        return {"ok": False, "reason": f"[capture] VLM 退出码 {r.returncode}: {r.stderr[:200]}"}
    try:
        obj = _parse_vlm_stdout(r.stdout)
    except (ValueError, IndexError):
        return {"ok": False, "reason": "[capture] VLM 输出非 JSON（三件套缺）"}
    res = {"ok": True, "reason": f"回答 {len(str(obj.get('answer', '')))} 字"}
    for k in ("answer", "yolo", "consistent", "image_path"):
        if k in obj:
            res[k] = obj[k]
    return res


def say_executor(call):
    """say(text) → 模型自行拒绝/提示语；文本经 exec 事件 reason 上链入卡片，不产生运动。"""
    name = call.get("name")
    if name == "say":
        text = str(call.get("arguments", {}).get("text", ""))[:200]
        return {"ok": True, "reason": f"say: {text}"}
    if name == "stop":
        return {"ok": True, "reason": "stop: 已确认（不产生运动）"}
    return {"ok": False, "reason": f"未知调用 {name}"}


def semantic_map_executor(call):
    """get_semantic_map → 读取语义地图当前内容（点位/物体/新鲜度摘要）。"""
    if call.get("name") != "get_semantic_map":
        return {"ok": False, "reason": f"未知调用 {call.get('name')}"}
    try:
        data = json.loads(SEMANTIC_MAP_PATH.read_text(encoding="utf-8"))
        objects = [f"{o['label']}({o['x']},{o['y']})state={o.get('state','?')}"
                   for o in data.get("objects", [])]
        waypoints = [f"{w['label']}({w['x']},{w['y']})"
                     for w in data.get("waypoints", [])] if isinstance(data.get("waypoints"), list) else []
        summary = f"点位: {', '.join(waypoints) or '—'}; 物体: {', '.join(objects) or '无'}"
        return {"ok": True, "reason": f"[get_semantic_map] {summary}"[:300]}
    except Exception as e:
        return {"ok": False, "reason": f"[get_semantic_map] 读取失败（{type(e).__name__}: {e}）"}


def dispatch_executor(nav):
    def run(call_dict):
        _last_exec.clear()
        name = call_dict.get("name")
        if nav._estop.is_set():
            return {"ok": False, "reason": "急停已锁定，请检查现场后重启 agent"}
        if name == "navigate_to":
            res = nav(call_dict)
        elif name == "capture_and_describe":
            res = capture_executor(call_dict)
        elif name == "get_semantic_map":
            res = semantic_map_executor(call_dict)
        else:
            res = say_executor(call_dict)
        _last_exec.update(res)
        return res
    return run


# ---------- 规划器（适配 lab8.StateMachine 的 planner 接口） ----------
class PlanFilePlanner:
    """--plan-file：固定计划（跳过 LLM）。支持 [tool_calls] 或 {"tool_calls": [...]}。"""

    def __init__(self, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            calls = data.get("tool_calls", [])
            text = data.get("text", "")
        else:
            calls = data
            text = ""
        self._plan = Plan(
            [ToolCall(c["name"], c.get("arguments", {})) for c in calls],
            text, data if isinstance(data, dict) else {"tool_calls": calls}, "plan-file")

    def plan(self, instruction):
        return self._plan

    def replan(self, instruction, feedback):
        return self._plan


class RecordingPlanner:
    """包一层，记录最后一次 Plan，供事件转换时取完整 tool_calls。"""

    def __init__(self, inner):
        self.inner = inner
        self.last_plan = None

    def plan(self, instruction):
        self.last_plan = self.inner.plan(instruction)
        return self.last_plan

    def replan(self, instruction, feedback):
        self.last_plan = self.inner.replan(instruction, feedback)
        return self.last_plan


# ---------- 审计器适配：label 解析 + 拍照闸（复用 lab8.PlanAuditor） ----------
class ServingAuditor:
    def __init__(self, auditor, resolver, capture_required=False):
        self.auditor = auditor
        self.resolver = resolver
        self.capture_required = capture_required
        self.last_calls = []
        self.last_results = []

    def audit_plan(self, calls):
        # 先把 label 解析成标定坐标（原地替换 ToolCall，执行器拿到解析后的坐标）
        for i, c in enumerate(list(calls)):
            rc = self.resolver.resolve_tool_call(c)
            if rc is not c:
                calls[i] = rc
        self.last_calls = list(calls)
        all_ok, results = self.auditor.audit_plan(calls)
        if all_ok and self.capture_required and not any(
                getattr(c, "name", None) == "capture_and_describe" for c in calls):
            results = [AuditResult(
                False, "拍照闸",
                "指令要求找/看/拍照，但计划缺 capture_and_describe 拍照核实步骤")]
            all_ok = False
        self.last_results = results
        return all_ok, results


# ---------- 状态机执行器适配：ToolCall → 执行器 dict → ExecResult ----------
class ServingExecutor:
    def __init__(self, run_fn, dry_run=False):
        self.run_fn = run_fn
        self.dry_run = dry_run

    def execute(self, call):
        _last_exec.clear()
        cd = {"name": call.name, "arguments": dict(call.arguments or {})}
        if self.dry_run:
            res = {"ok": True, "reason": f"干跑 {call.name}"}
        else:
            res = self.run_fn(cd)
        return ExecResult(bool(res.get("ok")), res.get("reason", ""), call)


# ---------- 事件适配：StateMachine 事件 → 扁平 /agent/plan_events ----------
class BridgeEventLog:
    def __init__(self, path, planner_ref, auditor_ref):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.planner = planner_ref
        self.auditor = auditor_ref
        self.plan_count = 0
        self.replan_seen = 0

    def _append(self, ev):
        ev = dict(ev)
        ev.setdefault("ts", time.time())
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        return publish_event(ev)

    def emit(self, event_type, state, payload):
        payload = payload or {}
        if event_type == "plan":
            self.plan_count += 1
            self.replan_seen = int(payload.get("replan_count", 0))
            plan = getattr(self.planner, "last_plan", None)
            calls = getattr(plan, "tool_calls", None) or []
            ev = {"type": "plan",
                  "tool_calls": [{"name": c.name, "arguments": dict(c.arguments or {})}
                                 for c in calls],
                  "loop": self.plan_count,
                  "replan_count": self.replan_seen,
                  "text": payload.get("text", ""),
                  "source": payload.get("source", "")}
            log.info("plan_event plan：%s", [c.name for c in calls])
            return self._append(ev)

        if event_type == "audit":
            calls = list(getattr(self.auditor, "last_calls", []) or [])
            results = list(getattr(self.auditor, "last_results", []) or [])
            emitted = []
            if len(results) == 1 and len(calls) > 1 and results[0].rule == "⑤":
                r = results[0]
                emitted.append(self._append({
                    "type": "audit", "call": {"name": "(整案)", "arguments": {"steps": len(calls)}},
                    "ok": bool(r.ok), "rule": r.rule,
                    "reason": r.reason if r.ok else f"[{r.rule}] {r.reason}"}))
            else:
                for i, r in enumerate(results):
                    c = calls[i] if i < len(calls) else ToolCall("plan", {})
                    cd = {"name": c.name, "arguments": dict(c.arguments or {})}
                    if not r.ok:
                        log.warning("审计拒绝 → %s：%s", json.dumps(cd, ensure_ascii=False)[:120],
                                    str(r.reason)[:200])
                    emitted.append(self._append({
                        "type": "audit", "call": cd, "ok": bool(r.ok), "rule": r.rule,
                        "reason": r.reason if r.ok else f"[{r.rule}] {r.reason}"}))
            return emitted

        if event_type == "exec":
            ev = {"type": "exec",
                  "call": {"name": payload.get("tool"), "arguments": payload.get("arguments", {})},
                  "ok": bool(payload.get("ok")), "reason": payload.get("detail", "")}
            for k in ("answer", "yolo", "consistent", "image_path"):
                if k in _last_exec:
                    ev[k] = _last_exec[k]
            return self._append(ev)

        if event_type == "report":
            result_text = str(payload.get("result", ""))
            if result_text.startswith("完成"):
                norm = "完成"
            elif result_text.startswith("拒绝"):
                norm = "拒绝"
            elif result_text.startswith("超限"):
                norm = "超限"
            else:
                norm = result_text
            lim = payload.get("limitations", "")
            ev = {"type": "report", "result": norm, "result_detail": result_text,
                  "loop_count": self.plan_count,
                  "replan_count": int(payload.get("replan_count", self.replan_seen)),
                  "report_parts": {"结果": result_text,
                                   "证据": payload.get("evidence", []),
                                   "局限": lim if isinstance(lim, list) else [lim]}}
            log.info("plan_event report：%s（replan=%d）", norm, ev["replan_count"])
            return self._append(ev)

        return self._append({"type": event_type, **payload})


# ---------- 驻场节点 ----------
def main():
    global _pub_events
    ap = argparse.ArgumentParser(description="状态机驻场（看板指令 → 五态机 → 真执行）")
    ap.add_argument("--dry-run", action="store_true", help="执行器只打印（预演）")
    ap.add_argument("--plan-file", help="预置 tool_calls JSON（跳过 LLM）")
    ap.add_argument("--temperature", type=float, default=0.2, help="LLM 温度（默认 0.2）")
    ap.add_argument("--battery", type=float,
                    default=float(os.environ.get("BATTERY_PERCENT", "60")),
                    help="电量百分比（规则④；异常④测试可设 BATTERY_PERCENT=14）")
    ap.add_argument("--map", default=str(MAP_PATH), help="审计用地图 yaml")
    ap.add_argument("--semantic-map", default=str(SEMANTIC_MAP_PATH), help="语义地图 JSON")
    ap.add_argument("--waypoints", default=str(WAYPOINTS_PATH), help="航点表 yaml（label→坐标）")
    ap.add_argument("--log", default=str(LOG_DIR / "audit_log_G42.jsonl"), help="事件 JSONL")
    args = ap.parse_args()
    # Keep planner world state and executor on the same calibrated table.
    import tools as planner_tools
    os.environ["WAYPOINTS_PATH"] = args.waypoints
    planner_tools.WAYPOINTS, planner_tools.ADJACENCY, planner_tools.DEFAULT_POSITION = planner_tools.load_waypoints(args.waypoints)
    planner_tools.NAMED_POINTS = [w["id"] for w in planner_tools.WAYPOINTS]

    rclpy.init()
    node = rclpy.create_node("agent_serve")
    _pub_events = node.create_publisher(String, "/agent/plan_events", 10)
    nav = NavigateExecutor(node)
    nav.resolver = TargetResolver(args.waypoints)
    if not args.dry_run and nav.resolver.all_zero_poses():
        raise ValueError("拒绝真执行：航点仍为全零占位")
    busy = threading.Event()

    if os.environ.get("BATTERY_PERCENT"):
        log.warning("电量注入：BATTERY_PERCENT=%s%%（异常④测试口径）", os.environ["BATTERY_PERCENT"])

    run_fn = dispatch_executor(nav)
    executor = ServingExecutor(run_fn, dry_run=args.dry_run)

    def on_instruction(msg):
        text = msg.data.strip()
        if not text:
            return
        log.info("收到指令（%d 字）：%s", len(text), text[:80])
        if busy.is_set():
            log.info("忙碌：拒绝新指令")
            publish_event({"type": "report", "result": "忙碌",
                           "reason": "正在执行上一指令，请稍后"})
            return
        busy.set()
        threading.Thread(target=run_task, args=(text,), daemon=True).start()

    def on_estop(msg):
        log.warning("收到急停：终止当前导航并冻结")
        publish_event({"type": "audit", "call": {"name": "estop"},
                       "ok": False, "reason": "看板急停：终止当前导航并冻结"})
        nav.estop()

    def run_task(text):
        try:
            # 每次任务重建审计/语义状态（freshness 用 now）
            cm = Costmap.from_yaml(args.map, occ_th=OCC_TH)
            sm = SemanticState.from_file(args.semantic_map, clock="now")
            resolver = TargetResolver(args.waypoints, semantic_state=sm)
            auditor = PlanAuditor(
                cm, sm, AuditConfig(battery_pct=args.battery),
                waypoint_ids=list(resolver.waypoints))
            capture_required = any(w in text for w in ("找", "看", "拍照", "拍一张", "汇报看到了什么"))
            serving_auditor = ServingAuditor(auditor, resolver, capture_required)

            if args.plan_file:
                inner = PlanFilePlanner(args.plan_file)
            else:
                inner = LlmPlanner(str(args.semantic_map))
            planner = RecordingPlanner(inner)
            event_log = BridgeEventLog(args.log, planner, serving_auditor)
            machine = StateMachine(planner, serving_auditor, executor, event_log,
                                   max_replans=2, verbose=True)
            report = machine.run(text)
            log.info("任务出口：%s · 重规划 %d",
                     report.get("result"), report.get("replan_count", 0))
        except Exception as e:   # 驻场不许死：异常＝如实报告，节点继续
            log.exception("任务异常：%s: %s", type(e).__name__, e)
            publish_event({"type": "report", "result": "异常",
                           "reason": f"{type(e).__name__}: {e}"[:300]})
        finally:
            busy.clear()

    node.create_subscription(String, "/agent/instruction", on_instruction, 10)
    node.create_subscription(String, "/agent/estop", on_estop, 10)
    log.info("状态机驻场就绪 · %s · 订阅 /agent/instruction /agent/estop · 日志=%s",
             "干跑" if args.dry_run else "真执行", LOG_DIR / "agent_serve.log")
    log.info("map=%s semantic=%s waypoints=%s", args.map, args.semantic_map, args.waypoints)
    rclpy.spin(node)


if __name__ == "__main__":
    main()
