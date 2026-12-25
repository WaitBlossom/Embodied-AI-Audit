# gpt_00《ROS2_T10_T11_TODO》环境补全（本机实测 · 2026-12-17）

> 用途：给另一位 AI 编写的 T10/T11 执行清单（`gpt_00/ROS2_T10_T11_TODO.md`）提供本机真实环境，答复其 §1.1 差异表、§1.2 文件清单与 §2 环境假设。
> 结论先行：该 TODO 的多数猜测经实测**证实**；本文按它的章节逐条给出核实结果与正确做法。所有状态为 2026-12-17 本机（笔记本）实测，实车主控侧状态需现场再核。

## 1. 机器与拓扑（对应 TODO §1 第2条、§3.2）

| 项 | 实测 |
|---|---|
| 本机（笔记本 Ubuntu） | 孪生联调机＋看板浏览器；孪生＝单机拓扑（平台＋桥＋导航＋看板同机） |
| 小车 | **Ubuntu 主控（不是树莓派！）**，雷达＋摄像头直连主控；小车↔笔记本当前有线（findings F3，2026-11-16 用户确认） |
| 本机网卡 | wlp8s0 WiFi UP（113.54.x）；enp7s0 有线口 DOWN（当前未插线）；docker0 |
| 端口 | 5000/8000/8080/9090 当前全部空闲；当前无 ROS 节点在跑 |
| ROS_DOMAIN_ID / RMW | 均未设置（默认 0 / rmw_fastrtps_cpp）；两机联调需同网段＋默认发现即可 |

## 2. 路径与环境变量（对应 TODO §2.1）

- `WS=/home/imain/workspace/zongshe_sum/stage3`（与 run_all.sh 默认一致）
- `PLAT=/home/imain/workspace/zs3_fyue/embodied-sim-lite-master` ✅在盘（nav_gateway.py／ros_bridge.py／make_gt_map.py／traj_logger.py 均在）
- `SIM=/home/imain/sim_ops` ✅在盘（config/、maps/、logs/、nav2_params_sim.yaml）
- `EVIDENCE=~/ros2_evidence/...`（TODO 提议的归档目录）**尚不存在**。本组既有归档纪律：课程产物归档在 `stage3/<task>/sub/`（提交目录），运行证据在 `final/logs/`、`final/chain.jsonl`、`~/sim_ops/logs/`。可新建证据目录，但命名族用 G14（见 §7）
- ROS：`source /opt/ros/humble/setup.bash` ✅在盘；`ros2` 可用
- 地图：`~/sim_ops/maps/map_gt.yaml`（200×200@0.05，origin(0,0)，数值域 x,y∈[0,10]）；孪生起点 W8_home (8.08,6.24)，seed=42

## 3. Python 解释器（对应 TODO §1.1 第3条）

precheck 实测（2026-12-17）：

| 包 | 系统 python3（3.10.12） | final/.venv/bin/python（3.10.12，--system-site-packages） |
|---|---|---|
| rclpy / cv2 / numpy / openai / matplotlib / yaml | OK | OK |
| flask / flask_socketio / socketio | **缺** | OK |
| httpx | 缺 | 缺（openai 调用实测可用，不影响） |

**结论**：run_all.sh 里 `python3 web_bridge.py` 会因系统 python3 无 flask 直接 ImportError。起桥/状态机必须用 `final/.venv/bin/python`（final/README 口径），或改 run_all.sh start_one 的解释器。

## 4. 逐条答复 TODO §1.1 差异表（12 条）

