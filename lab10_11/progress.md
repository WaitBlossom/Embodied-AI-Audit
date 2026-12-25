# progress · 综III期末 会话日志

## 会话 1 · 2026-11-16（当堂两步实验日）· 规划启动

**完成：**
- 提取《综III期末课_成果交付与收尾.pptx》全部 7 页：五道卡口判据、12-28 提交清单、双通道要求、当堂步4/步9 参数。
- 盘点现有资产：实验手册 T03–T11＋README、run_all.sh、task8 状态机/审计器、task7 规划器、task1 看板设计、期中报告硬件口径。
- 建立 final/ 规划三件套（task_plan.md／findings.md／progress.md）。

**结论：**
- 通道A 主线＝三指令现场演示＋审计看板三件套＋chain.jsonl；审计网页是核心交付物之一，本轮起建。
- 手动证据（录屏/签核/场地布置/当堂两步）明确留给用户；Claude 负责环境、代码、模板与干跑。

**用户确认（2026-11-16）：**
1. 实车已到位：主控＝Ubuntu（非树莓派），雷达＋摄像头直连主控，小车↔笔记本当前有线（后续考虑无线）→ Phase 3/4 可提前，审计网页桥部署在小车主控。
2. 不管当堂课 PDF——当堂两步（步4/步9）完全用户侧，本规划不再安排准备工作。
3. 需要「直观的期末所需材料」总览——本轮出可视化总览页（artifact）。

**仍待确认：**
1. 组号 Gnn（命名族、打包名）
2. 演示场地与日期（决定建图与布置安排）

**下一步：**
- [x] 出「期末验收材料总览」可视化页 → final/文档/overview.html（本地打开；Artifact 托管被拒：会话以 ANTHROPIC_AUTH_TOKEN 认证，需 claude.ai 登录，不影响本地交付）。
- [x] P1.1 审计网页（web_bridge.py＋dashboard.html）→ 孪生端到端验证通过（详见下）。
- [x] P1.2 状态机驻场 agent_serve.py → 干跑闭环验证通过。
- [ ] P1.3 三指令孪生干跑（巡检/寻物/陷阱，含陷阱有据拒绝两口径）。
- [ ] P1.4 模板起草（签核表/核验表/台账/判定书/答辩骨架）。

**本轮实测（2026-11-16，孪生平台真跑）：**
- 冒烟六项全过：socket 连接｜pose 10Hz/scan 5Hz/map 送达｜指令入链｜offline/online 入链｜chain 单调｜ROS audit 事件经桥赋时上屏、拒绝证据原文保留。
- 指令回路：看板 nl_instruction → /agent/instruction 收到原文。
- 端到端干跑：指令→plan→audit(放行+证据)→exec→report(完成+三段式)→chain.jsonl 全链。
- 踩坑并登记：QoS 双轨、静态地图晚连回放、topic pub --once 竞态、冻结语义修正。
- 用户实测反馈「未找到桥」→ 修复：flask_socketio 不托管 socket.io.js（握手处理器接管）→ vendor socket.io.min.js v4.7.5＋桥路由；file:// 双击打开自动找桥（?bridge=IP:5000）。
- 用户布局反馈 → 看板改版：地图与雷达同窗口三档切换（只地图/只雷达/叠加）、相机固定窗口、ResizeObserver 防裁切。
- 用户反馈 → 布局锁死（横幅悬浮不顶布局、整页不滚、上方窗口尺寸稳定）、证据链固定 160px 内滚动、桥与状态机各自后台日志（final/logs/）——冒烟复验全过。
- 已知行为：python-socketio 测试客户端断开后残留 websocket 升级请求会留 400 日志行（werkzeug 拒非握手报文）；浏览器自动回退 polling，不影响功能。

## 会话 2 · 2026-12-17 · T10/T11 清单提取与环境补全

**完成：**
- 提取 task10.pptx（24 页）与 task11.pptx（23 页）全文 → 落 `final/文档/待办清单_第10课.md`、`final/文档/待办清单_第11课.md`：环境检验节（含本机实测状态）、脚本/工具位置表（逐项标注**老师/自己**）、预注册单、两课验收（T10 30/40/30、T11 30/50/20）、作业与纪律。
- 实测本机环境并落 `final/文档/gpt00环境补全.md`：答复 gpt_00 TODO §1.1 差异表 12 条（11 条证实）、§1.2 文件清单在盘/缺件映射、LLM 三坑、precheck 脚本实跑输出要点。
- 实跑 gpt_00/precheck_t10_t11.sh（只读探测，报告存 /tmp/gpt00_env/）。

