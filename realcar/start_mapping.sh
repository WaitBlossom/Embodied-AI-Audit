#!/bin/bash
# start_mapping.sh —— 实车在线建图：时钟桥 + TF 广播 + slam_toolbox
# 用法（WSL 里，domain 20）：
#   bash /home/lr/ProjectLab/realcar/start_mapping.sh
set +u
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20
DIR=/home/lr/ProjectLab/realcar

# 清理旧进程（bracket 写法避免 pkill 自匹配）
pkill -f 'clock_bridge[.]py' 2>/dev/null
pkill -f 'tf_broadcaster[.]py' 2>/dev/null
pkill -f 'async_slam_toolbox_nod[e]' 2>/dev/null
sleep 1

# 1) 时钟桥：/odom /scan -> /odom_ros /scan_ros（ROS 时间戳）
setsid nohup python3 "$DIR/clock_bridge.py" > /tmp/clock_bridge.log 2>&1 < /dev/null &
sleep 1

# 2) TF 广播（订 /odom_ros）
setsid nohup python3 "$DIR/tf_broadcaster.py" > /tmp/tf_broadcaster.log 2>&1 < /dev/null &
sleep 1

# 3) slam_toolbox（订 /scan_ros）
setsid nohup ros2 run slam_toolbox async_slam_toolbox_node --ros-args \
  --params-file "$DIR/mapper_params_online_async.yaml" \
  > /tmp/slam_toolbox.log 2>&1 < /dev/null &
sleep 5

echo "=== 进程 ==="
pgrep -af 'clock_bridge|tf_broadcaster|async_slam_toolbox' | grep -v pgrep
echo "=== 关键话题 ==="
ros2 topic list 2>/dev/null | grep -E '^/(scan|scan_ros|map|odom|odom_ros)$'