| # | gpt_00 发现 | 实测结论 |
|---|---|---|
| 1 | run_all.sh 不启动 agent_serve.py；--demo 走 agent_loop --dry-run | **证实**。run_all.sh §6 注释明写：agent_loop 是 one-shot 实现，常驻订阅待接入；--demo 即 one-shot 触发。本组已建 `final/agent_serve.py` 常驻状态机，但 run_all 不托管——需手动起 |
| 2 | 看板路径候选缺 final/ | **证实**。候选只有 `$WEB_BRIDGE`、`$WS/task10/web_bridge.py`、`$WS/web_bridge.py`。必须 `export WEB_BRIDGE="$WS/final/web_bridge.py"`（还要解决 §3 解释器问题） |
| 3 | 脚本直接用 python3、未用 .venv | **证实＋量化**：见 §3 表格 |
| 4 | --amcl 分支只跑 localization_launch.py＋初始位姿 | **证实**。--amcl 只起 localization_launch.py＋`task3_slamreliance/set_initial_pose.py`（在盘），无 navigation_launch.py → 仅 AMCL 不能导航。完整导航用真值定位栈分支（`task4_nav2_finddisable/scripts/nav_stack_truthloc.sh`，在盘） |
| 5 | --remote 仍查本地 PLAT、仍起孪生 ros_bridge | **证实**。--remote 只跳过 nav_gateway（第1步），第2步 ros_bridge 无条件启动 → 不等于实车模式 |
| 6 | 双源风险 | 成立（同上）。实车底盘已发 odom/scan/TF 时不得再起孪生 ros_bridge；**实车不要用 run_all.sh up/stop 代替现场 launch**（stop 会广泛 pkill） |
| 7 | 健康检查是 OR、bt_navigator 只查节点名 | **证实**（run_all.sh §8 逐条对应） |
| 8 | up 清 PID、stop 广泛 pkill | **证实**。不重复 up「修复」——up 会覆盖 PID 记录并清残留；先看 `$SIM/logs/run_*/` 里首个错误 |
| 9 | status 只读 SIM/chain.jsonl，与本组 final/logs 不符 | **证实**。桥实际写 `final/chain.jsonl`（web_bridge.py CHAIN_PATH 可覆盖），统一用 CHAIN_PATH 变量对齐 |
| 10 | seed/地图不自动刷新；START_POSE 固定 seed=42 | **证实**（START_POSE="8.08 6.24 88"）。换 seed 需同时重建真值图；实车禁用孪生起点 |
| 11 | --with-camera 分支参数/文件可疑 | **证实＋实况**：`task5_camera/` 里**无 detector_node.py**（只有相机记录/camera_info/README），分支会告警跳过；usb_cam 包本机未装 |
| 12 | （补）--with-semantic | `task6_semanticmap/` 无 semantic_mapper.py（只有 semantic_map_v1_G42.json＋过期检测规则表.md） |

## 5. 答复 TODO §1.2 文件清单（在盘/不在盘）

**第一批：**

| TODO 要的文件 | 实测 |
|---|---|
| final/ 全目录 | ✅在盘：web_bridge.py、dashboard.html、agent_serve.py、socket.io.min.js（v4.7.5）、README.md、chain.jsonl、logs/、.venv/。**无独立 dashboard_socket_adapter.js**——socket 适配层已内嵌 dashboard.html |
| task8/ | ✅在盘：agent_loop.py、plan_auditor.py、test_plan_auditor.py、规则溯源表_第8课.md、接口契约表.md、突袭记录.md、预注册单_第8课.md、AI辅助使用记录表_第8课.md。**无独立 system_prompt.md/tau_table.yaml/audit_rules.py**——系统提示词内嵌 task7_loadLLM/llm_planner.py；τ 三档在 task8/规则溯源表_第8课.md（⚠️占位值，第8课 E3 待观测改写）；审计规则在 plan_auditor.py 内 |
| latency_from_chain.py | ❌不在盘（全仓库无）——需向老师取或自写 |
| 真实 chain.jsonl | ✅在盘 final/chain.jsonl，含完整正常任务与拒绝任务样本。type 统计：instruction 17 / plan 12 / audit 9 / exec 6 / report 16 / offline 4 / online 4 / chain_error 1 / bridge 11 |
| 启动命令/工作空间 | ✅ final/README.md（孪生快速起）；实验手册/run_all.sh；task4_nav2_finddisable/nav2_ws/ 已 build（install 在） |

**第二批：**

| TODO 要的文件 | 实测 |
|---|---|
| T04 导航封装/Nav2 参数/地图 | ✅ task4_nav2_finddisable/（config/nav2_params_sim.yaml 冻结版、scripts/nav_stack_truthloc.sh、nav2_ws）；地图 ~/sim_ops/maps/ |
| T06 语义地图样本 | ✅ task6_semanticmap/semantic_map_v1_G42.json＋过期检测规则表.md；**无更新接口脚本**（semantic_mapper.py 不在仓库） |
| T09 vlm_client.py | ❌不在盘（第9课交付未归档）。VLM 接入点＝final/agent_serve.py 的 `VLM_CMD` 环境变量（未配置＝如实 FAILED） |
| 电量注入/目标移动/API 超时/急停脚本 | 无独立注入脚本：电量＝plan_auditor.py 内占位参数 82%（第7课口径，孪生）；目标移动＝孪生侧删语义条目/改坐标；API 超时无 mock（建议 TODO E08 用 mock/故障代理）；急停＝web_bridge 发布 /agent/estop（两击确认，看板）＋底盘物理急停 |
| 规则溯源/阈值/边界/缺陷记录 | ✅ task8/规则溯源表_第8课.md（**只有四规则＋白名单前置，无第五行「计划长度闸」——T11 P2 回归前置，必须补**）、task8/接口契约表.md（T10 需新增四行，见 §6）、task4/能力边界声明.md、task4/失效模式记录表.md、task8/幻觉证伪对照表_第8课.md、task6/过期检测规则表.md、task7_loadLLM/接口契约表.md |

