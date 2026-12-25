#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agent_serve.py · 状态机驻场模式（P1.2：看板指令 → 五态机 → 执行 → 事件回流）

订阅 /agent/instruction（桥转发看板自然语言）→ 复用第8课 run_loop 五态机 →
plan/audit/exec/report 事件经 /agent/plan_events 上桥（桥赋时入 chain.jsonl）。

纪律（第8课 P9/P17 沿用）：
  - 审计永不开（--no-audit 不存在于本文件——本文件只服务实车/孪生真执行）。
  - 重规划上限 2；一条不过整案拒绝。
  - LLM 绝不直连电机：认知层提案 → schema_check（白名单前置）→ 四规则审计 → 执行。

挂接方式（变更登记 2026-11-16，本文件专属）：
  - agent_loop.emit 替换为 ROS 发布（原打印版只服务 task8 CLI 干跑，不改 task8 代码）；
  - agent_loop.report_three_parts 包一层：保留原打印＋捕获三段内容随 report 事件上屏；
  - agent_loop.LOG_PATH 指向 final/logs/audit_log_G14.jsonl（G14 命名族）。
  - exec 事件富化：reason/image_path/answer/yolo/consistent（T09 三件套字段）经侧通道并入。

执行器：
  - navigate_to(x, y, theta?) → Nav2 NavigateToPose 动作客户端：60 s 预算，
    超时＝先取消再返回 TIMEOUT（顺序不可颠倒）；失败带可读原因；地图预检
    （/map_server/map：越界/占据直接 FAILED＋原因）。急停事件 → 取消当前目标。
  - capture_and_describe(question) → VLM_CMD 子进程（T09 口径）：
    {answer, yolo, consistent, image_path}；VLM_CMD 未配置＝如实 FAILED（拆封后接入点）。

用法（先起桥与导航栈）：
  source /opt/ros/humble/setup.bash
  .venv/bin/python agent_serve.py --dry-run            # 干跑：执行器只打印（孪生预演）
  .venv/bin/python agent_serve.py                      # 真执行（实车；Nav2 必须在线）
  .venv/bin/python agent_serve.py --plan-file plan.json --dry-run   # 无 LLM 预置计划
环境变量：LLM_API_KEY/LLM_BASE_URL/LLM_MODEL（缺省 ~/.llm_key_t7.txt）
          VLM_CMD="python3 /path/vlm_client.py --question {q}"（{q} 为问题占位）
          NAV_TIMEOUT=60
