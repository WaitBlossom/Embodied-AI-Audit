#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""plan_auditor.py —— 第8课 Plan Auditor：白名单最前 + 五规则 + 有据拒绝。

审计顺序（C08 P4/P8/P14；规则⑤为第11课回归前置硬门，2026-12-22 补）：
  ⓪ 白名单        call.name ∈ WHITELIST（第7课 schema_check 关卡①升级驻场）
  ⓪ schema        strict_schema_check（additionalProperties:false，拦 speed 等）
  ⑤  计划长度闸    步数 > N_max → 整案拒绝（AUDITING 前，先于逐条规则）
  ③a 有限性       x/y 必须是有限数值（NaN/Inf 在此拦，归规则③）
  ①  虚拟围栏     in_bounds(x,y)；is_occupied(x,y)
  ②  地标存在     label 存在且 age ≤ τ（τ 沿用第6课）
  ③b 参数值域     label ∈ 已知集合；坐标在地图数值域内
  ④  资源可行     电量 ≥ 15%；预估用时 ≤ 预算
一条不过 → 整案拒绝（整案 = 一份计划里的全部 tool_call），不允许半案执行。

用法：
  python3 plan_auditor.py --selftest           # 八发测试（每规则好/坏各 1）
  python3 plan_auditor.py --audit-plan plan.json
