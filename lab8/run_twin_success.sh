#!/bin/bash
# 孪生真执行链：成功链录屏用一键脚本（G42）
set +u
source /opt/ros/humble/setup.bash
source /home/lr/ros2_ws/install/setup.bash          # lesson4_msgs/srv/NavigateTo
source /home/lr/ProjectLab/lab4/nav2_ws_src/install/setup.bash
source /home/lr/ProjectLab/lab7/set_env.sh

cd /home/lr/ProjectLab/lab8
echo "===== ROS graph preflight ====="
timeout 6 ros2 service list | grep -x '/navigate_to_twin' || echo "MISSING /navigate_to_twin"
timeout 6 ros2 service type /navigate_to_twin 2>&1
timeout 6 ros2 action info /navigate_to_pose 2>&1 | grep -E 'Action servers|/bt_navigator'

echo "===== start twin run ====="
timeout 300 python3 twin_run.py \
  --execute --live --ros \
  --instruction "去实验台" \
  --waypoints waypoints_twin.yaml \
  --map /home/lr/sim_ops/map_gt.yaml \
  --semantic-map semantic_map_v1_G42.json \
  --current-pose 1.97,6.02 \
  --battery 60 \
  --timeout 90 \
  --service-name /navigate_to_twin \
  --log logs/twin_success_G42.jsonl
rc=$?
echo "===== twin_run exit=$rc ====="
exit $rc
