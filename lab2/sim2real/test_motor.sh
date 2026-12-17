#!/bin/bash
# test_motor.sh — 电机逐个动作测试（⚠️ 请先架空车轮！）
export ROS_DOMAIN_ID=0
source /opt/ros/humble/setup.bash

echo "=========================================="
echo "  电机测试（请先架空车轮，注意安全）"
echo "=========================================="
echo

if ! timeout 3 ros2 topic list 2>/dev/null | grep -q '^/cmd_vel$'; then
  echo "✗ /cmd_vel 不存在，请先启动 agent：run_agent_mcu.sh"
  exit 1
fi

pub() {   # $1=描述  $2=vx  $3=wz  $4=秒数
  echo ">>> $1  (vx=$2, wz=$3, ${4}s)"
  timeout "$4" ros2 topic pub -r 10 /cmd_vel geometry_msgs/msg/Twist \
    "{linear: {x: $2, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: $3}}" \
    >/dev/null 2>&1
  # 停 0.5s
  timeout 1 ros2 topic pub -1 /cmd_vel geometry_msgs/msg/Twist \
    "{linear: {x: 0.0}, angular: {z: 0.0}}" >/dev/null 2>&1
  echo "    （已停）"
  sleep 1
}

pub "1. 前进（左轮+右轮正转）"     0.35  0.0  2
pub "2. 后退（双轮反转）"         -0.35  0.0  2
pub "3. 原地左转（左轮反/右轮正）"  0.0   0.8  2
pub "4. 原地右转（左轮正/右轮反）"  0.0  -0.8  2
pub "5. 前进慢速（20% 占空比）"     0.10  0.0  3

echo
echo "========== 测试结束 =========="
echo
echo "观察结论对照："
echo "  · 车轮都转、方向正确        → ✅ 电机与驱动正常，可做实验"
echo "  · 完全不转                  → 查硬件：电机电源/驱动板使能/接线"
echo "  · 只有部分轮转              → 查该路接线（M1~M4）"
echo "  · 方向相反                  → 交换该电机的 A/B 引脚宏（MxA/MxB）"
echo "  · 低速不转、高速才转        → 死区补偿需调整（MOTOR_DUTY_MIN）"
echo "  · 转但抖动/异响             → PWM 频率问题（当前 25kHz）"
echo
echo "硬件排查清单："
echo "  1) 小车电源开关是否打开？电池是否有电？（测驱动板 VM 电压）"
echo "  2) 驱动板（TB6612/DRV8833/L298）的 VCC/VM/STBY(使能) 是否正常？"
echo "  3) GPIO 4/5/15/16/9/10/13/14 与驱动板接线是否对应 M1~M4？"
echo "  4) 共地：ESP32 GND 与驱动板 GND 是否相连？"
