# realcar —— 实车（G42）建图 / 代价地图 / 标定 工具包

实车：四电机差速底盘（ESP32-S3 WiFi 固件 `s3_esp32_wifi`），链路：
`车 WiFi(Cool_Li) → Windows UDP 中转 9999 → WSL 两个 micro-ROS agent(10001 相机 / 10002 板子) + demux`，
ROS_DOMAIN_ID=20。车跑起来后**不需要 USB**（USB 仅烧录/串口日志）。

## 目录

| 文件 | 作用 |
|---|---|
| `start_mapping.sh` | 起建图：clock_bridge + tf_broadcaster + slam_toolbox（参数 `mapper_params_online_async.yaml`，max_laser_range 2.5、travel 0.15m/0.2rad、map_update 1s） |
| `clock_bridge.py` | 板子 esp_timer 时间戳 → ROS 时间：**20s 滑动窗口最小延迟偏移**（`min(到达−板子)−20ms` 余量，向上 0.5% 慢跟随；板子时间戳回退>1s 视为重启重置），保留 /odom 与 /scan 相对时序；输出 `/odom_ros` `/scan_ros` `/imu_ros` |
| `tf_broadcaster.py` | `odom→base_footprint`（动态，来自 /odom_ros）+ `base_footprint→base_link`(0,0,0) → `laser_frame`(**−0.005, +0.005, 0.10**；车 23×15cm，雷达距车头 12cm、距车右 8cm) |
| `nav2_costmap_realcar.yaml` + `start_costmap.sh` | 独立 `nav2_costmap_2d`（节点 `/costmap/costmap`，话题 `/costmap/costmap`）：静态层 `/arena_map` + 障碍层 `/scan_ros` + 膨胀层；滚动窗 4m×4m(80×80) |
| `static_map_pub.py` | 把 pgm/yaml 地图以 OccupancyGrid 发到 `/arena_map`（TRANSIENT_LOCAL, 1Hz） |
| `make_arena_map.py` | 生成 160cm×160cm 场地模板（边界=墙、内部 free）→ `maps/arena_160.*` |
| `build_map_from_history.py` | 从建图历史提取障碍物（位置/尺寸/像素数）→ `maps/realcar_map_clean.*` + `maps/obstacles_from_history.csv/.md` |
| `apply_clean_map.sh` | 一键：重建干净地图 → 重发 `/arena_map` → 重启代价地图 → 重启 RViz |
| `remote_loop_map.py` | 无线自动方形走一圈（odom 闭环 + 前向 0.45m 防撞），用于建图 |
| `crop_map.py` | 把地图按给定中心/边长裁剪（边界外 unknown；`--center` 必填=现场实测场地中心） |
| `resample_map.py` | 地图重采样到新分辨率（0.03→0.05，供 `crop_map 2m/0.05=40格` 用）：每输出格内任一占用→占用、否则任一空闲→空闲 |
| `mission_data.py` / `start_navigation.sh` / `start_dashboard.sh` / `waypoints.yaml` | 2m 任务地图校验/裁剪、航点 RViz 标定、交付导出；AMCL 定位/Nav2 导航入口（见 README_NAVIGATION.md） |
| `fastdds_udp_only.xml` | FastDDS UDP-only profile（解决 WSL 下 `RTPS_TRANSPORT_SHM ... fastrtps_port12417` 冲突导致 agent 掉线；board agent 用 `FASTRTPS_DEFAULT_PROFILES_FILE=本文件` 启动） |
| `slam_live_view.rviz` | RViz：Map(SLAM live)=`/map`、Costmap(local)=`/costmap/costmap`、LaserScan=`/scan_ros`、TF、Odom、Camera、Grid |
| `arena_view.rviz` | RViz：Map(history clean)=`/arena_map`、Costmap(local)、LaserScan、TF、Odom、Camera（贴好墙后可切 160 场地） |
| `calib/` | 四电机标定/直行测试：`calib_v2.py`(distance/rotation/speed)、`test_drive.py`、`drive_v.py`、`drive_yaw.py`、`drive_long.py`、`CALIB_RUNBOOK.md` |
| `maps/` | `realcar_map.*`（主地图 209×154 @**0.03**，origin −3.0,−4.85，2026-12-26 重建）、`realcar_map_clean.*`（0.03 干净图）、`_005` 版（0.05 重采样，126×93）、`realcar_map_200.*`（2m×2m @0.05 40×40，center (0.335,−1.99)）、`obstacles_from_history.*`、`arena_160.*`（旧模板） |

## 常用命令（WSL，先 `source /opt/ros/humble/setup.bash; export ROS_DOMAIN_ID=20`）

```bash
# 建图
bash start_mapping.sh                      # + RViz: rviz2 -d ~/ProjectLab/realcar/slam_live_view.rviz
python3 remote_loop_map.py --side 0.8 --v 0.15 --w 0.5   # 自动走一圈（前向防撞 0.45m）
# 保存 & 重建干净地图
ros2 run nav2_map_server map_saver_cli -f maps/realcar_map --ros-args -p map_topic:=/map
bash apply_clean_map.sh
# 代价地图
bash start_costmap.sh
# 键盘遥控（低速）
ros2 run teleop_twist_keyboard teleop_twist_keyboard --ros-args -p speed:=0.15 -p turn:=0.4
```

硬件/固件要点：雷达 X3 Pro UART1 RX=GPIO18(115200)，M_CTR=GPIO17 用 MCPWM 10kHz PWM 12% 调速（~6Hz）；
板子固件每帧串口打印 `scan#n valid/noise/min/max`（COM7 115200）并开启孤立噪点过滤。
2026-12-26 固件修复：① 雷达角度方向与 ROS 逆时针约定**左右镜像**，入桶前 `a = 360 − a`（修复前转向后地图重影）；
② `CAR_WHEEL_BASE 0.2987→0.2919`（激光实测 odom/真实=0.977）；`mapper_params`：`resolution 0.05→0.03`、`transform_timeout 2.0`、`scan_queue_size 20`。
建图前确认单套 clock_bridge/tf_broadcaster 在跑；micro-ROS agent 约 15min 会被坏包打崩，用 `scripts/agent_watchdog.sh` 看门狗自动重拉。

## 实车定位、导航与看板联调

见 [A–D 操作手册](README_NAVIGATION.md)。本任务使用 2m×2m 任务地图；旧 arena_160 为历史模板，勿用于新任务。新入口：`start_navigation.sh`、`start_dashboard.sh`；现场航点由 `mission_data.py` 采集并导出到交付目录。
