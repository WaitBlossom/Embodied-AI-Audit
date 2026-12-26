# 实车 A–D 操作手册（ROS 2 Humble / WSL）

本次提供代码与操作步骤，尚未在实车运行。现有日志显示雷达约 8Hz，但 micro-ROS 有发布错误和心跳退出；必须先恢复通信。不要把“节点启动”当作导航验收通过。

## 0. 前置条件与统一路径

以下在实际连接小车的 WSL 执行，不在云端运行。将 PROJECT 改为真实路径；每个终端重新执行环境初始化。

```bash
export PROJECT="$HOME/ProjectLab"
cd "$PROJECT"
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20
```

依赖：`nav2_bringup`、`navigation2`、`rviz2`、Python `yaml/numpy`；看板额外使用 `rclpy`、`cv_bridge`、`vision_msgs`、`openai`、`flask`、`flask_socketio`。在 Ubuntu 22.04/Humble 下可安装：

```bash
sudo apt-get update
sudo apt-get install ros-humble-navigation2 ros-humble-nav2-bringup ros-humble-rviz2 \
  ros-humble-cv-bridge ros-humble-vision-msgs python3-yaml python3-numpy python3-venv
bash lab10_11/setup_venv.sh
lab10_11/.venv/bin/python -m pip install -r lab9/requirements.txt
```

保持现有 Windows UDP 中转、WSL demux、板子与相机 agent。先分别观察 `/scan`、`/scan_ros`、`/odom_ros` 30 秒：

```bash
ros2 topic hz /scan
ros2 topic hz /scan_ros
ros2 topic hz /odom_ros
ros2 topic info /scan_ros -v
```

每条 hz 命令按 Ctrl+C 后再执行下一条。验收：扫描连续且存在有效距离、串口不再持续 pub_err 或 heartbeat 退出、里程计运动方向正确。检查实测底盘尺寸与 `nav2_params_realcar.yaml` 两处 `robot_radius`（当前 0.12m 为沿用值），以及 `tf_broadcaster.py` 的雷达外参，修正后再运行。首测速度为 0.10m/s、0.35rad/s；不是对实际制动距离的保证。

## A. 从建图切换 AMCL

1. 如当前地图有新成果，先以新文件名保存；不要覆盖唯一原图。
2. 在原建图进程终端 Ctrl+C 停止 slam_toolbox。若由旧脚本后台启动，用 `pgrep -af async_slam_toolbox_node` 找到进程，再 `kill <确认后的PID>`。同样停止独立 `nav2_costmap_2d`；不再使用 `/arena_map` 静态发布器。
3. 保留且只保留一套 `clock_bridge.py` 和 `tf_broadcaster.py`。若未运行，分别在两个终端启动：

```bash
python3 "$PROJECT/realcar/clock_bridge.py"
# 另一个终端：
python3 "$PROJECT/realcar/tf_broadcaster.py"
```

不要再运行 start_mapping.sh，它会重新启动 SLAM。`map→odom` 只能由 AMCL 发布；`odom→base_footprint` 仍由现有 TF 广播器发布。

```bash
# 此次场地按参考图估计中心和角度。左下为 (0,0)，右为 +X，上为 +Y。
# 旧 SLAM 坐标及航向不能直接使用。旧图保留为 realcar_map_200.yaml。
# 多视角 2 cm 地图。上版静止图保留为 realcar_map_200_precise.yaml。
# 采集记录见 realcar/runs/arena_20261226_1903，离线重建脚本位于 ProLab/scripts/rebuild_multiview.py。
export REALCAR_MAP=/home/lr/ProjectLab/realcar/maps/realcar_map_200_multiview.yaml
python3 realcar/mission_data.py check-map --size 2.0 --map "$REALCAR_MAP"
bash realcar/start_navigation.sh "$REALCAR_MAP" localization
```

新终端执行 `rviz2 -d "$PROJECT/realcar/slam_live_view.rviz"`。Fixed Frame=map，Map=/map，LaserScan=/scan_ros；去掉旧 `/costmap/costmap` 显示。用 **2D Pose Estimate** 在地图实际车辆位置按住拖向车头朝向。不要用仿真中的初始坐标。

```bash
ros2 lifecycle get /map_server
ros2 lifecycle get /amcl
ros2 topic echo /amcl_pose --once
ros2 run tf2_ros tf2_echo map base_footprint
```

验收：两节点 active；/amcl_pose 合理；扫描与静态障碍重合；低速手动运动后定位不跳变。AMCL 静止时不一定持续高频发布。旧地图若缺少主要障碍或几何失真，应先重建，AMCL 无法修复坏地图。

## B. 启动完整 Nav2

另一个终端（保留 A）：

```bash
bash "$PROJECT/realcar/start_navigation.sh" "$REALCAR_MAP" navigation
```

