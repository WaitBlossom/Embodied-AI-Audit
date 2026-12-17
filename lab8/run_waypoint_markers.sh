#!/bin/bash
# 在 RViz 里叠加显示 waypoints_twin.yaml 的 8 个标定点
set +u
source /opt/ros/humble/setup.bash
cd /home/lr/ProjectLab/lab8
exec python3 waypoint_markers.py \
  --waypoints waypoints_twin.yaml \
  --map /home/lr/sim_ops/map_gt.yaml \
  --label-mode "${LABEL_MODE:-id}"
