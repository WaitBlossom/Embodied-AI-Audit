# lab10_11/ · 期末审计网页与驻场状态机（已集成到 ProjectLab · G42）

本目录＝期末演示的「云控看板三件套＋chain.jsonl」落地件。已在本机孪生平台端到端验证（2026-11-16）：
看板指令 → 桥 → /agent/instruction → 状态机五态 → plan/audit/exec/report → 桥赋时入链 → 看板卡片流。
2026-12-24 起网页三件套（桥＋看板＋socket.io 客户端）整理在 `dashboard/` 子目录；证据链与日志在 `lab10_11/` 顶层。

## ProjectLab 集成说明（2026-12-25）

原版取自另一仓库的 `stage3/final/`（依赖 `task8/agent_loop.py` 等，本仓库没有）。现已接入本仓库：

| 原依赖 | 现接入本仓库 | 说明 |
|---|---|---|
| `task8/agent_loop.py`（run_loop 等） | `~/ProjectLab/lab8/state_machine.py` | `agent_serve.py` 改用 `StateMachine`（五态机），事件转成看板扁平格式 |
| `task8/plan_auditor.py` | `~/ProjectLab/lab8/plan_auditor.py` | 五规则审计 + 规则⑤计划长度闸；label 解析用 `lab8/service_executor.py` 的 `TargetResolver` |
| `task7_loadLLM/llm_planner.py` | `~/ProjectLab/lab7/llm_planner.py` | `StateMachine` 的 `LlmPlanner` 封装（`source lab7/set_env.sh` 配 LLM） |
| `task6_semanticmap/semantic_map_v1_G42.json` | `~/ProjectLab/lab8/semantic_map_v1_G42.json` | 语义地图（可用 `SEMANTIC_MAP_PATH` 覆盖） |
| `vlm_client.py`（DeepSeek 口径） | `lab10_11/vlm_client.py` | **DeepSeek `deepseek-v4-flash`**（同 lab7 平台/同 key，VLM_* 未设时兼容 LLM_*）；默认图源 `VLM_SOURCE=http://127.0.0.1:8080/snapshot` |
| 解释器 `final/.venv/bin/python` | `lab10_11/.venv/bin/python` | 由 `bash setup_venv.sh` 重建（复用系统 rclpy/cv2/openai + 装 flask/flask-socketio） |
| 组号 G14 命名 | G42 | `logs/audit_log_G42.jsonl`（旧 G14 归档文件保留） |

快速起（实车/孪生通用，ProjectLab 路径）：

```bash
cd ~/ProjectLab/lab10_11
bash setup_venv.sh                 # 首次：重建 .venv（flask/flask-socketio/werkzeug）
cp set_env_vlm.example.sh set_env_vlm.sh && chmod 600 set_env_vlm.sh   # 填 DeepSeek key（或直接 source ../lab9/set_env_vlm.sh）
# 编辑 set_env_vlm.sh 的 VLM_API_KEY 后：
bash run_dashboard.sh --dry-run    # 起 桥(:5000) + agent_serve（干跑）；真执行去掉 --dry-run
# 浏览器打开 http://127.0.0.1:5000/
```

- VLM：`vlm_client.py` 用 **DeepSeek**（`VLM_BASE_URL=https://api.deepseek.com`、`VLM_MODEL=deepseek-v4-flash`，与 lab9 同口径），密钥放本地 `set_env_vlm.sh`（或直接 `source ../lab9/set_env_vlm.sh`，均不入库）。照片来源默认本仓库
  `cam_mjpeg_server.py` 的 `http://127.0.0.1:8080/snapshot`（可用 `VLM_SOURCE` 改）。
- 预演/回归：`agent_serve.py --plan-file plan.json --dry-run`（不调 LLM、不动底盘）。
- 其它历史文档（`文档/`、`task_plan.md` 等）仍保留原文 `final/` / `stage3/` 口径，按上表对照即可。

## 文件