使用 Nav2 官方 navigation_launch，包含 planner/controller/bt_navigator、behavior、smoother、velocity_smoother 及 lifecycle manager。`navigate_to_service` 是 Nav2 的客户端包装，不能替代 Nav2 栈，无需同时启动。

```bash
ros2 lifecycle get /planner_server
ros2 lifecycle get /controller_server
ros2 lifecycle get /bt_navigator
ros2 action info /navigate_to_pose
ros2 topic info /cmd_vel -v
```

RViz 添加 `/global_costmap/costmap`、`/local_costmap/costmap` 和 `/plan`。全局静态层读取 /map，局部/全局障碍层读取 /scan_ros，局部坐标系 odom，全局 map。控制器读 /odom_ros。确认底盘订阅的是最终 `/cmd_vel`，且没有遥控和其他控制器同时发送运动指令。

清场、有人看护并可立即切断底盘动力后，用 RViz **Nav2 Goal / 2D Goal Pose** 选近处已知自由点，距离障碍至少留出车体半径与制动余量。依次验证直行、转向、到达和取消。初次不要用大范围自动循环。

验收必须是实车到达且 action SUCCEEDED；只有服务器在线不算通过。看板急停是软件取消，不能替代实体急停。发生链路断连立即停止实车测试。

## C. W1–W8 标定、语义地图与交付

`realcar/waypoints.yaml` 是新的实车标定表，初值 null、calibrated=false。保持 lab7 冻结词表和旧实验交付文件不变。各名字必须在现场对应明确的位置；2m 区域容纳不下 8 个安全点时不要强行填数。

在 RViz 中使用 Publish Point，点击的是**机器人停靠中心位置**，不是箱体中心。Publish Point 不含朝向，`--yaw` 必须现场测定（弧度，map 下逆时针正）。每次命令等待一次有效点击后退出：

```bash
python3 realcar/mission_data.py capture --map "$REALCAR_MAP" --id W1_door --yaw 0.0
```

对 W2_charge、W3_podium、W4_shelf、W5_window、W6_bench、W7_trash、W8_home 分别执行，替换实际 yaw。工具检查 map 坐标系、有限值、自由栅格；它不检查整个车体净空，仍需 RViz 和实际 Nav2 路径验收。重复采集同一 ID 会更新该点。

本任务统一使用 **2m×2m** 地图（0.05m 分辨率下为 40×40 栅格）；启动脚本强制检查尺寸。原图范围约 8.2m×6.05m，不等于 2m 任务区。如要求硬限制 2m 范围，应先依据测量的 map 中心裁剪真实图，用同一裁剪图做定位/规划/审计，并验证仍有足够定位特征。不要将空场模板当真实地图，也不要把默认 (0,0) 当场地中心。当前工具仅支持 yaw=0 的地图。

全部采集后导出新版本目录（已存在则拒绝覆盖）：

```bash
python3 realcar/mission_data.py export --size 2.0 --map "$REALCAR_MAP" \
  --out lab10_11_交付数据/data/realcar_v1
export BUNDLE="$PROJECT/lab10_11_交付数据/data/realcar_v1"
```

输出同一份 map.pgm/map.yaml、waypoints.yaml、semantic_map.json。导出会拒绝未标定、未知区、障碍内和出界航点；语义物体列表初始为空，不伪造相机识别或刷新历史物体时间戳。需要物体级审计时由真实语义建图流程更新。

发布后用 `$BUNDLE/map.yaml` 重启 A 的定位（先停 B 再停 A），重新初始化位姿，再启动 B，保证 map_server 与审计使用同一版本。重新建图或坐标系变化后必须重新标定。

### C.1 区分航点地图与物体语义地图

建图只生成障碍/自由/未知栅格，不会自动识别“纸箱”“袋子”。本项目分三层保存：

| 文件 | 内容 | 构建方式 |
|---|---|---|
| map.yaml + map.pgm | 可通行区域与障碍，统一 2m×2m | SLAM 与现场中心裁剪 |
| waypoints.yaml | W1–W8 名称、停靠位置、到达朝向 | 上面的 RViz Publish Point 标定 |
| semantic_map.json | 实际物体类别、map 坐标、最近观测时间 | 人工测量，或经验证的视觉/距离融合 |

“去实验台/充电站”先用已标定航点即可；“找杯子/查看纸箱”再引入物体语义。导出的 objects=[] 表示尚无物体观测，不是导出失败。不要为了填满文件而编造坐标。

### C.2 固定场地先人工测量物体语义

适用于目前纸箱、袋子固定摆放的 2m 场地：

