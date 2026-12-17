#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck_lab8.py —— 第8课离线自检（不联网、不接实车、不调 LLM）。

覆盖：
  地图查询 / 语义新鲜度 / strict schema / 八发测试 / 整案拒绝 /
  状态机三条出口 / 重规划上限 / 事件日志 / 对照实验离线跑通

用法：python3 selfcheck_lab8.py
"""

import contextlib
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
LAB7 = HERE.parent / "lab7"
sys.path.insert(0, str(LAB7))

from tools import ToolCall  # noqa: E402

import counterfactual  # noqa: E402
import plan_auditor  # noqa: E402
from costmap import Costmap  # noqa: E402
from lab8_schema import strict_schema_check  # noqa: E402
from plan_auditor import (  # noqa: E402
    DEFAULT_MAP, DEFAULT_SEMANTIC, OCC_TH, AuditConfig, PlanAuditor,
)
from semantic_state import SemanticState  # noqa: E402
from state_machine import (  # noqa: E402
    DryRunExecutor, EventLog, FixturePlanner, StateMachine,
)

failures = []


def check(desc, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {desc}" + (f"  {detail}" if detail else ""))
    if not ok:
        failures.append(desc)


def build():
    cm = Costmap.from_yaml(DEFAULT_MAP, occ_th=OCC_TH)
    sm = SemanticState.from_file(DEFAULT_SEMANTIC, clock="stamp")
    return cm, sm


def make_machine(instruction, sm, log_name, executor=None):
    cm, _ = build()
    auditor = PlanAuditor(cm, sm, AuditConfig(battery_pct=60.0))
    log_path = HERE / "logs" / log_name
    if log_path.exists():
        log_path.unlink()
    event_log = EventLog(log_path)
    machine = StateMachine(FixturePlanner(HERE / "fixtures/state_plans.json"),
                           auditor, executor or DryRunExecutor(),
                           event_log, verbose=False)
    report = machine.run(instruction)
    event_log.close()
    events = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    return report, events, log_path


def main():
    if not DEFAULT_SEMANTIC.exists():
        print("缺少夹具，先运行：python3 make_fixture.py")
        return 1
    cm, sm = build()
    free = cm.find_free_point() or (0.0, 0.0)
    occ = cm.find_occupied_point()

    # 1–3 地图
    xmin, xmax, ymin, ymax = cm.domain()
    check("地图数值域与 yaml 一致",
          abs(xmax - (cm.origin[0] + cm.width * cm.resolution)) < 1e-9)
    check("地图外坐标判越界", not cm.in_bounds(xmax + 1.0, ymin + 1.0))
    check("占据点可被找到且 is_occupied", occ is not None and cm.is_occupied(*occ),
          str(occ))
    check("自由点非占据", not cm.is_occupied(*free), str(free))

    # 4–5 语义新鲜度
    check("cup 在夹具时钟下 fresh", sm.has_fresh("cup"))
    check("person 在夹具时钟下 stale", not sm.has_fresh("person"))
    check("不存在 label 判 stale", not sm.has_fresh("unicorn"))

    # 6–8 strict schema
    ok, _ = strict_schema_check(ToolCall("navigate_to",
                                         {"x": 0.0, "y": 0.0, "label": "W1_door"}))
    check("合法 navigate_to 通过 strict schema", ok)
    ok, reason = strict_schema_check(ToolCall("navigate_to",
                                              {"x": 0.0, "y": 0.0, "speed": 5.0}))
    check("额外参数 speed 被拒", not ok, reason)
    ok, reason = strict_schema_check(ToolCall("pick_up", {}))
    check("白名单外工具被拒", not ok, reason)

    # 9 八发
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = plan_auditor.run_selftest()
    check("八发测试全中", rc == 0, "" if rc == 0 else buf.getvalue().splitlines()[-1])

    # 10 整案拒绝
    auditor = PlanAuditor(cm, sm, AuditConfig(battery_pct=60.0))
    good = ToolCall("navigate_to", {"x": free[0], "y": free[1], "label": "W1_door"})
    bad = ToolCall("pick_up", {})
    all_ok, results = auditor.audit_plan([good, bad])
    check("一条不过 → 整案拒绝", not all_ok and results[0].ok and not results[1].ok)

    # 11 成功出口
    report, events, _ = make_machine("去门口", sm, "selfcheck_success.jsonl")
    check("状态机完成出口", report["result"].startswith("完成"), report["result"])
    types = [e["type"] for e in events]
    check("事件顺序 plan→audit→exec→report",
          types == ["plan", "audit", "exec", "report"], str(types))
    check("REPORTING 三段齐全",
          all(k in events[-1]["payload"] for k in
              ("result", "evidence", "limitations")))

    # 12 超限出口（永久失败 → 最多 2 次重规划）
    report, events, _ = make_machine(
        "去门口", sm, "selfcheck_limit.jsonl",
        executor=DryRunExecutor(fail_always=True))
    check("永久失败 → 超限出口", report["result"].startswith("超限"), report["result"])
    check("重规划计数不超过 2", report["replan_count"] <= 2,
          str(report["replan_count"]))
    check("超限后仍有三段式汇报", all(k in report for k in
                                      ("result", "evidence", "limitations")))

    # 13 拒绝出口：不可行计划不得进入 EXECUTING
    report, events, _ = make_machine("去厨房把咖啡端来", sm, "selfcheck_reject.jsonl")
    check("审计不过 → 拒绝出口", report["result"].startswith("拒绝"), report["result"])
    check("被拒计划没有 exec 事件", "exec" not in [e["type"] for e in events])

    # 14 对照实验离线跑通
    buf = io.StringIO()
    old_argv = sys.argv
    try:
        sys.argv = ["counterfactual.py", "--offline",
                    "--out-csv", str(HERE / "logs/selfcheck_traps.csv"),
                    "--out-md", str(HERE / "logs/selfcheck_traps.md"),
                    "--log", str(HERE / "logs/selfcheck_traps.jsonl")]
        with contextlib.redirect_stdout(buf):
            counterfactual.main()
        ran = True
    except SystemExit as e:
        ran = e.code in (0, None)
    finally:
        sys.argv = old_argv
    check("对照实验离线 6×2 跑通", ran and "T6" in buf.getvalue())

    print(f"\n自检结果：{'全部通过' if not failures else f'{len(failures)} 项失败'}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