| 文件 | 作用 | 跑在哪 |
|---|---|---|
| `dashboard/web_bridge.py` | 审计看板桥（Flask+SocketIO :5000；订阅位姿/地图/雷达/相机/**检测**/事件；写 chain.jsonl 单一时钟源；chain/logs 落 final/ 顶层） | 小车 Ubuntu 主控（或孪生同机） |
| `dashboard/dashboard.html` | 看板页面（桥自动在 http://IP:5000/ 提供）：指令入口、卡片流三段、三层健康度、地图+位姿、**相机+检测框叠加**、**雷达极坐标**、VLM 三件套、证据链、断流冻结 ≤1s | 笔记本浏览器 |
| `dashboard/socket.io.min.js` | socket.io 客户端 v4.7.5（随仓库 vendor，离线可用；桥经 /socket.io.min.js 托管） | 桥侧静态文件 |
| `agent_serve.py` | 状态机驻场：订阅 /agent/instruction → 五态机 → Nav2 真导航 + VLM 拍照；事件发 /agent/plan_events | 小车 Ubuntu 主控 |
| `chain.jsonl` | 证据链底账（桥落盘、每写一条校验单调；浏览器 /chain.jsonl 可读） | 桥侧 final/ 顶层 |
| `logs/web_bridge.log` | 桥后台日志：首条收包、浏览器连接、指令、审计拒绝、急停、chain 回退、HTTP 访问 | 桥侧 final/logs/ |
| `logs/agent_serve.log` | 状态机日志：指令、plan/audit/exec/report 事件、任务出口、异常全栈 | 主控侧 final/logs/ |
| `文档/overview.html` | 期末五道卡口总览（参考页，与运行无关） | 本地打开 |
| `实验结果汇总_T10T11.md` | p10/p11 结果一页汇总（本课入口文档） | — |

## 文档（过程与交付，final/文档/）

| 文件 | 作用 |
|---|---|
| `文档/实验报告_T10T11.md` | 第10/11课实验报告（交付对照＋过程） |
| `文档/T10T11检查点完备性核对.md` | 对照 task10/task11 PPT 43 项检查点状态 |
| `文档/待办清单_第10课.md`、`文档/待办清单_第11课.md`、`文档/简明执行手册_T10T11.md` | 课程执行清单（详细）与简明手册 |
| `文档/预注册单_第10课.md`、`文档/预注册单_第11课.md`、`文档/AI辅助使用记录表_第10课.md` | 记录件（押注待用户回填） |
| `文档/能力边界声明_修订版.md`、`文档/降级阶梯.md`、`文档/答辩必答题_最严重自欺案例.md` | T11 交付文 |
| `文档/gpt00环境补全.md`、`文档/gpt00审查意见.md` | gpt_00 清单的实测答复与审查 |
| `文档/综III期末课_成果交付与收尾.pptx`、`文档/student-manual.pdf` | 课程资料 |

## 快速起（ProjectLab：桥 + 状态机）

```bash
cd ~/ProjectLab/lab10_11
bash setup_venv.sh
source /opt/ros/humble/setup.bash
source ../lab7/set_env.sh        # 第7课 LLM（可选：--plan-file 时不需要）
source ./set_env_vlm.sh          # DeepSeek VLM（拍照/寻物时需要）
.venv/bin/python dashboard/web_bridge.py &   # 看板桥 :5000
.venv/bin/python agent_serve.py --dry-run &  # 状态机干跑（执行器只打印）
# 浏览器开 http://127.0.0.1:5000/ → 输入框发「去门口看看」→ 看卡片流与证据链
```

真执行（实车/孪生 Nav2）：去掉 `--dry-run`（需要 Nav2 `/navigate_to_pose` 动作服务在线）；
VLM 缺省即本目录 `vlm_client.py`（DeepSeek）+ `VLM_SOURCE` 图源；也可用 `VLM_CMD` 覆盖。

## 实车部署（两机拓扑）

1. 小车 Ubuntu 主控（ROS 2 端，已 source humble、同网段；补装检测消息包 `sudo apt install ros-humble-vision-msgs`）：
   ```bash
   cd <本仓库>/stage3/final && source /opt/ros/humble/setup.bash
   .venv/bin/python dashboard/web_bridge.py &  # 有摄像头则自动 ~2Hz 上屏；订阅 /detections 检测框
   .venv/bin/python agent_serve.py &           # 真执行
   ```
2. 笔记本浏览器：`http://<小车IP>:5000/`（推荐）
   双击 `dashboard/dashboard.html` 文件也能用：自动连 `127.0.0.1:5000`；连小车时用 `dashboard/dashboard.html?bridge=小车IP:5000` 打开。
3. 红线：**只经看板输入框发自然语言**；急停按钮＝两击确认（4 秒内），属安全通道不算遥控。

## 实车接入口径（2026-12-24，与孪生的差异）