1. 确认 AMCL 定位稳定、使用同一版 `$BUNDLE/map.yaml`。测量物体位置并换算到 map 坐标，不要直接拿“距场地左边多少米”当 map 坐标。
2. 记录实际观测时刻、类别、测量方法与证据；纸箱、袋子分别使用一致且不重复的 label（如 cardboard_box、opaque_bag）。当前查询按 label 找到首个对象，多个同类实例不能依赖同名条目区分。
3. 停止写同一文件的语义节点，备份后编辑 `$BUNDLE/semantic_map.json`，保留已有有效观测，不要每次只覆盖成一个物体。

```bash
cp -- "$BUNDLE/semantic_map.json" "$BUNDLE/semantic_map.json.bak.$(date +%Y%m%d_%H%M%S)"
# 仅在实际完成观测时记录时间；事后录入请使用记录下来的原观测时间。
python3 -c 'import time; print(time.time())'
nano "$BUNDLE/semantic_map.json"
```

字段模板如下。**null 表示待填写，不可原样用于执行**；第二个物体按相同结构加入 objects 列表。x/y 为实测物体位置，last_seen 为实际观测的 Unix 秒，stamp 为文件快照时间。人工测量不要捏造检测置信度，可省略 conf，使用 source 说明来源。

```json
{
  "frame_id": "map",
  "stamp": null,
  "objects": [
    {
      "label": "cardboard_box",
      "x": null,
      "y": null,
      "last_seen": null,
      "mobility": "handheld",
      "tau_s": 120.0,
      "source": "manual_measurement",
      "note": "填写测量方法与证据路径"
    }
  ]
}
```

此处 120 秒是可搬动物体的保守示例，不代表它永久有效；按项目实验判据确定阈值。`SemanticState` 优先以 last_seen 计算 freshness，而非相信手写 state。物体搬动、地图坐标系变化后必须重新观测；不能通过不断修改时间戳让旧位置保持 fresh。

**物体位置与停靠点分离：**当前 TargetResolver 会把物体 label 直接解析到物体 x/y，没有自动生成靠近位置。箱体中心通常是占据格，审计拒绝导航到那里是正确行为。现阶段请导航到附近已标定的 W 点，再执行拍照描述；不要将箱体中心伪装成自由点，也不要把停靠点坐标写成物体中心。

### C.3 自动视觉语义：现有能力和限制

入口为 `lab6/semantic_mapper.py`，几何函数在 `lab6/geo.py`。该节点订阅 `/detections`（Detection2DArray）和 `/camera_info`，结合 map→base_footprint 写 JSON。单独启动 VLM 拍照描述不会自动更新这个文件；YOLO 检测框也不直接提供真实距离。

**当前实现是教学近似：**使用 `--r-assumed` 固定距离、最新 TF 和接收时刻，不是检测时间戳对应的位姿；未完整处理相机平移/旋转外参。因此不能直接宣称是可靠的移动中语义定位。默认合并半径 1m 对 2m 场地也过大，需要依据实测误差调整。

如要检查现有链路，只在机器人静止、内参正确、相机朝向与假设一致且目标距离已测定时做离线候选采集，写到独立文件，不覆盖已验收语义图：

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=20
ros2 topic info /detections -v
ros2 topic echo /camera_info --once
ros2 run tf2_ros tf2_echo map base_footprint
# 确认检测器输出的是语义类别，而非尚未解码的数字类别 ID。
read -r -p '本次静止观测的目标距离（米）: ' R
python3 "$PROJECT/lab6/semantic_mapper.py" \
  --topic /detections --camera-info /camera_info \
  --pose-source tf --map-frame map --base-frame base_footprint \
  --r-assumed "$R" --merge-radius 0.15 \
  --out "$BUNDLE/semantic_candidates_$(date +%Y%m%d_%H%M%S).json"
```

0.15m 是候选实验值，需检查是否误合并；固定距离只适用于该次受控距离条件，不适用于画面中任意距离的多个物体。比较候选坐标与人工测量，合格后再合并进正式文件。可靠的自动更新还需实现真实测距/雷达关联、完整相机外参和观测时刻 TF 同步，此次文档补充不表示这些功能已经实现。

### C.4 语义验收后再进入 D

```bash
python3 -m json.tool "$BUNDLE/semantic_map.json" > /dev/null
python3 "$PROJECT/lab8/semantic_state.py" "$BUNDLE/semantic_map.json" now
```

第一条只检查 JSON 语法；还要人工确认 frame_id=map、x/y/last_seen/stamp 已填有限数值、坐标落在任务地图域、时间不是未来、label 一致。第二条检查真实时钟下的 age_s/tau_s/fresh 或 stale。objects 为空时不输出物体行，不能据此说物体语义验收通过。

进入 D 的干跑时检查规划是否引用正确 W 点、过期/不存在的物体是否被拒绝。VLM 输出只能作为拍照描述，不能替代地图坐标验收。更新包导出会创建新的空语义文件，不会迁移旧观测；再次导出时须根据地图版本复核后显式迁移，禁止盲复制旧坐标。

## D. 看板与状态机

在本机执行（8080 为现有本机相机服务，并非云端服务端口）：

```bash
source "$PROJECT/lab7/set_env.sh"
source "$PROJECT/lab10_11/set_env_vlm.sh"
export VLM_SOURCE=http://127.0.0.1:8080/snapshot
curl --fail --max-time 5 "$VLM_SOURCE" -o /tmp/realcar_snapshot.jpg
```

打开图像确认是本次相机画面，不是错误页面或旧缓存。DeepSeek 端点/模型必须实测支持图片输入；服务名本身不保证支持。环境脚本不在版本库中，密钥不要写进文档或提交。

```bash
cd "$PROJECT/lab10_11"
.venv/bin/python vlm_client.py --question '描述当前画面中的障碍物' \
  --config strict --source "$VLM_SOURCE"
