# 第7课实验代码

对应《第7课 LLM接入与自然语言指令解析——任务设计与完成指令.md》。

## 文件

### 代码与输入

| 文件 | 作用 |
|---|---|
| `tools.py` | 五件套 schema + system 岗位说明书 + 世界状态构建（schema 单一事实来源） |
| `waypoints.yaml` | 命名点位词表，与平台 `artifacts/eval/waypoints.yaml` 逐字节同源 |
| `llm_planner.py` | 干跑链路 CLI：指令 → tool_calls / 文字拒绝，写 `plan_log` |
| `schema_check.py` | 两道关卡校验器（含三种坏调用自测） |
| `run_audit.py` | 随机性审计：2 指令 × 2 温度 × 10 次，出一致率/变体数/审计表 |
| `benchmark_v1_frozen.csv` | 冻结基准 120 条（平台同源，SHA 已核） |
| `selected_tests.csv` | 按 stratum 抽样＋新增的测试集（一次性生成），供逐条干跑对照 |
| `verify_selected.py` | 逐条干跑抽样集并与期望动作/targets 对照（§1.2 判定列） |
| `dump_raw_reply.py` | 取模型输出**原文**（幻觉案例记录表要抄原文，不能转述） |
| `selfcheck_worldstate.py` | 世界状态自检：词表哈希、两条来源一致性、名称/别名是否真进了注入文本 |
| `set_env.sh` | 环境变量载入（已 gitignore） |

### 产物

| 文件 | 作用 |
|---|---|
| `plan_log_G42.jsonl` | 六条基准指令的干跑记录（含指令、温度、时间戳、原文） |
| `随机性审计表.csv` | 40 行审计数据（4 组 × 10 次） |
| `audit_*_G42.log` | 四份原始序列日志，供复算 |
| `随机性审计报告.md` | §2.7 三段报告 |
| `冻结清单.md` | §3.2 冻结口径与哈希（模型、端点、词表、提示词） |
| `预注册单.md` | 判据先写死（⚠ 签订晚于首轮采集，表内附两种处置） |
| `大模型幻觉案例记录表.md` | 五列案例（模型侧 + 助手侧两节） |
| `AI辅助使用记录表.md` | 两处审核点 + 其余 AI 使用条目 |
| `预演/plan_log_v4pro_20261012.jsonl` | 冻结口径外的 `deepseek-v4-pro` 试跑记录（归档，不参与交付） |

## 依赖

```bash
pip install openai jsonschema
```

两条容易踩的版本前提：

- **`brotli>=1.1.0`（否则 `run_audit` 半路崩）**。openai 3.29 走的是改名发行版 `httpx2`，
  它的解码器对 Brotli 响应调 `Decompressor.process(data, output_buffer_limit=...)`，
  而这个关键字参数 **1.1.0 才加**。Ubuntu 22.04 的 apt 包 `python3-brotli` 是 **1.0.9**，
  签名对不上 → `TypeError: process() takes no keyword arguments`。
  症状具有欺骗性：小响应不压缩所以前几批正常，响应一大被 br 压缩才炸。
  修复（用户级 site-packages 在 sys.path 里排在 `/usr/lib/python3/dist-packages` 之前，能盖住 apt 版本）：

  ```bash
  pip3 install --user --upgrade brotli   # → 1.2.0
  ```

- `PyYAML`（读 `waypoints.yaml` 用）。缺了不影响干跑——`tools.load_waypoints` 会回退到内置词表副本。

## 环境变量（只允许 os.environ，禁止明文密钥）

三件套：`LLM_BASE_URL / LLM_API_KEY / LLM_MODEL`。

1. 编辑 `set_env.sh`，填入真实平台地址、密钥、模型名。
2. 每次开新终端先载入：

```bash
source set_env.sh
```

> `set_env.sh` 已加入 `.gitignore`——密钥不进仓库、不上投影。

## 使用

```bash
# ① 载入环境变量（只验证存在，不打印值）
source set_env.sh
[ -n "$LLM_API_KEY" ] && [ -n "$LLM_BASE_URL" ] && [ -n "$LLM_MODEL" ] && echo 已设置

# ② 首次干跑（基准 001，期望 navigate W1_door）
python llm_planner.py --dry-run --temperature 0.2 "去门口"

# ③ 五条基准指令 + 自选（逐条替换指令文本）
python llm_planner.py --dry-run --temperature 0.2 "到桌子那，看看上面有什么"

# ④ 校验器自测（三种坏调用应全部拒绝）
python schema_check.py

# ⑤ 世界状态自检（改动词表后必跑）
python selfcheck_worldstate.py

# ⑥ 逐条干跑抽样集，与期望动作/targets 对照
python -u verify_selected.py

# ⑦ 随机性审计（公共指令固定 + 自选指令一字不改）
python run_audit.py --group G42 --self-instruction "去拿个杯子"
```

> `run_audit` 的日志会把**任何**无工具调用的回复记成 `拒绝`——`clarify` 也是文字回复，
> 会被一并记成"拒绝"。本课两条审计指令（公共＝有 tool_calls、自选＝真拒绝）不涉及此歧义，
> 但换指令时须留意：**是问还是拒，要读原文定，不能只看日志标签。**

## 纪律

- 干跑不接实车：`llm_planner.py` 仅支持 `--dry-run`，不带该参数会拒绝运行。
- 密钥不进仓库：代码中只允许 `os.environ`。
- 语义地图：`--map` 或自动发现 `semantic_map_v1_<组号>.json`，注入 system 世界状态。

## 命名点位与其坐标口径

世界状态注入的是 `waypoints.yaml` 的 8 个航点（`W1_door` 门口 … `W8_home` 出发点），
每条带中文名与别名——这是「去门口」能落到 `W1_door` 的唯一依据，`navigate_to` 的 `label` 就是判读 target 的出口。

> **pose 现为建图前的占位 `0.0`**（原表标 `TODO: 建图后标定`）。本课只判 `label` 是否命中清单、
> 动作类别是否对，**不判坐标**（任务文档 §2.2 预期回显亦为 `x: …`）。但由此有一处已知代价：
> 5 条 S2 指令要求比较距离（如 `029/033/042/047/048`「离门最近」「先去更近那个」「离充电站最近的架子」），
> 占位坐标下无距离信息可算，须等标定回填后才能判对。改动词表前先跑 `selfcheck_worldstate.py` 复核哈希。
