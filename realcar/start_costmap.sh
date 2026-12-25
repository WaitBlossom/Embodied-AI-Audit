#!/bin/bash
# start_costmap.sh —— 起实车局部代价地图（静态 /arena_map + 实时 /scan_ros 障碍 + 膨胀）
# 独立节点固定名 /costmap/costmap，发布 /costmap/costmap（RViz 看这个）；需先 configure/activate
# 前置：slam/tf（map->odom->base_footprint）、static_map_pub(/arena_map)、板子/scan_ros 在线
set +u
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-20}
DIR=/home/lr/ProjectLab/realcar
for p in $(pgrep -f 'nav2_costmap_2d'); do kill "$p" 2>/dev/null; done
sleep 1
setsid nohup ros2 run nav2_costmap_2d nav2_costmap_2d --ros-args \
  --params-file "$DIR/nav2_costmap_realcar.yaml" \
  > /tmp/nav2_costmap.log 2>&1 < /dev/null &
sleep 4
ros2 lifecycle set /costmap/costmap configure 2>&1 | tail -1
ros2 lifecycle set /costmap/costmap activate 2>&1 | tail -1
sleep 2
pgrep -af 'nav2_costmap_2d' | grep -v pgrep | cut -c1-100
echo "== topics"; timeout 5 ros2 topic list 2>/dev/null | grep costmap
echo "== log"; tail -n 5 /tmp/nav2_costmap.log | cut -c1-180