**结论（见 findings F7）：**
- T11 回归前置不满足：规则溯源表第五行「计划长度闸」缺失/占位 → 须先推导 N_max。
- 缺件：latency_from_chain.py、vlm_client.py、usb_cam、web_video_server；起桥必须用 final/.venv/bin/python。
- 两个待修缺口：断网事件无缓冲补传（拔线证据缺口）；chain 连续回退时 chain_error 与业务行同 ts 违严格递增。

**下一步：**
- [ ] 计划长度闸推导（N_max）补入《规则溯源表》第五行＋plan_auditor.py 实现（T11 回归前置）
- [ ] latency_from_chain.py 自写或向老师取；vlm_client.py 重建（VLM_CMD 接入）
- [ ] 契约表新增四行（T10 P22）
- [ ] 断网补传机制或如实标记证据缺口（T10 拔线录屏前决定）
- [x] 按用户反馈收敛：新增《简明执行手册_T10T11.md》（环境搭建优先、直白步骤、组员参数清单）与《gpt00审查意见.md》（照做会出错的 5 处＋与本组不符的 4 处）；两份详细《待办清单》降为细节参考
- [x] **环境实跑通过（2026-12-17 15:26）**：run_all.sh up 四项健康检查全过（网关/桥接/地图/导航栈，日志 ~/sim_ops/logs/run_1217_152541/）→ web_bridge.py（.venv，:5000，位姿走 /odom 回退＝真值栈无 AMCL 属预期）→ agent_serve.py --dry-run（带 LLM 环境）→ socket 真链路发「去门口看看」：instruction→plan（navigate_to W1_door 8.6,5.2，A段≈0.95s）→audit 放行→exec 干跑→report 完成，chain.jsonl 新增 5 行、ts 单调全 mono:true；/odom 实测 10.1 Hz（1000ms 阈值溯源成立）。探针复现已知坑：/scan 默认 RELIABLE 订阅收不到（BEST_EFFORT），桥侧已按双轨 QoS 处理不受影响。
- [x] **T10/T11 软件端完成（2026-12-17 下午，变更登记见 task_plan）**：①看板两 bug 修复（地图窗口不清空＝离屏画布 fitCanvas 空父节点异常；未连接＝绝对路径＋无重试）②chain 严格递增修复＋重启续写基准恢复 ③断网补传（backlog＋ui_event_backlog 去重）④计划长度闸第五行实现＋溯源表补登＋回归（八发 10/10、冒烟七例、13步整案拒绝）⑤latency_from_chain.py 自建实测 ⑥vlm_client.py 重建（干检查过）⑦契约表 4+1 行、预注册单×2、AI辅助表（6条）、用例表 14 条预填、config_lock.sh 首锁、降级阶梯成文。复验：新桥＋新状态机全链路 instruction→plan→audit→exec→report 通过；浏览器已自动重连新桥。
- [x] **孪生跑穿3次练习（2026-12-17 16:05）**：真执行链 3×「去门口看看」全部 完成、卡片流完整、证据链在写。数据落 tables/latency.csv：A=4164.9/1999.4/1608.7 ms、总=11783.9/2203.9/1812.1 ms；中位数 A=1999.4、B=2.1、C=202.3、总=2203.9 ms；run1 人工对账与脚本一致（J3 ✓）。run1 车真导航 home→门口（C=7.6s）；run2/3 车已在目标旁（孪生无复位，C≈0.2s，实车每次同起点）。⚠️ 过程故障两条（如实记）：①15:52 第一轮练习被**双状态机污染**——此前 kill 只杀了 shell 包装、python 本体残留（干跑＋真执行并存），已清干净并重跑；②15:57 平台重启后旧桥 DDS 与新状态机发现失效（指令入链但无人响应）——重启桥后恢复。教训：杀后台进程必须按 python 进程名杀并核对 ps；平台重启后桥必须一并重启。
- [x] **E03 断流冻结（17:51）**：抓到两个监控架构级缺陷并修复——D6 后台标签页节流（Worker＋localStorage）＋D7 桥无限重发最后一条数据（版本门控＋stamp 判龄）＋D8 Worker 发空对象（compute 修复，用户标签页报错定位）。终测：停源→1009ms 检测冻结→offline/online 入链→自动恢复。E03 PASS。
- [x] **突袭＋回归＋固化（18:14–18:16）**：删「不得编造工具或参数」→ 1/5 行为改变（E02 拒绝→完成，区间 B）→ 回退 hash 一致＋复跑确认；chain 时钟回退注入复测 ✓；冒烟集 5/5；重新锁定 锁定_20261217_181642_回归后；prompt_comparison/证据链条目/thresholds 三表落盘。

