#!/bin/bash
# run_real_hw.sh — 实车侧实验（真实硬件）
# 用法：bash run_real_hw.sh calib    # 步骤2a 标定：原地转 1800°
#       bash run_real_hw.sh check    # 步骤2b 复测：原地转 90°
#       bash run_real_hw.sh seq      # 步骤5  主序列（需跑 3 次）
set -e

MODE=${1:-seq}
OUT=/home/lr/sim2real
SC=/mnt/d/DeepseekHarness/three/sim2real
mkdir -p $OUT

echo "=========================================="
echo " 实车侧实验 · 模式: $MODE"
echo "=========================================="

# ---- 1) 设备自检 ----
if [ ! -L /dev/robot_mcu ]; then
  echo "✗ /dev/robot_mcu 不存在 —— 实车未接入或 udev 未生效"
  echo "  请先：usbipd attach（两个 CP210x）→ 检查 udev 别名"
  exit 1
fi
echo "✓ 设备别名就绪: /dev/robot_mcu -> $(readlink /dev/robot_mcu)"

# ---- 2) 确保 agent 在跑 ----
source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash 2>/dev/null

# ESP-IDF 环境（自愈复位板子时用 esptool）
export IDF_SKIP_CHECK_SUBMODULES=1
if [ -f /home/lr/esp/esp-idf/export.sh ]; then
  cd /home/lr/esp/esp-idf && export IDF_TOOLS_PATH=/home/lr/.espressif
  source ./export.sh >/dev/null 2>&1
  cd - >/dev/null
fi

if ! pgrep -f micro_ros_agent >/dev/null; then
  echo "启动 agent..."
  nohup /home/lr/microros_ws/install/micro_ros_agent/lib/micro_ros_agent/micro_ros_agent \
      serial --dev /dev/robot_mcu --baudrate 460800 -v4 > /tmp/agent_mcu.log 2>&1 &
  sleep 6
fi
echo "✓ agent 运行中"

# ---- 3) 等 /odom（失败则自动修复：重启 agent + 复位板子）----
ODOM_OK=0
for attempt in 1 2; do
  for i in $(seq 1 12); do
    if timeout 3 ros2 topic list 2>/dev/null | grep -q '^/odom$'; then
      echo "✓ /odom 就绪"
      ODOM_OK=1
      break
    fi
    sleep 1
  done
  [ $ODOM_OK -eq 1 ] && break

  if [ $attempt -eq 1 ]; then
    echo "! 未收到 /odom，自动修复（重启 agent + 复位板子）..."
    pkill -9 -f micro_ros_agent 2>/dev/null; sleep 2
    # 复位板子（板子固件会每秒自动 ping 重连）
    python "$IDF_PATH/components/esptool_py/esptool/esptool.py" \
        --chip esp32s3 -p /dev/robot_mcu --before=default_reset --after=hard_reset \
        flash_id >/dev/null 2>&1 || true
    nohup /home/lr/microros_ws/install/micro_ros_agent/lib/micro_ros_agent/micro_ros_agent \
        serial --dev /dev/robot_mcu --baudrate 460800 -v4 > /tmp/agent_mcu.log 2>&1 &
    echo "  agent 已重启，等待会话重建..."
    sleep 5
  fi
done

if [ $ODOM_OK -eq 0 ]; then
  echo "✗ 仍无 /odom。排查建议："
  echo "   1) 先确认板子在发数据：tail -20 /tmp/agent_mcu.log   （找 session established）"
  echo "   2) 检查 agent 是否在等串口：grep 'Serial port not found' /tmp/agent_mcu.log"
  echo "   3) 不要用 cat 读 /dev/robot_mcu（会抢占串口、破坏会话）"
  echo "   4) 手动修复：bash /mnt/d/DeepseekHarness/three/tests/fix_odom_agent.sh"
  exit 1
fi

# ---- 4) 执行 ----
TS=$(date +%H%M%S)
case "$MODE" in
  calib)
    echo
    echo ">>> 原地转 1800°（5 圈）—— 请用记号笔标出起点朝向！"
    python3 $SC/sim2real_real.py --mode calib --out $OUT/hw_calib_$TS.json
    echo
    echo ">>> 下一步（人工）：量出实测转角 θ_real（度），计算"
    echo "      W_eff = CAR_WHEEL_BASE × 1800 / θ_real"
    ;;
  check)
    echo
    echo ">>> 原地转 90°（复测标定效果）"
    python3 $SC/sim2real_real.py --mode check --out $OUT/hw_check90_$TS.json
    ;;
  seq)
    echo
    echo ">>> 主序列：直行 1.0m → 停 1s → 左转 90° → 直行 0.5m"
    echo ">>> 结束后请：先拍照 → 卷尺量终点 → 量角器量朝向"
    python3 $SC/sim2real_real.py --mode seq --out $OUT/hw_run_$TS.json
    ;;
  *)
    echo "未知模式: $MODE （可选 calib|check|seq）"; exit 1;;
esac

echo
echo "✓ 完成，数据 → $OUT/hw_*_$TS.json"
