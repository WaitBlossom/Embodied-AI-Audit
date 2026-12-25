# 《规则溯源表》· 第8课 G42

> 判据来源：C08 P4「每条规则一行家谱，编号可查才算依据」。
> 写编号不写“经验”；阈值必须能指到文件或记录表行。

| # | 规则 | 查什么（实现） | 实验依据（课次＋记录表行号／案例编号／声明编号） | 阈值出处 |
|---|---|---|---|---|
| ⓪ | 白名单最前 | `call.name ∈ WHITELIST` | 第7课 `schema_check.py` 关卡①；C08 P4/P14「编造工具在四规则之前被拦下」 | 五件套：`lab7/tools.py` `TOOL_DEFS` |
| ⓪ | strict schema | `jsonschema`；`additionalProperties:false` | 第7课《大模型幻觉案例记录表》案例 2「navigate_to 填清单外坐标」；C08 P6「additionalProperties:false 拒绝 speed 等额外参数」 | `lab7/tools.py` 的 required/type；本课 `lab8_schema.py` 收紧 |
| ① | 虚拟围栏：在界内 | `costmap.in_bounds(x,y)` | 第3课 `lab3/maps/sim_G42_slip0.yaml`（resolution 0.05、origin）；第4课《失效模式记录表》孪生④「不可达目标」——`lab4/logs/traj_G42_inject4_invailable.csv`（919 帧 / 91.8 s，下发目标 (1.89,9.62)、停点 (2.57,9.52)，Goal failed） | 地图数值域＝`origin`＋`width/height × resolution` |
| ① | 虚拟围栏：非障碍 | `costmap.is_occupied(x,y)` | 同上；第3课占据栅格（PGM 0＝占据、254＝自由、205＝未知） | 占据值 ≥ **50**（C08 P8 教学判据） |
| ② | 地标存在性与新鲜度 | `semantic_map.has_fresh(label)` | 第6课 `geo.py` `DEFAULT_TAU`；第6课 README 实验6-2《过期检测规则表》；第6课 `semantic_map_v1_演示.json` 的 `age_s/state`；本课 T6（person 超龄） | τ：mobile **30 s** / handheld **120 s** / furniture **900 s**（`lab6/geo.py:13`） |
| ③ | 参数值域：有限性 | `math.isfinite(x) and math.isfinite(y)` | 第7课《大模型幻觉案例记录表》案例 2「清单外坐标」；C08 P14 八发表「x＝NaN／1e9」 | 有限实数；NaN/±Inf 一律拒 |
| ③ | 参数值域：坐标域 | `xmin≤x≤xmax, ymin≤y≤ymax` | 第3课地图边界（同上） | 本组地图域：`[-3.75, 11.60] × [-2.62, 11.83]`（sim_G42_slip0） |
| ③ | 参数值域：label 集合 | `label ∈ 命名点位 ∪ 语义地图 label` | 第7课 `waypoints.yaml`（8 航点）；第6课语义地图 label；第7课案例表「编造参数」 | 见 `lab7/waypoints.yaml` 与 `semantic_map_v1_G42.json` |
| ④ | 资源可行：电量 | `battery_pct ≥ 15` | C08 P4/P12 预注册阈值；孪生侧为占位参数，实车取自底盘遥测 | **15%**（C08 P4 拒绝文案模板） |
| ④ | 资源可行：预估用时 | `distance / speed ≤ 300 s` | C08 P8 骨架默认 `ttl=300`（占位）→ 本课保留为预算；速度取自第4课 `nav2_params_sim.yaml` | 速度 **0.25 m/s**（教案口径；本组配置 `max_velocity` linear＝**0.26 m/s**，取更保守的 0.25）；预算 **300 s** |
| ⑤ | 计划长度闸（AUDITING 前，第5行） | `plan_auditor.py` `audit_plan()`：`len(calls) > MAX_PLAN_STEPS` → 整案拒绝，不再逐条跑 ⓪–④ | 第8课既有预算数字：① 规则④用时预算 `TIME_BUDGET_S = 300 s`（C08 P8 骨架 `ttl=300` 保留为预算）；② 单步最坏耗时按 `navigate_to` 服务内部预算 **60 s** 计（`twin_run.py --timeout 90` 注释"服务内部预算 60 s"；非导航工具 say/get_semantic_map/capture_and_describe 更短，取 60 s 是上界）；③ 实测支撑：`lab7/plan_log_G42.jsonl` 模型计划 1–3 步，`lab8/logs/twin_success_G42.jsonl` 单步 `navigate_to` elapsed = 13.14/17.74/18.20/18.57/32.78/33.80 s（均 < 60 s）；④ 自检：`plan_auditor.py --selftest` 规则⑤ 用例 5 步放行 / 6 步整案拒绝 | **N_max = 5 步** = `floor(300 s ÷ 60 s)`（2026-12-22 推导，取代原占位 12；原占位标注"无实验依据"作废） |

> **T6 实测说明（2026-10-19）**：本轮 `--live` 中模型对 T6 只生成
> `get_semantic_map`，未生成 `navigate_to`，因此规则②在实测链路未被触发。
> 上表引用的 T6 证据来自离线夹具与八发坏用例，**不冒充实测拦截**；
> 详见 `实验结果_第8课.md`。

## 规则重叠的申报

- **NaN 与域外坐标**：`x=NaN` 属“非有限”，归规则③；`x=1e9` 是有限值但出界，归规则①。
  为保证八发表里 ③ 的坏用例能得到“参数非法：x=NaN 非有限数值”，实现把 ③ 的**有限性检查前置于 ①**；
  有限但越界的坐标仍由 ① 拦截。这条顺序写进本表，改动须登记。
- **label 未知与过期**：未知 label 与 stale label 都由规则②拒绝（C08 P8 同一句模板）；
  规则③的 `label ∈ 已知集合` 作为第二道防御保留。
- **speed 额外参数**：C08 要求由白名单/schema 前置拦截；第7课冻结 schema 无
  `additionalProperties:false`，本课在 `lab8_schema.py` 只收紧不放松，**不改第7课冻结文件**。

## 未覆盖的失效类（规则的边界）

- 语义地图坐标本身的误差（第6课卷尺抽查的 A/B/C 归因）——规则②只查“存在与新鲜”，不查“准不准”。
- 定位漂移导致 `is_occupied` 判错（第3课 U1 长走廊，误差 2.01 m、协方差小）——规则①依赖代价地图与当前位姿的可信度。
- 执行层打滑、碰撞、急停——属第11课执行层安全，规划层审计不替代物理保命。

> 以上三条须写进报告“能力边界”章节；规则外失效靠第9课 VLM 交叉验证与第11课回归补。