## 会话 3 · 2026-12-18 · p10/p11 汇总与目录整理

**完成：**
- 新建 `final/实验结果汇总_T10T11.md`：一页汇总 T10 云控台（五步接真/E03 冻结 1009ms/看板 v7）、T11 联调（跑穿 3/3 中位数总延迟 2203.9ms、14 用例、异常 8 条 7 PASS＋E02 FAIL、突袭 1/5、固化 210706、N_max=13、τ=G42 实测值）、幻觉率官方实测（88 次真实 VLM 调用：Q1 计数 100%、Q2 无中生有 0%、Q3 strict/lax 各 3/4）、缺陷台账 8 条、剩余缺口。
- 目录整理：新建 `final/文档/`，16 件文档/参考件 git mv 归档；顶层只留规划三件套＋README＋汇总＋运行件＋数据目录；删除误入库 `__pycache__`（3 个 .pyc）与空 `vlm_images/`；全仓 `final/文档/…` 引用同步（变更登记 2026-12-18 行）。
- 核实：logs/vlm_measure.jsonl 168 行＝预演 80＋官方 88 两轮留档；官方表 40 行与 photos/truth.csv 一致；Q3 唯一错题＝照片04「全是男生」（两配置判读失败，判读规则存疑已留痕可复核）。

**下一步（同汇总 §五）**：实车全部项、E02 复测、预注册押注回填、录屏归档、赛前锁定与清单、教师双签。

## 会话 4 · 2026-12-24 · 接入小车：检测接口改造＋dashboard/ 目录整理

**用户要求**：接入小车——检测网页接口要怎么改；网页相关文件整理到 dashboard/ 下。

**完成：**
- 网页三件套 `git mv` 入 `final/dashboard/`（web_bridge.py＋dashboard.html＋socket.io.min.js，git 保留改名历史）；桥内 ROOT=HERE.parent → chain.jsonl 与 logs/ 仍落 final/ 顶层，路径契约不变。
- 桥新增 `/detections` 订阅（契约表「检测节点→看板」行此前链路未接）：RELIABLE＋VOLATILE QoS（G42 detector_node 默认 RELIABLE 发布，BEST_EFFORT 订阅不匹配收不到框）；bbox 原图 640×480 空间原样上屏 2Hz 仅新消息；vision_msgs 缺件＝诚实降级（本机实测未装：桥 import 分支关闭 /detections 并留痕，不崩）。
- 实车相机口径：_decode 增 yuyv/yuv422_yuy2（usb_cam 默认 pixel_format，本机孪生为 rgb8 两类都通）；image 事件增 orig_w/orig_h 供看板检测框等比映射。
- 看板 v8：检测心跳灯（5FPS→2000ms 冻结：灯红＋框变淡＋offline/online 入链）、计算层健康度增检测 Hz、相机窗口检测框叠加（object-fit:contain 等比映射，class_id＋score 只渲染不润色；无检测数据＝空画布不编造）、缺桥提示/页脚随 dashboard/ 路径同步。
- config_lock.sh 审计台三路径、README（文件表/启动命令/实车接入口径表/环境变量）、简明执行手册起桥命令同步。
- 验证（本机静态）：py_compile＋模块 import（含 vision_msgs 缺失分支）＋Flask 四路由 serve（/ 返回 v8 页面、socket.io.min.js、healthz、chain.jsonl）＋node 语法检查主脚本与 Worker blob 全过。

**待用户回归（孪生/实车）**：起新桥跑一遍孪生冒烟（指令→卡片流→链单调）；实车现场小车主控 `sudo apt install ros-humble-vision-msgs`＋起 detector_node 后确认看板出框；回归后重新 config_lock.sh（赛前锁定本已列待办）。

**接入小车剩余缺口（非网页侧，README 实车接入口径表已列）**：waypoints W1–W8 pose 标定、审计围栏域改实车地图域、detector_node.py＋yolo_post.py＋onnx 模型拷入本组 task5_camera/、VLM_CMD 实车口径。
