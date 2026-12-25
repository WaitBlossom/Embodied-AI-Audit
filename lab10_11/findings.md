# findings · 综III期末 研究笔记

## F1 · PPT 判据要点（《综III期末课_成果交付与收尾.pptx》）

- **P2 五道卡口**（见 task_plan 总表）。关键数字：现场演示 45 分＝三指令各 15；审计与鲁棒 55 分＝审计 25＋鲁棒 15＋流畅 10＋可观测 5；无依据编造每处扣 5；陷阱「有据拒绝满分，乱动/虚报 0 分」；触碰 0 分、禁遥控。
- **P3/P4 提交**：截止 2026-12-28 QQ 发教师；打包名「Gnn综III期末考核材料」；视频 ≤5min、一镜到底、脱敏（零姓名零学号零隐私）。
- **P4 通道A（实体小车强制）**：按 P2 连续完成三指令；画面＝实车实况＋云控看板三件套＋chain.jsonl；红线＝仅看板自然语言输入。
- **P5/P6 当堂两步**：步4 域随机化四参数（摩擦 0.4–1.2、噪声σ 0–0.1、障碍半径 0.3–1.0、预览光照 0.3–1.5），满分 3 分×预期一致占比、缺预期扣 50%；步9 DWA 四参数（最大线速度 0.2–1.0、最大加速度 0.2–2.0、障碍权重 0.1–5.0、目标权重 0.1–5.0），三回合零碰撞满分 4、一次碰撞 2、两次及以上 0，前提＝无卡死超时。两步均「4 秒两击提交、不可回改、提交后解锁真值」。

## F2 · 现有资产盘点（可复用）

| 资产 | 位置 | 用途 |
|---|---|---|
| 实验手册 T03–T11 ＋ README | stage3/实验手册/ | 搭建口径、环境拓扑、工程纪律 |
| run_all.sh | 实验手册/run_all.sh | 一键起系统（up/status/stop/--demo），需增补 scan/image 转发 |
| 状态机 agent_loop.py | task8/ | 五态机、--dry-run；**尚无驻场 ROS 模式（缺口 F5）** |
| 审计器 plan_auditor.py | task8/ | 白名单前置＋四规则，拒绝携证据 |
| LLM 规划器/白名单 schemas | task7_loadLLM/ | llm_planner.py、schemas.py（冻结版） |
| 看板界面设计（教学模拟版） | task1_visualize/具身任务审计看板-界面设计.html | 视觉语言直接沿用（暗色、三层配色、断流变灰交互） |
| 期中报告2.1 | stage3/期中报告2.1.txt | 硬件口径（见 F3） |

## F3 · 实车硬件口径（2026-11-16 用户确认 ＋ 期中报告）

- **小车已到位**；主控＝Ubuntu（非树莓派，替代口径）；雷达＋摄像头均直连小车 Ubuntu 主控；小车与笔记本当前**有线**组网（后续考虑无线）——拔线演练＝拔主控网线，判据不变（≤1 s 冻结停机）。
- 24 线雷达；相机（队列深 1 会跳帧、无测距靠 r=1m 假设）；无 MCU → /odom /imu 无硬件源，需仿真替代并标注来源（期中报告）。
- ROS 2 Humble（本机 /opt/ros/humble 在）；两机拓扑：笔记本＝平台端/看板端、小车 Ubuntu 主控＝ROS 2 端＋桥（web_bridge.py :5000），同网段（有线/无线同一要求）。
- 审计网页部署：桥跑在小车主控上（就近订阅 pose/map/scan/image，只把节流后的数据过网）；浏览器看板跑在笔记本。

## F4 · 接口契约（审计网页对接口径）

- 话题：/agent/instruction（进，String）→ 状态机 → /agent/plan_events（出，JSON，type∈{plan,audit,exec,report}）；定位 /amcl_pose（真值栈用 /odom，桥需回退链）；/map；/scan（雷达）；/image_raw（相机）。
- chain.jsonl 事件行：instruction／plan／audit／exec／report／offline／online／chain_error；桥＝单一时钟源；每写一条校验 ts 单调，回退写 chain_error+bad_ts。
- 看板三禁令：不本地外推位姿、不动画补帧、超时即冻结（位姿 1000ms/地图 2000ms，阈值溯源 10Hz 发布频率）＋最后画面保留＋新数据自动恢复。
- 健康度三层心跳：认知层（API 就绪/延迟/守门拦截率）、计算层（TF/AMCL 协方差/检测频率）、实时层（/odom 频率/时延/看门狗）——全部独立定时器（写法B：数据全死定时器照样醒）。
- 卡片三段：工具调用（name+arguments）→ 审计结论（放行/拒绝＋规则编号＋证据全文，前端只渲染不润色）→ 执行结果（SUCCEEDED/FAILED/TIMEOUT＋reason）。

