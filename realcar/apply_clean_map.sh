#!/bin/bash
# apply_clean_map.sh —— 用历史建图生成的干净地图替换 /arena_map，并重启代价地图/更新 RViz 显示
set +u
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-20}
export DISPLAY=:0
cd ~/ProjectLab/realcar
rm -f maps/realcar_map_clean_m0.* maps/realcar_map_clean_m1.*
python3 build_map_from_history.py --in-pgm maps/realcar_map_latest.pgm --out-pgm maps/realcar_map_clean.pgm | tail -12
python3 - <<'EOF'
from PIL import Image
import numpy as np
p = "/home/lr/ProjectLab/realcar/maps/realcar_map_clean.pgm"
d = open(p, "rb").read(); i = 0; t = []
while len(t) < 4:
    while d[i:i+1].isspace(): i += 1
    s = i
    while not d[i:i+1].isspace(): i += 1
    t.append(d[s:i])
i += 1
w, h = int(t[1]), int(t[2])
a = np.frombuffer(d[i:i+w*h], dtype=np.uint8).reshape(h, w)
Image.fromarray(a, "L").resize((w*4, h*4), Image.NEAREST).save("/mnt/d/ClaudeCode/projects/ProLab/maps/realcar_map_clean_preview.png")
print("preview saved", w, h)
EOF
echo "== restart static_map_pub with clean map"
for p in $(pgrep -f 'static_map_pu[b].py'); do kill "$p" 2>/dev/null; done
sleep 0.5
setsid nohup python3 static_map_pub.py --yaml maps/realcar_map_clean.yaml --topic /arena_map > /tmp/static_map_pub.log 2>&1 < /dev/null &
sleep 2
tail -n 2 /tmp/static_map_pub.log
echo "== restart costmap"
bash start_costmap.sh | tail -6
echo "== restart rviz"
for p in $(pgrep -f 'rviz2 .*arena_view[.]rviz'); do kill "$p" 2>/dev/null; done
sleep 1
setsid nohup rviz2 -d /home/lr/ProjectLab/realcar/arena_view.rviz > /tmp/rviz_arena.log 2>&1 < /dev/null &
sleep 7
pgrep -af 'rviz2' | grep -v pgrep | cut -c1-80
grep -E 'create a map' /tmp/rviz_arena.log | tail -4