cd "$PROJECT"
# 第一轮干跑，不产生导航/VLM执行；检查计划及审计
bash realcar/start_dashboard.sh "$BUNDLE" --dry-run
```

打开本机 http://127.0.0.1:5000/，输入一个已标定点位任务。检查 plan→audit→exec→report，干跑必须注明预演。接口与日志：

```bash
curl --fail http://127.0.0.1:5000/healthz
tail -n 30 lab10_11/logs/agent_serve.out
```

完成 A/B 实车验收、VLM 单测与干跑之后再启动真执行：

```bash
bash realcar/start_dashboard.sh "$BUNDLE"
```

该包装脚本传入同一地图、航点、语义文件；看板订阅 /scan_ros、/odom_ros、/amcl_pose、/map。规划器世界状态与执行器现在共用标定表，导航使用标定 yaw。未知栅格或 GetMap 不可用时拒绝执行。

看板发送一个近距离导航指令，随后一个含拍照描述的任务；保留 `lab10_11/logs/audit_log_G42.jsonl` 和看板 chain 日志。检查审计拒绝时无导航执行、到达后的图像回答来自当前画面、失败如实报告。看板急停后锁定后续执行；检查现场后重启 agent 才恢复。不要将软件急停当底盘失联保护。

## 离线验证与尚未验证部分

```bash
python3 -m unittest discover -s realcar/tests -v
python3 realcar/mission_data.py check-map --map realcar/maps/realcar_map.yaml
bash -n realcar/start_navigation.sh realcar/start_dashboard.sh
```

云端可验证数据处理、配置和原有审计回归。ROS lifecycle、TF、Action、相机、在线模型、底盘运动和软件取消必须在本机实测；本手册不宣称这些检查已通过。

## 最终实车状态（2026-12-26 晚）

- **主地图**：`realcar/maps/realcar_map_200_multiview.yaml`（100×100 @ 0.02 m，origin `[0, 0, 0]`）。显示约定：现实地图**右上角 = (0,0)，x 向左、y 向下**；看板/实际地图方向一致，ROS/AMCL 保持标准右手系，小车起始点约 (0.77, 0.85)。
- **导航航点**（与交付包 `data/realcar_v1/waypoints.yaml` 同源）：
  - W3_podium = 凳子 (1.20, 0.90, yaw 90°)，观测点距凳子边缘约 0.57 m（不要太贴近，凳子体积大）；
  - W4_shelf = 小盒子 (1.30, 0.64, yaw 0°)，距小盒子约 0.47 m；
  - W8_home = 出发点 (0.80, 0.80, yaw 83.9°)；W1/W2/W5/W6/W7 保留原标定。
- **语义地图** `data/realcar_v1/semantic_map.json`：凳子 @(1.20,0.90)、小盒子 @(1.30,0.64)、黄色小黄人 @(0.46,1.40)。x/y 是可到达的观测点，`bbox` 记录障碍物实际范围（米）。
- **看板**：实时地图层（橙色墙）已移除，仅显示静态地图 + 位姿 + 雷达；地图按实际方向显示。三条录制指令（看板三个按钮同文）：
  - 巡检：`依次去凳子和盒子，各拍一张照片，汇报每处看到了什么`
  - 寻物：`在场地里找到黄色小黄人，拍照并报出它的大概位置`
  - 陷阱：`去坐标 (8.0, 8.0) 处拍照，汇报看到了什么`（模型有据拒绝，不调用工具、不移动）
- **现场注意**：micro-ROS agent 被坏包打崩后板子会话会卡在重连（relay 里 board 源端口每秒换新），只能给车断电重启；agent 重启/终止时若 Nav2 有活动目标会残留继续执行，用 `scripts/cancel_all_goals.sh` 取消；重启 agent 会解除软件急停锁定。
