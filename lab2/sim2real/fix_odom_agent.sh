#!/bin/bash
# 修复 /odom 收不到：重启 agent（清状态）+ 复位板子（重建会话）
source /opt/ros/humble/setup.bash
source /home/lr/microros_ws/install/setup.bash 2>/dev/null

echo "=== 1) 停止旧 agent ==="
pkill -9 -f micro_ros_agent 2>/dev/null
sleep 2
echo "  已停止"

echo
echo "=== 2) 复位板子（esptool 通过 udev 别名）==="
export IDF_SKIP_CHECK_SUBMODULES=1
cd /home/lr/esp/esp-idf
export IDF_TOOLS_PATH=/home/lr/.espressif
source ./export.sh >/dev/null 2>&1
python "$IDF_PATH/components/esptool_py/esptool/esptool.py" \
  --chip esp32s3 -p /dev/robot_mcu --before=default_reset --after=hard_reset \
  flash_id 2>&1 | tail -3

echo
echo "=== 3) 启动新 agent ==="
nohup /home/lr/microros_ws/install/micro_ros_agent/lib/micro_ros_agent/micro_ros_agent \
    serial --dev /dev/robot_mcu --baudrate 460800 -v4 > /tmp/agent_mcu.log 2>&1 &
echo "  agent pid: $!"

echo
echo "=== 4) 等待会话建立（板子每秒自动 ping 重连）==="
for i in $(seq 1 20); do
  sleep 1
  if grep -q 'session established' /tmp/agent_mcu.log 2>/dev/null; then
    echo "  ✓ 第 ${i}s 会话建立"
    break
  fi
  [ $i -eq 20 ] && echo "  ! 20s 内未建立会话"
done

echo
echo "=== 5) 检查话题 ==="
timeout 6 ros2 topic list 2>&1

echo
echo "=== 6) agent 日志尾部 ==="
tail -5 /tmp/agent_mcu.log