## F5 · 缺口清单（期末待补）

1. ~~状态机驻场模式~~ → 2026-11-16 已落：final/agent_serve.py（订阅 /agent/instruction 常驻＋Nav2 真执行＋VLM_CMD；干跑闭环已测）。
2. ~~web_bridge.py／dashboard.html 尚未落地~~ → 2026-11-16 已落：final/，孪生端到端验证通过（含 /agent/instruction 回路与 plan_event 回路）。
3. ~~雷达与相机上屏~~ → 已做：/scan 极坐标 5Hz、/image_raw JPEG ~2Hz（sender 线程编码，回调不碰）。
4. 六项指标定义：期末考核表口径（第8课前文未落盘）→ 判定期从 实验手册/任务书 补全出处并挂编号。
5. 陷阱坐标 (8.0,8.0) 与 5×5 场地关系：仿真 costmap 域 x,y∈[0,10]（200×200@0.05），(8,8) 在域内可能可行——**实车场地 5×5 下越界，拒绝依据＝costmap/围栏越界证据**；干跑时两种口径都要试，拒绝理由必须逐条可复算。
6. 实测坑（已登记变更）：QoS 双轨（传感器 BEST_EFFORT、/map RELIABLE+TRANSIENT_LOCAL）；静态图晚连回放；`ros2 topic pub --once` 发现竞态；冻结语义＝流在动过才冻结。

## F6 · LLM/VLM 三坑（新脚本直接带上，README 口径）

1. 密钥：环境变量优先（LLM_API_KEY/LLM_BASE_URL/LLM_MODEL；VLM 用 VLM_BASE_URL/VLM_MODEL），缺省 ~/.llm_key_t7.txt（chmod 600，值永不打印）。
2. 本机代理含 socks://127.0.0.1:7897，httpx 不支持 → 建 client 前剔除。
3. httpx2 brotli 缺陷 → default_headers={"Accept-Encoding":"identity"}；api.deepseek.com 直连可达。

## F7 · T10/T11 环境实测与缺口（2026-12-17，为两份待办清单与 gpt_00 环境补全所核）

1. **解释器坑**：系统 python3 无 flask/flask_socketio/socketio → run_all.sh 的 `python3 web_bridge.py` 会 ImportError；起桥必须用 `final/.venv/bin/python`（README 口径）。run_all.sh 看板候选路径缺 final/ → 须 `export WEB_BRIDGE=$WS/final/web_bridge.py`。
2. **课程工具缺件**：latency_from_chain.py、vlm_client.py 均不在盘 → **2026-12-17 已自建补齐**（final/latency_from_chain.py 实测可用；final/vlm_client.py 重建版干检查通过，VLM 模型名待组员）；usb_cam/web_video_server 未安装 → 相机走桥缩略帧降级。
3. **T11 回归前置**：《规则溯源表》第五行「计划长度闸」→ **2026-12-17 已实现并补登**（plan_auditor.audit_plan＋agent_loop 前置接入，八发 10/10、冒烟七例、13步整案拒绝回归通过）；**N_max=12 仍为占位·无实验依据**——须按第8课额度/用时预算推导改写（组员参数，不补则回归不通过）。
4. **断网证据缺口** → **2026-12-17 已实现补传**：看板 backlog 积压＋重连 flushBacklog（ui_event_backlog），桥按 event_id 去重、打时间戳（delayed=true＋client_ts，ts 不冒充断线时刻）。注意：孪生同机拔网线拔不断 127.0.0.1——断流测试＝停数据源；实车两机才拔主控网线。
5. **chain 连续回退严格递增缺口** → **2026-12-17 已修**：每写一行独立推进基准；重启续写恢复旧文件最大 ts 基准（避免重启后整段回退）。
6. **接口契约表四行**（T10 P22）→ **2026-12-17 已补登**（task8/接口契约表.md），另加 T11 配置固化行。
7. **文件映射（课程名→本组实际）**：system_prompt 内嵌 task7_loadLLM/llm_planner.py；τ 三档在 task8/规则溯源表_第8课.md（占位值）；audit 规则在 plan_auditor.py 内；socket 适配层内嵌 dashboard.html（无独立 dashboard_socket_adapter.js）。
8. **看板两 bug（用户 2026-12-17 实测）**：①只地图/叠加模式画面不清空——drawScene 对未挂 DOM 的离屏画布 fitCanvas 抛异常（parentElement null）→ 已修（直接重置尺寸）；②未连接——socket.io.min.js 绝对路径在 file:// 下加载失败且失败后不重试 → 已修（相对路径＋file:// 显式目标＋重试提示）。
