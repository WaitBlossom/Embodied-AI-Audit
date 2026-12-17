#!/bin/bash
set +u
source /opt/ros/humble/setup.bash
source /home/lr/ProjectLab/lab4/nav2_ws_src/install/setup.bash 2>/dev/null
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0}

echo "===== ROS_DOMAIN_ID=$ROS_DOMAIN_ID ====="
echo "===== nodes ====="
timeout 8 ros2 node list 2>/dev/null | sort
echo "===== topics (key) ====="
timeout 8 ros2 topic list 2>/dev/null | grep -E '^/(map|scan|odom|cmd_vel|plan|amcl_pose|tf|tf_static|robot_truth|navigate_to)' | sort
echo "===== services ====="
timeout 8 ros2 service list 2>/dev/null | grep -E 'navigate_to|map_server/.*map|amcl' | sort
echo "===== actions ====="
timeout 8 ros2 action list 2>/dev/null | sort
echo "===== publisher counts ====="
for t in /map /scan /odom /cmd_vel /amcl_pose /tf; do
  c=$(timeout 5 ros2 topic info "$t" 2>/dev/null | grep -m1 'Publisher count' | tr -d ' ')
  printf '%-14s %s\n' "$t" "${c:-none}"
done
echo "===== lifecycle map_server ====="
timeout 5 ros2 lifecycle get /map_server 2>&1
echo "===== lifecycle amcl ====="
timeout 5 ros2 lifecycle get /amcl 2>&1
echo "===== latest /map info ====="
timeout 8 ros2 topic echo /map --once --field info 2>/dev/null | head -30
echo "===== tf map->base_link ====="
timeout 8 ros2 run tf2_ros tf2_echo map base_link 2>&1 | head -15