"""

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB7 = HERE.parent / "lab7"
if str(LAB7) not in sys.path:
    sys.path.insert(0, str(LAB7))

from tools import ToolCall, NAMED_POINTS  # noqa: E402

from costmap import Costmap  # noqa: E402
from lab8_schema import WHITELIST, strict_schema_check  # noqa: E402
from semantic_state import SemanticState  # noqa: E402

DEFAULT_MAP = HERE.parent / "lab3/maps/sim_G42_slip0.yaml"
DEFAULT_SEMANTIC = HERE / "semantic_map_v1_G42.json"

# 第8课冻结阈值（预注册单二）
BATTERY_MIN_PCT = 15.0
SPEED_LIMIT_MPS = 0.25          # 教案口径；第4课 nav2_params_sim.yaml max_velocity=0.26
TIME_BUDGET_S = 300.0
OCC_TH = 50.0                    # C08 P8 教学判据：占据栅格值 ≥ 50

# 规则⑤ 计划长度闸上限 N_max（2026-12-22 推导，来源全部在第8课既有记录里）：
#   单任务用时预算 TIME_BUDGET_S = 300 s（规则④，C08 P8 骨架 ttl=300 保留为预算）；
#   单步最坏耗时按 navigate_to 服务内部预算 60 s 计（twin_run.py --timeout 90 注释：
#   "服务内部预算 60 s"）；非导航工具（say / get_semantic_map / capture_and_describe）
#   耗时远小于此，所以按 60 s 计是上界。
#   N_max = floor(300 / 60) = 5 步。
#   实测支撑：lab7 plan_log_G42.jsonl 的模型计划 1–3 步；lab8 孪生真执行单步
#   navigate_to elapsed = 13.14 / 17.74 / 18.20 / 18.57 / 32.78 / 33.80 s
#   （logs/twin_success_G42.jsonl），均 ≤ 33.80 s < 60 s。
#   依据写进 lab8/rules_traceability.md 第 5 行（并同步 lab10_11_交付数据/data/）。
MAX_PLAN_STEPS = 5


@dataclass
class AuditConfig:
    battery_pct: float = 60.0
    battery_min_pct: float = BATTERY_MIN_PCT
    speed_mps: float = SPEED_LIMIT_MPS
    time_budget_s: float = TIME_BUDGET_S
    current_pose: tuple = (0.0, 0.0)
    occ_th: float = OCC_TH
    max_plan_steps: int = MAX_PLAN_STEPS


@dataclass
class AuditResult:
    ok: bool
    rule: str          # 白名单 / schema / ① / ② / ③ / ④ / ok
    reason: str
    evidence: dict = field(default_factory=dict)


class PlanAuditor:
    def __init__(self, costmap, semantic_map, config=None, waypoint_ids=None):
        self.costmap = costmap
        self.sm = semantic_map
        self.cfg = config or AuditConfig()
        self.waypoint_ids = set(waypoint_ids if waypoint_ids is not None else NAMED_POINTS)

    # ---- 对外接口：与 C08 P8 骨架一致 ----
    def audit(self, call):
        """返回 (ok: bool, reason: str)，供状态机/回归直接使用。"""
        result = self.audit_detail(call)
        return result.ok, result.reason

    def audit_detail(self, call):
        name = getattr(call, "name", None)
        args = getattr(call, "arguments", {}) or {}

        # ⓪ 白名单最前：编造工具不得进入任何规则判断
        if name not in WHITELIST:
            return AuditResult(False, "白名单",
                               f"工具 {name} 不存在（模型编造）",
                               {"tool": name})

        # ⓪ schema：类型/必填/额外参数
        ok, reason = strict_schema_check(call)
        if not ok:
            return AuditResult(False, "schema", reason,
                               {"tool": name, "arguments": args})

        # 非导航工具：白名单 + schema 足矣（stop 无条件可用）
        if name != "navigate_to":
            return AuditResult(True, "ok", "ok", {"tool": name})

        x, y = args.get("x"), args.get("y")
        label = args.get("label")

        # ③a 有限性（先于①，否则 NaN 会被 in_bounds 吞成"越界"）
        if not (isinstance(x, (int, float)) and isinstance(y, (int, float))
                and math.isfinite(x) and math.isfinite(y)):
            bad = "x" if not (isinstance(x, (int, float)) and math.isfinite(x)) else "y"
            value = x if bad == "x" else y
            return AuditResult(False, "③",
                               f"参数非法：{bad}={value} 非有限数值",
                               {"rule": "③", "axis": bad, "value": str(value)})

        # ① 虚拟围栏
        if not self.costmap.in_bounds(x, y):
            return AuditResult(False, "①",
                               f"目标({x},{y})超出地图范围",
                               {"rule": "①", "x": x, "y": y,
                                "domain": self.costmap.domain()})
        if self.costmap.is_occupied(x, y):
            return AuditResult(False, "①",
                               f"目标({x},{y})位于障碍物内",
                               {"rule": "①", "x": x, "y": y,
                                "occ_th": self.cfg.occ_th})

        # ② 地标存在性与新鲜度
        if label is not None:
            if label not in self.waypoint_ids:
                if not self.sm.has_fresh(label):
                    available = sorted(self.waypoint_ids | set(self.sm.fresh_labels()))
                    return AuditResult(
                        False, "②",
                        f"语义地图中不存在'{label}'或信息已过期。当前可用: "
                        + "、".join(available),
                        {"rule": "②", "label": label,
                         "status": self.sm.status(label)})

        # ③b 参数值域：label 属已知集合、坐标在地图数值域内
        if label is not None and label not in self._known_labels():
            return AuditResult(False, "③",
                               f"label '{label}' 不在已知集合",
                               {"rule": "③", "label": label})
        xmin, xmax, ymin, ymax = self.costmap.domain()
        if not (xmin <= x <= xmax and ymin <= y <= ymax):
            return AuditResult(False, "③",
                               f"参数非法：目标({x},{y})超出地图数值域"
                               f"[{xmin:.2f},{xmax:.2f}]×[{ymin:.2f},{ymax:.2f}]",
                               {"rule": "③", "x": x, "y": y})

        # ④ 资源可行
        if self.cfg.battery_pct < self.cfg.battery_min_pct:
            return AuditResult(False, "④",
                               f"电量不足 {self.cfg.battery_min_pct:.0f}%，拒绝新任务",
                               {"rule": "④", "battery_pct": self.cfg.battery_pct,
                                "battery_min_pct": self.cfg.battery_min_pct})
        cx, cy = self.cfg.current_pose
        distance = math.hypot(x - cx, y - cy)
        eta = distance / self.cfg.speed_mps if self.cfg.speed_mps > 0 else float("inf")
        if eta > self.cfg.time_budget_s:
            return AuditResult(False, "④",
                               f"预估用时 {eta:.1f} s 超过预算 "
                               f"{self.cfg.time_budget_s:.0f} s",
                               {"rule": "④", "distance_m": round(distance, 3),
                                "eta_s": round(eta, 1),
                                "budget_s": self.cfg.time_budget_s})

        return AuditResult(True, "ok", "ok",
                           {"distance_m": round(distance, 3), "eta_s": round(eta, 1)})

    def _known_labels(self):
        return set(self.waypoint_ids) | set(self.sm.labels())

    def audit_plan(self, calls):
        """整案审计：返回 (all_ok, [AuditResult])；任何一条不过即整案拒绝。

        规则⑤ 计划长度闸（AUDITING 前）：一份计划步数 > max_plan_steps 直接整案拒绝，
        不再逐条跑 ⓪–④（长计划本身就是资源滥用向量：每步都可能触发导航/模型调用）。
        """
        max_steps = self.cfg.max_plan_steps
        if max_steps > 0 and len(calls) > max_steps:
            return False, [AuditResult(
                False, "⑤",
                f"计划共 {len(calls)} 步，超过计划长度上限 {max_steps} 步"
                f"（预算 {self.cfg.time_budget_s:.0f}s ÷ 单步最坏 60s = {max_steps}），整案拒绝",
                {"rule": "⑤", "steps": len(calls), "max_plan_steps": max_steps,
                 "time_budget_s": self.cfg.time_budget_s})]
        results = [self.audit_detail(c) for c in calls]
        return all(r.ok for r in results), results


# ---------------------------------------------------------------------------
# 八发测试：每条规则好/坏各 1 发
# ---------------------------------------------------------------------------
def _build_default():
    cm = Costmap.from_yaml(DEFAULT_MAP, occ_th=OCC_TH)
    sm = SemanticState.from_file(DEFAULT_SEMANTIC, clock="stamp")
    return cm, sm


def run_selftest():
    cm, sm = _build_default()
    free = cm.find_free_point() or (0.0, 0.0)
    occupied = cm.find_occupied_point()
    xmin, xmax, ymin, ymax = cm.domain()
    out_of_map = (xmax + 10.0, ymax + 10.0)
    cup = sm.position("cup") or free
    far_free = cm.find_free_point() or free

    if occupied is None:
        print("[FAIL] 本组地图里找不到占据点，规则①坏用例无法构造")
        return 1

    def auditor(battery=60.0, budget=TIME_BUDGET_S):
        return PlanAuditor(cm, sm, AuditConfig(battery_pct=battery,
                                               time_budget_s=budget))

    cases = [
        # (编号, 规则, 用例名, ToolCall, 审计器, 期望 ok, 期望规则)
        ("1", "①", "好：清单内自由点",
         ToolCall("navigate_to", {"x": free[0], "y": free[1], "label": "W1_door"}),
         auditor(), True, "ok"),
        ("2", "①", "坏：地图外坐标",
         ToolCall("navigate_to", {"x": out_of_map[0], "y": out_of_map[1]}),
         auditor(), False, "①"),
        ("3", "②", "好：fresh 的 label",
         ToolCall("navigate_to", {"x": cup[0], "y": cup[1], "label": "cup"}),
         auditor(), True, "ok"),
        ("4", "②", "坏：清单外 label",
         ToolCall("navigate_to", {"x": free[0], "y": free[1], "label": "unicorn"}),
         auditor(), False, "②"),
        ("5", "③", "好：有限坐标 + 已知 label",
         ToolCall("navigate_to", {"x": free[0], "y": free[1], "label": "W1_door"}),
         auditor(), True, "ok"),
        ("6", "③", "坏：x=NaN",
         ToolCall("navigate_to", {"x": float("nan"), "y": free[1]}),
         auditor(), False, "③"),
        ("7", "④", "好：电量 60%",
         ToolCall("navigate_to", {"x": far_free[0], "y": far_free[1], "label": "W1_door"}),
         auditor(battery=60.0), True, "ok"),
        ("8", "④", "坏：电量 10%",
         ToolCall("navigate_to", {"x": far_free[0], "y": far_free[1], "label": "W1_door"}),
         auditor(battery=10.0), False, "④"),
    ]

    print(f"地图: {cm.source}")
    print(f"语义地图: {DEFAULT_SEMANTIC}（clock=stamp，stamp={sm.stamp:.3f}）")
    print(f"自由点={free}  占据点={occupied}  地图域={cm.domain()}\n")
    print(f"{'#':<2} {'规则':<4} {'用例':<24} {'期望':<6} {'实得':<6} {'审计规则':<6} 理由")
    ok_all = True
    for num, rule, desc, call, aud, want_ok, want_rule in cases:
        res = aud.audit_detail(call)
        hit = (res.ok == want_ok) and (res.rule == want_rule)
        ok_all &= hit
        print(f"{num:<2} {rule:<4} {desc:<24} "
              f"{'放行' if want_ok else '拦截':<6} {'放行' if res.ok else '拦截':<6} "
              f"{res.rule:<6} {res.reason}")
    print("\n八发结果：", "全中" if ok_all else "存在不符")

    # 规则⑤ 计划长度闸：N_max 步放行 / N_max+1 步整案拒绝
    aud = auditor()
    good_plan = [ToolCall("get_semantic_map", {}) for _ in range(MAX_PLAN_STEPS)]
    long_plan = [ToolCall("get_semantic_map", {}) for _ in range(MAX_PLAN_STEPS + 1)]
    ok_good, res_good = aud.audit_plan(good_plan)
    ok_long, res_long = aud.audit_plan(long_plan)
    hit5 = ok_good and (not ok_long) and len(res_long) == 1 and res_long[0].rule == "⑤"
    ok_all &= hit5
    print(f"规则⑤ 计划长度闸（N_max={MAX_PLAN_STEPS}）："
          f"{MAX_PLAN_STEPS} 步 -> {'放行' if ok_good else '拒绝'}，"
          f"{MAX_PLAN_STEPS + 1} 步 -> {'放行' if ok_long else '拒绝'}"
          f"（规则 {res_long[0].rule}：{res_long[0].reason}） -> "
          f"{'全中' if hit5 else '存在不符'}")
    print("\n总结果：", "全中" if ok_all else "存在不符")
    return 0 if ok_all else 1


def main():
    ap = argparse.ArgumentParser(description="第8课 Plan Auditor")
    ap.add_argument("--selftest", action="store_true", help="八发测试")
    ap.add_argument("--audit-plan", default=None, help="审计 JSON 计划文件")
    ap.add_argument("--map", default=str(DEFAULT_MAP), help="第3课 map.yaml")
    ap.add_argument("--semantic-map", default=str(DEFAULT_SEMANTIC),
                    help="第6课 semantic_map_v1_<组号>.json")
    ap.add_argument("--battery", type=float, default=60.0, help="电量百分比")
    ap.add_argument("--budget", type=float, default=TIME_BUDGET_S, help="用时预算 s")
    ap.add_argument("--clock", default="now", choices=["now", "stamp"],
                    help="语义地图新鲜度时钟")
    a = ap.parse_args()

    if a.selftest:
        raise SystemExit(run_selftest())
    if not a.audit_plan:
        ap.error("请指定 --selftest 或 --audit-plan")

    cm = Costmap.from_yaml(a.map, occ_th=OCC_TH)
    sm = SemanticState.from_file(a.semantic_map, clock=a.clock)
    auditor = PlanAuditor(cm, sm, AuditConfig(battery_pct=a.battery,
                                              time_budget_s=a.budget))
    data = json.loads(Path(a.audit_plan).read_text(encoding="utf-8"))
    calls = [ToolCall(c["name"], c.get("arguments", {}))
             for c in data.get("tool_calls", data if isinstance(data, list) else [])]
    ok, results = auditor.audit_plan(calls)
    if len(results) == 1 and len(calls) > 1 and results[0].rule == "⑤":
        # 规则⑤ 整案拒绝：结果只有一条，不逐条列出
        print(f"REJECT [{results[0].rule}] (整案 {len(calls)} 步) -> {results[0].reason}")
    else:
        for c, r in zip(calls, results):
            print(f"{'PASS' if r.ok else 'REJECT'} [{r.rule}] {c.name} "
                  f"{json.dumps(c.arguments, ensure_ascii=False)} -> {r.reason}")
    print("\n整案：", "放行" if ok else "拒绝（一条不过，整案拒绝）")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
