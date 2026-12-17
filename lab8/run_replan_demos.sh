#!/bin/bash
# 录屏③：一次重规划后成功 / 重规划超限
set +u
source /opt/ros/humble/setup.bash
source /home/lr/ProjectLab/lab7/set_env.sh
source /home/lr/ProjectLab/lab4/nav2_ws_src/install/setup.bash
cd /home/lr/ProjectLab/lab8

echo "########## 先把车开回 W8_home (1.97,6.02) ##########"
timeout 120 ros2 service call /navigate_to_twin \
  navigate_to_interfaces/srv/NavigateTo \
  "{x: 1.97, y: 6.02, theta: 0.0}" 2>&1 | tail -3

echo "########## fail-first: 一次重规划后成功 ##########"
timeout 240 python3 twin_run.py --execute --live --ros --fail-first \
  --instruction "去实验台" \
  --waypoints waypoints_twin.yaml \
  --map /home/lr/sim_ops/map_gt.yaml \
  --semantic-map semantic_map_v1_G42.json \
  --current-pose 1.97,6.02 \
  --battery 60 --timeout 90 \
  --service-name /navigate_to_twin \
  --log logs/twin_replan1_G42.jsonl
echo "########## fail-first exit=$? ##########"

echo "########## fail-always: 重规划超限 ##########"
timeout 120 python3 twin_run.py --execute --live --ros --fail-always \
  --instruction "去实验台" \
  --waypoints waypoints_twin.yaml \
  --map /home/lr/sim_ops/map_gt.yaml \
  --semantic-map semantic_map_v1_G42.json \
  --current-pose 2.02,2.19 \
  --battery 60 --timeout 90 \
  --service-name /navigate_to_twin \
  --log logs/twin_replan_limit_G42.jsonl
echo "########## fail-always exit=$? ##########"
