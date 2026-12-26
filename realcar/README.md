# realcar —— 实车（G42）建图 / 代价地图 / 标定 工具包

实车：四电机差速底盘（ESP32-S3 WiFi 固件 `s3_esp32_wifi`），链路：
`车 WiFi(Cool_Li) → Windows UDP 中转 9999 → WSL 两个 micro-ROS agent(10001 相机 / 10002 板子) + demux`，
ROS_DOMAIN_ID=20。车跑起来后**不需要 USB**（USB 仅烧录/串口日志）。

## 目录

| 文件 | 作用 |
|---|---|
| `start_mapping.sh` | 起建图：clock_bridge + tf_broadcaster + slam_toolbox（参数 `mapper_params_online_async.yaml`，max_laser_range 2.5、travel 0.15m/0.2rad、map_update 1s） |
| `clock_bridge.py` | 板子 esp_timer 时间戳 → ROS 时间（共享慢 EMA 偏移，保留 /odom 与 /scan 相对时序）；输出 `/odom_ros` `/scan_ros` `/imu_ros` |
| `tf_broadcaster.py` | `odom→base_footprint`（动态，来自 /odom_ros）+ `base_footprint→base_link→laser_frame`（z=0.10） |
| `nav2_costmap_realcar.yaml` + `start_costmap.sh` | 独立 `nav2_costmap_2d`（节点 `/costmap/costmap`，话题 `/costmap/costmap`）：静态层 `/arena_map` + 障碍层 `/scan_ros` + 膨胀层；滚动窗 4m×4m(80×80) |
| `static_map_pub.py` | 把 pgm/yaml 地图以 OccupancyGrid 发到 `/arena_map`（TRANSIENT_LOCAL, 1Hz） |
| `make_arena_map.py` | 生成 160cm×160cm 场地模板（边界=墙、内部 free）→ `maps/arena_160.*` |
| `build_map_from_history.py` | 从建图历史提取障碍物（位置/尺寸/像素数）→ `maps/realcar_map_clean.*` + `maps/obstacles_from_history.csv/.md` |
| `apply_clean_map.sh` | 一键：重建干净地图 → 重发 `/arena_map` → 重启代价地图 → 重启 RViz |
| `remote_loop_map.py` | 无线自动方形走一圈（odom 闭环 + 前向 0.45m 防撞），用于建图 |
| `crop_map.py` | 把地图按给定中心/边长裁剪（边界外 unknown） |
| `fastdds_udp_only.xml` | FastDDS UDP-only profile（解决 WSL 下 `RTPS_TRANSPORT_SHM ... fastrtps_port12417` 冲突导致 agent 掉线；board agent 用 `FASTRTPS_DEFAULT_PROFILES_FILE=本文件` 启动） |
| `slam_live_view.rviz` | RViz：Map(SLAM live)=`/map`、Costmap(local)=`/costmap/costmap`、LaserScan=`/scan_ros`、TF、Odom、Camera、Grid |
| `arena_view.rviz` | RViz：Map(history clean)=`/arena_map`、Costmap(local)、LaserScan、TF、Odom、Camera（贴好墙后可切 160 场地） |
| `calib/` | 四电机标定/直行测试：`calib_v2.py`(distance/rotation/speed)、`test_drive.py`、`drive_v.py`、`drive_yaw.py`、`drive_long.py`、`CALIB_RUNBOOK.md` |
| `maps/` | `realcar_map.*`（建图原图 164×121）、`realcar_map_clean.*`（干净图 34 障碍）、`obstacles_from_history.*`、`arena_160.*`（160 空场模板） |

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

## 实车定位、导航与看板联调

见 [A–D 操作手册](README_NAVIGATION.md)。本任务使用 2m×2m 任务地图；旧 arena_160 为历史模板，勿用于新任务。新入口：`start_navigation.sh`、`start_dashboard.sh`；现场航点由 `mission_data.py` 采集并导出到交付目录。
