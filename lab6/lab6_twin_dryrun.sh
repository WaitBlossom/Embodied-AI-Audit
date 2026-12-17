#!/bin/bash
# lab6 孪生侧 ROS 干跑：验证 semantic_mapper + det_inject 整条 ROS 链（不接相机/模型/实车）。
# 产物带"演练"字样，仅用于验证链路，不得当实测填报。
set +u
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20
cd ~/ProjectLab/lab6

OUT="${1:-semantic_map_v1_G42_演练.json}"
rm -f "$OUT"

python3 semantic_mapper.py --pose-source fixed --fixed-pose 1.0 2.0 0.0 \
    --fx 554.3 --cx 320 --conf-th 0.5 --out "$OUT" --period 1.0 &
MAPPER=$!
sleep 2

python3 det_inject.py --u 320 --label cup      --conf 0.90
sleep 0.5
python3 det_inject.py --u 220 --label bottle   --conf 0.85
sleep 0.5
python3 det_inject.py --u 320 --label cup      --conf 0.88   # 重复 cup → 应合并 n_obs=2
sleep 0.5
python3 det_inject.py --u 420 --label backpack --conf 0.80
sleep 2

kill "$MAPPER" 2>/dev/null
sleep 0.5
echo "===== 产物 $OUT ====="
cat "$OUT"
