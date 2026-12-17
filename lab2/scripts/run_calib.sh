#!/bin/bash
# run_calib.sh — 原地转 1800°（5 圈）标定有效轮距
#
# 2026-10-13 更新：
#   · turn() 已修滑行缺陷（提前刹车 + 残差闭环修正），结束时 odom 会被拉回 1800°
#   · calib 的 wz 指令已从 1.5 降到 0.35（打滑更小，约 30s 转完）
#   · 因此现场**只需量残角**，整圈数一定是 5
# 现场先贴好"起始朝向"标记再跑这个脚本。
set +u
L2=/home/lr/ProjectLab/lab2
OUT=$L2/data/real_calib_20261013_run3.json
mkdir -p $L2/data
source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash
export ROS_DOMAIN_ID=0

echo "=== agent 活着吗 ==="
pgrep -af "micro_ros[_]agent" >/dev/null && echo "  ok" || { echo "  ✗ agent 没跑, 先跑 agent_and_enc_test.sh"; exit 1; }

echo
echo "=== /odom 有没有数据 ==="
timeout 5 ros2 topic echo /odom --once 2>&1 | head -8

echo
echo "=== 开始 calib (1800°, wz=0.35, 约 30s) ==="
echo "    ⚠️ 车会转 5 圈，人不要挡路；起始朝向的标记贴好了吗？"
cd /home/lr/sim2real
python3 sim2real_real.py --mode calib --out $OUT 2>&1 | tail -30

echo
echo "=== 产物 ==="
ls -l $OUT 2>&1
echo
echo "=== 拆解 ==="
python3 $L2/scripts/analyze_calib.py $OUT 2>&1

echo
echo "=== 下一步（人工）==="
echo "  1. 量起始标记 → 车头最终朝向的夹角 = 残角 θ_r（小角度，带符号）"
echo "  2. python3 /home/lr/sim2real/calib_calc.py --json $OUT --residual <θ_r>"
echo "  3. 按输出的 W_eff 回填 s2_esp32_usb/main/main.c:85 的 CAR_WHEEL_BASE"
