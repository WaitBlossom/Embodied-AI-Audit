#!/bin/bash
# 重启“点位标注 + 录屏 RViz”（只影响 twin_visual 那个 RViz 窗口）
set +u
source /opt/ros/humble/setup.bash
cd /home/lr/ProjectLab/lab8

LABEL_MODE="${LABEL_MODE:-id}"
pkill -f 'python3 waypoint_markers.py' 2>/dev/null
# 按进程名精确匹配，连“不带 -d 的旧 RViz 窗口”一起清掉，避免看错窗口
pkill -x rviz2 2>/dev/null
sleep 1

python3 make_twin_rviz_config.py \
  --base /home/lr/sim_ops/lesson3_mapping.rviz \
  --out twin_visual.rviz >/dev/null

nohup python3 waypoint_markers.py \
  --waypoints waypoints_twin.yaml \
  --map /home/lr/sim_ops/map_gt.yaml \
  --label-mode "${LABEL_MODE}" > /tmp/waypoint_markers.log 2>&1 &
sleep 2

nohup rviz2 -d twin_visual.rviz > /tmp/rviz_twin.log 2>&1 &
sleep 8

echo "marker: $(pgrep -fc 'python3 waypoint_markers.py') 个进程"
echo "rviz:   $(pgrep -fc 'rviz2 -d twin_visual.rviz') 个进程"
tail -2 /tmp/waypoint_markers.log