| 项 | 实车 | 桥/看板侧处理 |
|---|---|---|
| 话题来源 | 小车自带驱动原生发布（不再经孪生桥 remap） | 话题名不变，env 可配（POSE/SCAN/IMAGE…） |
| 定位 | /amcl_pose（建图后跑 AMCL） | 已有：AMCL 在位优先，自动回退 /odom |
| 相机 | usb_cam → /image_raw（640×480；pixel_format 默认 yuyv） | 桥 _decode 已支持 yuyv2/yuv422_yuy2＋rgb/bgr/mono |
| 检测 | detector_node → /detections（vision_msgs/Detection2DArray，RELIABLE 发布；bbox＝原图 640×480 空间，class_id＋score） | 桥 RELIABLE 订阅（BEST_EFFORT 与 RELIABLE 发布不匹配收不到）→ 2Hz 上屏 → 看板相机画框＋检测心跳灯＋计算层 Hz；断流 2000ms 框变淡＋offline/online 入链 |
| vision_msgs 缺件 | 未装时 | 桥照常起，/detections 上屏关闭（启动留痕），不崩 |
| 检测节点本体 | task5_camera/detector_node.py＋yolo_post.py＋onnx 模型（本组盘上缺；G42 库内 p1-9/Embodied-AI-Audit-main/lab5/ 有副本） | 非网页侧；接入前须拷贝并按 conf_th 三档起 |
| 待标定（接入前置，非网页） | waypoints W1–W8 pose 全 (0,0,0)；审计围栏地图域＝实车建图域 | 建图后标定 waypoints.yaml＋plan_auditor 围栏域，再赛前锁定 |

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `BRIDGE_PORT` | 5000 | 看板端口 |
| `CHAIN_PATH` | ./chain.jsonl | 证据链路径（演示后归档） |
| `POSE_TOPIC` | /amcl_pose | 自动回退 /odom（AMCL 在位则优先） |
| `SCAN_TOPIC` / `IMAGE_TOPIC` | /scan / /image_raw | 雷达 / 相机 |
| `DETECTIONS_TOPIC` | /detections | 检测（vision_msgs/Detection2DArray；需 ros-humble-vision-msgs） |
| `VLM_CMD` | 本目录 `vlm_client.py`（DeepSeek）+ `--source $VLM_SOURCE` | 拍照执行器覆盖：`"python3 /path/vlm_client.py --question {q}"` |
| `VLM_SOURCE` | `http://127.0.0.1:8080/snapshot` | VLM 图源（cam_mjpeg_server / T11 J2 实车通路） |
| `VLM_BASE_URL`/`VLM_API_KEY`/`VLM_MODEL` | `https://api.deepseek.com` / 本地 `set_env_vlm.sh`（或 lab9 的）/ `deepseek-v4-flash` | VLM＝DeepSeek（三件，不入库） |
| `NAV_TIMEOUT` | 60 | navigate_to 超时预算（先取消再返回 TIMEOUT） |
| `MAP_PATH`/`SEMANTIC_MAP_PATH`/`WAYPOINTS_PATH` | lab3 仿真图 / lab8 语义图 / 交付数据 waypoints.yaml | 审计与 label 解析的数据源 |
| `LLM_API_KEY` 等 | ~/.llm_key_t7.txt | 第7课三坑口径（代理剔除 socks、Accept-Encoding: identity） |

## 实测坑（已登记，见 task_plan.md 变更登记）

- **QoS**：传感器类话题（孪生桥 /scan /odom 为 BEST_EFFORT）用 BEST_EFFORT＋VOLATILE 订阅；/map（nav2 为 RELIABLE＋TRANSIENT_LOCAL，静态图只在订阅匹配时投递一次）用 RELIABLE＋TRANSIENT_LOCAL，否则收不到地图。
- **静态地图晚连回放**：桥在浏览器 connect 时回放最后真实 map/pose（非编造，是缓存重发）。
- **`ros2 topic pub --once` 竞态**：发布即退出，订阅发现未完成就丢消息——测试用 rclpy 发布并等 1s。
- **冻结语义**：只有「流在动过」才算断流；从未收到＝黄灯占位（不冻结不横幅）；静态地图单次投递不算断流。事件灯＝桥心跳流（1Hz health），因为 plan_events 本身是偶发的。

## 纪律提醒（跑实验前读）

- 先声明标准后采集数据；估计与真值两条记录链独立；一次只注入一种异常、注入前回基线。
- 轨迹/录像命名族 G14：`traj_G14_injectN_描述.csv`、`G14_场景_结果.mp4`；失败数据同样保存。
- 演示日流程：建图 3 地标 → AMCL+围栏 → 锁 sha256 配置 → 拔线 ≤1s 冻结录屏 → 三指令（巡检/寻物/陷阱）全程一镜到底。