"""
import argparse
import json
import logging
import os
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
sys.path.insert(0, str(WS / "task8"))
sys.path.insert(0, str(WS / "task7_loadLLM"))

import rclpy  # noqa: E402
from std_msgs.msg import String  # noqa: E402

import agent_loop  # noqa: E402  第8课状态机（run_loop 复用）
import plan_auditor  # noqa: E402  电量注入（异常④测试）改 BATTERY_DEFAULT
from plan_auditor import PlanAuditor  # noqa: E402

NAV_TIMEOUT = float(os.environ.get("NAV_TIMEOUT", "60"))
VLM_CMD = os.environ.get("VLM_CMD", "")

# ---------- 后台日志（final/logs/agent_serve.log） ----------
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

# 变更登记：审计日志落 G14 命名族（task8 原 LOG_PATH 为 G42 孪生口径，本文件不动其代码）
agent_loop.LOG_PATH = HERE / "logs" / "audit_log_G14.jsonl"

# ---------- 事件发布挂接（emit → ROS /agent/plan_events；桥赋时） ----------
_pub_events = None
_last_exec = {}      # exec 富化侧通道（T09 三件套）
_report_parts = {}


def ros_emit(event_type, payload):
    payload = dict(payload)
    if event_type == "exec":
        for k in ("reason", "image_path", "answer", "yolo", "consistent"):
            if k in _last_exec:
                payload.setdefault(k, _last_exec[k])
    if event_type == "report":
        payload["report_parts"] = _report_parts
    rec = {"type": event_type, **payload}
    if event_type == "audit" and not rec.get("ok"):
        log.warning("审计拒绝 → %s：%s", json.dumps(rec.get("call", {}), ensure_ascii=False)[:120],
                    str(rec.get("reason", ""))[:200])
    else:
        log.info("plan_event %s：%s", event_type,
                 json.dumps({k: v for k, v in rec.items() if k not in ("report_parts",)},
                            ensure_ascii=False)[:180])
    if _pub_events is not None:
        _pub_events.publish(String(data=json.dumps(rec, ensure_ascii=False)))


_orig_report_three_parts = agent_loop.report_three_parts


def report_three_parts_wrap(result, evidence, extra=None):
    parts = _orig_report_three_parts(result, evidence, extra)   # 保留控制台三段打印
    _report_parts.clear()
    _report_parts.update(parts)
    return parts


agent_loop.emit = ros_emit
agent_loop.report_three_parts = report_three_parts_wrap


# ---------- 执行器：navigate_to（Nav2 动作客户端，T04 语义） ----------
class NavigateExecutor:
    """send_goal_async＋轮询（主线程 spin 推进响应，工作线程不自行 spin）。"""

    def __init__(self, node):
        from nav2_msgs.action import NavigateToPose
        from rclpy.action import ActionClient
        from rclpy.action.client import GoalStatus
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
        """地图预检：越界/占据直接 FAILED＋原因（缺地图服务则跳过，标注）。"""
        if not self._map_cli.wait_for_service(timeout_sec=3.0):
            return True, "（/map_server/map 不可用，跳过预检）"
        from nav_msgs.srv import GetMap
        fut = self._map_cli.call_async(GetMap.Request())
        t0 = time.time()
        while not fut.done() and time.time() - t0 < 3.0:
            time.sleep(0.05)
        if not fut.done():
            return True, "（GetMap 超时，跳过预检）"
        om = fut.result().map
        cx = int(round((x - om.info.origin.position.x) / om.info.resolution))
        cy = int(round((y - om.info.origin.position.y) / om.info.resolution))
        if not (0 <= cx < om.info.width and 0 <= cy < om.info.height):
            return False, "目标超出地图边界"
        v = om.data[cy * om.info.width + cx]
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
        except (KeyError, TypeError, ValueError) as e:
            return {"ok": False, "reason": f"参数缺失/非法（{e}）——缺字段拒绝执行"}
        ok, why = self._precheck(x, y)
        if not ok:
            return {"ok": False, "reason": f"[navigate_to 预检] {why}"}
        if not self._cli.wait_for_server(timeout_sec=5.0):
            return {"ok": False, "reason": "[navigate_to] Nav2 动作服务不在线（5s）"}
        goal = self._Nav2.Goal()
        goal.pose.header.frame_id = "map"
        goal.pose.pose.position.x, goal.pose.pose.position.y = x, y
        import math
        goal.pose.pose.orientation.z = math.sin(theta / 2.0)
        goal.pose.pose.orientation.w = math.cos(theta / 2.0)
        self._estop.clear()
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


def capture_executor(call):
    """capture_and_describe → VLM_CMD 子进程（T09 三件套口径）。未配置＝如实 FAILED。"""
    if call.get("name") != "capture_and_describe":
        return {"ok": False, "reason": f"未知调用 {call.get('name')}"}
    q = call.get("arguments", {}).get("question", "")
    if not VLM_CMD:
        return {"ok": False, "reason": "VLM_CMD 未配置（拆封后接入：T09 vlm_client 路径＋问题占位 {q}）"}
    cmd = shlex.split(VLM_CMD.replace("{q}", q))
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "[capture] VLM 超时（40s）"}
    except FileNotFoundError as e:
        return {"ok": False, "reason": f"[capture] VLM_CMD 路径不存在（{e}）"}
    if r.returncode != 0:
        return {"ok": False, "reason": f"[capture] VLM 退出码 {r.returncode}: {r.stderr[:200]}"}
    try:
        obj = json.loads(r.stdout.strip().rsplit("\n", 1)[-1])
    except (json.JSONDecodeError, IndexError):
        return {"ok": False, "reason": "[capture] VLM 输出非 JSON（三件套缺）"}
    res = {"ok": True, "reason": f"回答 {len(str(obj.get('answer', '')))} 字"}
    for k in ("answer", "yolo", "consistent", "image_path"):
        if k in obj:
            res[k] = obj[k]
    return res


def say_executor(call):
    """say(text) → 模型自行拒绝/提示语（E06 缺陷修复 2026-12-17：此前未实现导致重规划超限）。
    文本经 exec 事件 reason 上链入卡片，不产生运动。"""
    if call.get("name") != "say":
        return {"ok": False, "reason": f"未知调用 {call.get('name')}"}
    text = str(call.get("arguments", {}).get("text", ""))[:200]
    return {"ok": True, "reason": f"say: {text}"}


SEMANTIC_MAP_PATH = HERE.parent / "task6_semanticmap" / "semantic_map_v1_G42.json"


def semantic_map_executor(call):
    """get_semantic_map → 读取语义地图当前内容（E02 缺陷修复 2026-12-17：此前未实现）。
    返回点位/物体/新鲜度摘要，供汇报证据；一次性规划下 LLM 主要靠 world_state。"""
    if call.get("name") != "get_semantic_map":
        return {"ok": False, "reason": f"未知调用 {call.get('name')}"}
    try:
        data = json.loads(SEMANTIC_MAP_PATH.read_text(encoding="utf-8"))
        waypoints = [f"{w['label']}({w['x']},{w['y']})" for w in data.get("waypoints", [])]
        objects = [f"{o['label']}({o['x']},{o['y']})state={o.get('state','?')}"
                   for o in data.get("objects", [])]
        summary = f"点位: {', '.join(waypoints)}; 物体: {', '.join(objects) or '无'}"
        return {"ok": True, "reason": f"[get_semantic_map] {summary}"[:300]}
    except Exception as e:
        return {"ok": False, "reason": f"[get_semantic_map] 读取失败（{type(e).__name__}: {e}）"}


def dispatch_executor(nav: NavigateExecutor):
    def executor(call):
        _last_exec.clear()
        name = call.get("name")
        if name == "navigate_to":
            res = nav(call)
        elif name == "capture_and_describe":
            res = capture_executor(call)
        elif name == "get_semantic_map":
            res = semantic_map_executor(call)
        else:
            res = say_executor(call)
        _last_exec.update(res)
        return res
    return executor


# ---------- 规划器 ----------
def make_planner(args, instruction):
    if args.plan_file:
        plan = json.loads(Path(args.plan_file).read_text(encoding="utf-8"))
        return agent_loop.FakePlanner([plan], repeat=False)

    def planner(feedback=None):
        ins = instruction if not feedback else f"{instruction}\n[上一次执行反馈] {feedback}"
        return agent_loop.llm_planner_fn(ins, args.temperature)
    return planner


# ---------- 驻场节点 ----------
def main():
    global _pub_events
    ap = argparse.ArgumentParser(description="状态机驻场（看板指令 → 五态机 → 真执行）")
    ap.add_argument("--dry-run", action="store_true", help="执行器只打印（孪生预演，P9 纪律）")
    ap.add_argument("--plan-file", help="预置 tool_calls JSON（跳过 LLM）")
    ap.add_argument("--temperature", type=float, default=0.2)
    args = ap.parse_args()

    rclpy.init()
    node = rclpy.create_node("agent_serve")
    _pub_events = node.create_publisher(String, "/agent/plan_events", 10)
    nav = NavigateExecutor(node)
    busy = threading.Event()
    # 电量注入（异常④测试专用）：BATTERY_PERCENT=14 起一次跑完即回基线；正常运行不设此变量
    if os.environ.get("BATTERY_PERCENT"):
        try:
            plan_auditor.BATTERY_DEFAULT = float(os.environ["BATTERY_PERCENT"])
            log.warning("电量注入：BATTERY_PERCENT=%s%%（异常④测试口径；跑完即回基线）",
                        os.environ["BATTERY_PERCENT"])
        except ValueError:
            log.warning("BATTERY_PERCENT 非数值，忽略（沿用默认 %.0f%%）",
                        plan_auditor.BATTERY_DEFAULT)

    def dry_executor(call):
        print(f"[EXECUTING·干跑] {call['name']}({json.dumps(call['arguments'], ensure_ascii=False)})")
        return {"ok": True}
    executor = dry_executor if args.dry_run else dispatch_executor(nav)

    def on_instruction(msg):
        text = msg.data.strip()
        if not text:
            return
        log.info("收到指令（%d 字）：%s", len(text), text[:80])
        if busy.is_set():
            log.info("忙碌：拒绝新指令")
            ros_emit("report", {"result": "忙碌", "reason": "正在执行上一指令，请稍后"})
            return
        busy.set()
        threading.Thread(target=run_task, args=(text,), daemon=True).start()

    def on_estop(msg):
        log.warning("收到急停：终止当前导航并冻结")
        ros_emit("audit", {"call": {"name": "estop"}, "ok": False,
                           "reason": "看板急停：终止当前导航并冻结"})
        nav.estop()

    def run_task(text):
        try:
            planner = make_planner(args, text)
            capture_required = any(w in text for w in ("找", "看", "拍照", "拍一张", "汇报看到了什么"))
            result = agent_loop.run_loop(planner, executor, PlanAuditor(),
                                         dry_run=args.dry_run, no_audit=False,
                                         replan_cap=agent_loop.MAX_REPLAN,
                                         capture_required=capture_required)
            log.info("任务出口：%s · 重规划 %d · 规划轮数 %d",
                     result.get("result"), result.get("replan_count", 0),
                     result.get("loop_count", 0))
        except Exception as e:   # 驻场不许死：异常＝如实报告，节点继续
            log.exception("任务异常：%s: %s", type(e).__name__, e)
            ros_emit("report", {"result": "异常", "reason": f"{type(e).__name__}: {e}"[:300]})
        finally:
            busy.clear()

    node.create_subscription(String, "/agent/instruction", on_instruction, 10)
    node.create_subscription(String, "/agent/estop", on_estop, 10)
    log.info("状态机驻场就绪 · %s · 订阅 /agent/instruction /agent/estop · 日志=%s",
             "干跑" if args.dry_run else "真执行", LOG_DIR / "agent_serve.log")
    rclpy.spin(node)


if __name__ == "__main__":
    main()
