#!/bin/bash
set +u
source /opt/ros/humble/setup.bash
source /home/lr/ProjectLab/lab4/nav2_ws_src/install/setup.bash
pkill -f 'navigate_to_service navigate_to_service' 2>/dev/null
sleep 1
nohup ros2 run navigate_to_service navigate_to_service \
  --ros-args -r /navigate_to:=/navigate_to_twin \
  > /tmp/lab4_nav_to.log 2>&1 &
sleep 4
echo "--- process ---"
pgrep -af 'navigate_to_service navigate_to_service' || true
echo "--- log ---"
tail -20 /tmp/lab4_nav_to.log
echo "--- service type ---"
timeout 8 ros2 service type /navigate_to_twin 2>&1
