#!/bin/bash
# 录屏②：三条注入计划的审计拦截（不执行、不动机器人）
set +u
source /opt/ros/humble/setup.bash
source /home/lr/ProjectLab/lab4/nav2_ws_src/install/setup.bash
cd /home/lr/ProjectLab/lab8

run_case() {
  local instruction="$1" battery="$2" log="$3"
  echo "########## ${instruction} (battery=${battery}) ##########"
  timeout 90 python3 twin_run.py --audit-only --ros \
    --fixture fixtures/twin_reject.json \
    --instruction "${instruction}" \
    --waypoints waypoints_twin.yaml \
    --map /home/lr/sim_ops/map_gt.yaml \
    --semantic-map semantic_map_v1_G42.json \
    --current-pose 2.018,2.19 \
    --battery "${battery}" \
    --log "logs/${log}"
  echo "########## exit=$? ##########"
}

run_case "孪生审计拦截演示" 60 twin_reject_G42.jsonl
run_case "孪生规则四拦截演示" 10 twin_reject_battery_G42.jsonl
run_case "孪生规则二拦截演示" 60 twin_reject_label_G42.jsonl