## 6. 给 TODO 的修正/补缺清单（改动它时按此）

1. **起桥解释器**：`final/.venv/bin/python web_bridge.py`（§3），或改 run_all.sh。
2. **usb_cam/web_video_server 未装**：相机通道只能走桥缩略帧降级（README 口径）；要 MJPEG 流需先在对应机器安装。
3. **latency_from_chain.py 不存在**：先写（chain.jsonl 逐段 ts 相减＋--raw 原始 ts）或向老师取，再跑 TODO §6 命令。
4. **计划长度闸＝规则溯源表第五行缺失**（task8/plan_auditor.py 无此规则）：T11 回归前置不满足——按 TODO §8.2 推导 N_max 并补入溯源表。
5. **接口契约表需新增四行**（T10 P22）：/agent/instruction、/agent/plan_events、/image_raw、chain.jsonl（现只有第7/8课两行）。
6. **vlm_client.py 不存在**：T11 图像通路（J2 --source 模式）需重建第9课交付。
7. **看板已就绪的项**（TODO 不必重做）：SIM_MODE=false、阈值 1000/2000 ms（pose/map，另 scan 1000/image 2000）、写法B 独立定时器、红卡证据全文、三件套对照区、断流变灰＋横幅＋自动恢复——均已内嵌 final/dashboard.html（2026-11-16 孪生验证）。
8. **断网证据缺口（TODO §5.2 补传建议尚未实现，如实标注）**：dashboard.html 目前只有 disconnect 提示、无断网事件缓冲补传——物理拔线期间 ui_event 无法实时到桥，offline/online 条目只能在 socket 仍通时（如停数据源注入）实时入链；拔线场景需补缓冲补传或按 TODO 口径如实标记证据缺口。
9. **chain 连续回退的严格递增缺口**：web_bridge.py chain_append 在时钟回退时 chain_error 行与紧随业务行共用同一个推进 ts（违反严格递增）——TODO §5.3 的「每行独立分配有效 ts」修正建议有效，待改。
10. **组号**：TODO 按 G14 命名正确（final/task_plan.md 决策 D1）；注意第4–8课表内 G42 为当课口径，期末统一 G14。

## 7. LLM/VLM 调用三坑（TODO 未覆盖，本组实测沉淀，新脚本直接带上）

1. **密钥**：`~/.llm_key_t7.txt`（chmod 600，单行裸 sk- 密钥）；脚本优先读 LLM_API_KEY/LLM_BASE_URL/LLM_MODEL（VLM 用 VLM_BASE_URL/VLM_MODEL），缺省读该文件；值永不打印。当前 shell 环境变量未设置，跑前 export。
2. **socks 代理坑**：环境变量含 `socks://127.0.0.1:7897`，httpx 不支持 socks 方案——建 client 前剔除 socks 类代理；api.deepseek.com 直连实测可达。
3. **httpx2 brotli 坑**：加 `default_headers={"Accept-Encoding":"identity"}` 绕开解压缺陷。

已内嵌 task7_loadLLM/llm_planner.py（KEY_FILE/剔除 socks/Accept-Encoding identity 三处均可查到）。LLM 平台＝DeepSeek（LLM_BASE_URL=https://api.deepseek.com、LLM_MODEL=deepseek-chat；不用 thinking/reasoner 模式，temperature 不生效）。

## 8. precheck_t10_t11.sh 实测输出要点（2026-12-17 已跑，报告在 /tmp/gpt00_env/）

- 系统：Ubuntu（内核 6.8）、python /usr/bin/python3 3.10.12、ROS_DISTRO=humble、ROS_LOCALHOST_ONLY=0、RMW 未设
- Python 导入：rclpy/cv2/numpy/openai/yaml/matplotlib OK；flask/flask_socketio/socketio/httpx 缺（系统解释器）
- 密钥文件 EXISTS；LLM_*/VLM_* 环境变量 UNSET
- 项目文件：final/ 四件＋.venv FOUND；task10/web_bridge.py 与 task10/dashboard_socket_adapter.js NOT_AT_CANDIDATE；task8/agent_loop.py、plan_auditor.py FOUND；task9/vlm_client.py、task11/latency_from_chain.py NOT_AT_CANDIDATE；task4/scripts/nav_stack_truthloc.sh FOUND；平台三件 FOUND
- ROS 包：nav2_bringup、tf2_ros 在；usb_cam、web_video_server 不在
- 网络/端口：wlp8s0 UP；5000/8000/8080/9090 无监听
- ROS 发现：当前无业务节点（只有 /parameter_events、/rosout）

> 注：precheck 只证明「文件在/包在/端口空」，不证明端到端健康；起栈后按 TODO §2.2 逐条验证。
