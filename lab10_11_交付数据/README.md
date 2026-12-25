# G42 · lab10/lab11 交付数据包

给做第 10 课（云控看板/web_bridge）和第 11 课（联调/异常用例/回归）的组员。

## 内容

| 文件 | 说明 |
|---|---|
| `接口契约表_G42.md` | **核心**：统一话题名、技能白名单、命名点位、审计规则、阈值、三块配置 |
| `data/waypoints.yaml` | 8 个命名点位（lab7 单一事实源，pose 待标定）|
| `data/rules_traceability.md` | 五行守门规则溯源（lab8；第5行计划长度闸 N_max=5 已于 2026-12-22 补全）|
| `data/tools.py` | 工具 schema（`TOOL_DEFS`，白名单+参数判据）|
| `data/semantic_map_v1_演示.json` | 语义地图格式样例（演示数据，格式参照）|
| `data/stations.yaml` | 站位表（lab6，map 系位姿）|

## 组员开工前必读的三条纪律（来自课件）

1. **桥只搬运不加工**：回调里只 `emit`，坐标变换/图片编码/落盘/节流都不放回调（回调一堵 spin 就堵）。位姿 10 Hz、地图变化时发。
2. **监控者必须有独立心跳**：断流看门狗用独立 `setInterval`（写法 B），判断绝不能写进数据回调（写法 A＝被监控对象一停、监控逻辑跟着停）。
3. **改配置＝改系统＝全量回归**：提示词/规则/阈值/Nav2/看板阈值任一处改动，都要记三块版本号并全量回归；赛前只跑不改。

## 已知缺口（组员需要知道的坑，避免被坑）

| 缺口 | 影响 | 建议 |
|---|---|---|
| **waypoints 所有 pose 仍是 (0,0,0)** | `navigate_to(label)` 无法真正导航 | 需 lab3 建图后标定回填，实车联调前必须补 |
| ~~计划长度闸（规则⑤）未推导~~ **已补 2026-12-22** | 回归前置硬门 | `N_max = 5 = floor(300 s / 60 s)`，已写入规则溯源表第五行、契约表与 `lab8/plan_auditor.py`（5 步放行 / 6 步整案拒绝，自检通过） |
| **lab5 `camera_info.yaml` + 工作阈值 `conf_th` 未完成** | /image_raw 无内参、检测无入口门 | 相机已通、标定待做；做完回填契约表第五节 |
| **lab6 正式 `semantic_map_v1_G42.json` 未产出** | 规则②地标存在性依赖它 | 用 lab5 阈值 + 标定 fx/cx 跑孪生侧 |
| ~~lab9 VLM 三件套字段名未逐字核对~~ **已核 2026-12-22** | C11 三接缝故障之一 | 已写入契约表第六节：VLM=DeepSeek (`https://api.deepseek.com` / `deepseek-v4-flash`，key 在本地 `lab9/set_env_vlm.sh`)；strict 三句原文与三件套字段名逐字列出 |
| **六条异常用例的来源课次** | C11 要求异常必溯源 | 见 C11 P8：①第8课T1 ②第6课挪物+第9课 ③第10课 ④第8课规则④ ⑤第7课 ⑥第8课T4 |

## 源目录对应

- lab7：工具 schema（`tools.py`）、点位（`waypoints.yaml`）、LLM 解析器
- lab8：状态机 + 审计规则（`rules_traceability.md`）、发布 `/agent/instruction`、`/agent/plan_events`
- lab5：相机 `/image_raw` + 检测 `/detections` + `conf_th`
- lab6：语义地图 + 站位 + 卷尺抽查
- lab3：地图 `/map`、AMCL `/amcl_pose`
- lab9：VLM 三件套 `capture_and_describe`
