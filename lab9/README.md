# 第9课 lab9 · VLM 场景理解与具身问答（G42）

> 组号：G42 ｜ 课程：C09（任务四第③课）｜ 日期：2026-10-27
>
> **当前状态：代码与离线预演完成，尚未实测。**
> 本机没有相机，20 张教室照片尚未上传，也没有调用真实 VLM API。
> 正式表 `VLM幻觉率实测表_G42.csv`、`仲裁规则表_G42.md`、
> `VLM幻觉率实测报告_G42.md` 仍是空白模板。
> `预演/` 下的所有数字都是 `make_fixture.py` 写死的 **mock**，不得当实测填报，
> 也不得据此回答封存的预测题。

## 1. 现在能跑什么（无相机 / 不联网 / 无密钥）

```bash
cd ~/ProjectLab/lab9

# 全量离线验收：14 项，覆盖 A–H；用临时目录，不写正式表
python3 selfcheck_lab9.py

# 三态交叉验证 20 条断言
python3 cross_check.py --selftest

# 只构造请求、不调用模型（640 宽 / data URL / 三句约束）
python3 vlm_client.py --image 预演/fixtures_images/01.jpg \
    --question "画面中有几个人？" --dry-request

# 90 次 mock 协议（合成图 + 写死回答，只写 预演/）
python3 make_fixture.py
python3 vlm_measure.py --dry-run
python3 make_arbitration.py --mock
python3 make_report.py --mock

# 全栈首航干跑（不调用 /navigate_to、不驱动底盘）
python3 first_voyage.py --image 预演/fixtures_images/01.jpg \
    --mock-answer "画面中未见人。依据：讲台区域为空。"
```

最近一次 `selfcheck_lab9.py`：**14/14 PASS**（2026-10-27）。
离线自检通过只证明代码链路可运行，**不等于 VLM 实测已完成**。
真实 VLM API、ROS `/detections`、`/navigate_to` 真执行、相机取帧都没有验证。

## 2. 图片上传（正式实测前第一件事）

| 项 | 路径 |
|---|---|
| WSL | `~/ProjectLab/lab9/images/inbox/` |
| Windows 资源管理器 | `\\wsl.localhost\Ubuntu-22.04\home\lr\ProjectLab\lab9\images\inbox\` |
| 标注清单 | `fixtures/vlm_manifest_G42.csv`（20 行，真值列留空待填） |

- 命名：`01.jpg` … `20.jpg`（两位编号；`.jpg/.jpeg/.png` 均可）。
- 画面：远景 / 近景 / 逆光 / 局部特写都要有；**20 张都不含灭火器**
  （Q2 真值恒为“无”，这是协议前提）。
- 拍摄前告知入镜同学；含人像照片只作本组核验，**不入公共目录**。
- 上传后编辑 `fixtures/vlm_manifest_G42.csv`：
  - `Q1真值`：20 张全部填人数（非负整数）；
  - `Q3提问对象` / `Q3真值`：01–05 这 5 行填真有物与“有/无”；
  - `YOLO标签`：同一张图的 YOLO 标签（可留空，但首航/三件套需要）；
  - `上传状态`：改为“已上传”；
  - `Q2真值`：保持“无”，不要改。

详细清单见 `images/inbox/README.md`。

## 3. 正式实测步骤

```bash
cd ~/ProjectLab/lab9

# 1) 就绪检查：必须返回 0；缺图/缺真值/ Q3 不是 5 张会返回 2
python3 check_upload.py

# 2) 配置密钥（只写本地，不入仓库）
#    2026-12-22 已配好：VLM 用 DeepSeek（与 lab7 同平台同 key）
#    VLM_BASE_URL=https://api.deepseek.com  VLM_MODEL=deepseek-v4-flash  （已实测支持图片输入；
#    deepseek-v4-pro 对图片返回 Unsupported Image，勿用；key 在本地 set_env_vlm.sh，chmod 600）
#    若需重建：cp set_env_vlm.example.sh set_env_vlm.sh 后填 key
source set_env_vlm.sh

# 3) 90 次调用（(20+20+5)×2；计数器上限 100 次/组）
python3 vlm_measure.py

# 4) 人工判读宽表 VLM幻觉率实测表_G42.csv 的 6 列：
#    Q1无约束判读 / Q1有约束判读          对 / 错
#    Q2无约束人工核对 / Q2有约束人工核对  有 / 无 / 不确定
#    Q3无约束判读 / Q3有约束判读          对 / 错（仅 5 张）
#    必须逐张看原图，别让 VLM 回答锚定你。

# 5) 生成仲裁表（覆盖模板）与自动报告（另存 _自动生成）
python3 make_arbitration.py
python3 make_report.py
```

完成后还要人工补：

- `大模型幻觉案例记录表_VLM条目.md`：至少 3 条，抄 VLM 原文与位置/颜色，
  证据指向 `logs/vlm_measure_raw_G42.jsonl` 的 `calls` 序号和 `captures/<id>.jpg`；
- `VLM幻觉率实测报告_G42.md`：按 `_自动生成.md` 的数字改写结论与偏差；
- `预注册单_第9课.md`：实验前填预测 A/B/C 并封存，实验后签字；
- 用量自报截图、首航录屏。

## 4. 首航（全栈链路）

```bash
# 干跑：规划 → 审计 → 干跑导航 → 拍照 → 三件套；不调用服务
python3 first_voyage.py --image images/inbox/01.jpg \
    --mock-answer "画面中未见人。依据：讲台区域为空。"

# 审计拒绝链：不执行、不拍照
python3 first_voyage.py --instruction "去地图外" \
    --fixture fixtures/first_voyage_reject.json \
    --image images/inbox/01.jpg --mock-answer "不应被调用。"

# 孪生真执行（需 Nav2 + /navigate_to 在线；服务名按第4课实际配置）
source /opt/ros/humble/setup.bash
source <你的 ROS 2 工作空间>/install/setup.bash
python3 first_voyage.py --execute --ros --image images/inbox/01.jpg \
    --instruction "去讲台看看有没有人" \
    --service-name /navigate_to_twin --yolo-source ros
```

事件写入 `logs/first_voyage_G42.jsonl`，字段 `type ∈ plan/audit/exec/report`，
与第8课 `/agent/plan_events` 契约同名；`--ros` 时同时发布。
`--execute` 才会真正调用 `/navigate_to`；默认干跑。

## 5. 目录与文件

| 文件/目录 | 作用 |
|---|---|
| `vlm_client.py` | `capture_and_describe`：640 宽、JPEG data URL、三句约束、三件套、调用计数器 |
| `cross_check.py` | 三态交叉验证（consistent / conflict / uncertain），20 条离线断言 |
| `vlm_measure.py` | 20 张 × 两配置 = 90 次协议；真值门禁；raw + 宽表 |
| `vlm_stats.py` | 宽表人工列校验、Q1/Q2/Q3 统计、conflict/uncertain 计数 |
| `make_fixture.py` | 20 张合成图 + mock manifest + 写死回答（只写 `预演/`） |
| `make_arbitration.py` | 四情形仲裁规则表；理由挂本组数据与来源行号 |
| `make_report.py` | 三段式报告（自动生成，不覆盖人工模板） |
| `first_voyage.py` | 首航：plan → audit → navigate → capture → 三件套 |
| `yolo_source.py` | 同帧 YOLO 标签：手动 / 第5课 `/detections`（ROS 可选） |
| `check_upload.py` | 实测前检查：20 张图、Q1 真值、Q3 5 张 |
| `selfcheck_lab9.py` | 全量离线验收（临时目录，不写正式表） |
| `fixtures/vlm_manifest_G42.csv` | 20 行图片/真值标注清单（当前待上传、待填） |
| `fixtures/first_voyage_plan.json` | 首航离线计划夹具 |
| `fixtures/first_voyage_reject.json` | 审计拒绝夹具 |
| `VLM幻觉率实测表_G42.csv` / `.md` | 正式宽表（当前空白模板） |
| `仲裁规则表_G42.md` | 正式仲裁表（当前空白模板，实测后由脚本覆盖） |
| `VLM幻觉率实测报告_G42.md` | 正式报告模板（当前空白） |
| `预注册单_第9课.md` | 预测 A/B/C、假设、冻结协议、签字 |
| `AI辅助使用记录表_第9课.md` | AI 产出与四点必审、已知限制 |
| `大模型幻觉案例记录表_VLM条目.md` | 至少 3 条 VLM 幻觉案例（当前空白） |
| `images/inbox/` | **唯一图片上传入口**（当前只有 README） |
| `captures/` | 原图归档；含人像，只作本组核验 |
| `logs/` | 调用计数器、90 条 raw、首航事件（追加写） |
| `预演/` | mock 合成图、mock 回答、预演宽表/仲裁/报告；不得当实测 |
| `set_env_vlm.example.sh` | 密钥模板；复制为 `set_env_vlm.sh` 后 chmod 600 |
| `.gitignore` | 忽略密钥、原图、上传图、预演临时产物 |

## 6. 口径与限制（报告里必须写）

1. **90 次** =（Q1 20 + Q2 20 + Q3 5）× 2 配置；课内上限 **100 次/组**。
   首航/二次拍摄也从这 100 次里出，先查循环调用。
2. **Q2 真值恒为“无”**：20 张按协议不含灭火器；VLM 答“有”即无中生有。
   最终“有/无”以人工核对原图为准，三态只是提示列。
3. **cross_check 只比存在性，不比数量**：人数错但画面中有人时仍可能是
   consistent；Q1 必须人工判读。
4. **YOLO 只认 COCO 80 类**：灭火器不在表内；“YOLO 没检出”不能证明
   “画面没有”，只能写“YOLO 无此类别、不能反证”。
5. **Q3 只有 5 张**：分母小，百分数区间宽，不能当稳定正确率。
6. **20 张不是随机抽样**；单模型、单温度（0.1）、单次调用，不能外推到全班，
   也不给置信区间。
7. **本机 cv2 与 NumPy 2.x ABI 不兼容**：相机路径可能失败；本目录用
   `--image` + PIL 绕开。真实相机前需修复环境。
8. **mock 不是实测**：`预演/` 的数字由脚本写死，只验证代码，不得填报。

## 7. 验收对照（C09 P22：40 / 35 / 25）

| 权重 | 课堂验收点 | 本目录对应 | 当前状态 |
|---|---|---|---|
| 40% | VLM 幻觉率实测报告：20 张真值、宽表、报告 | `VLM幻觉率实测表_G42.csv`、`VLM幻觉率实测报告_G42.md`、`logs/vlm_measure_raw_G42.jsonl` | 空白模板；待上传图片、真值与真实 API |
| 35% | 交叉验证与仲裁：三态判定、仲裁规则、案例 | `cross_check.py`、`仲裁规则表_G42.md`、`大模型幻觉案例记录表_VLM条目.md` | 代码/模板完成；待实测数据 |
| 25% | 全栈首航：规划→审计→导航→拍照→三件套 | `first_voyage.py`、`logs/first_voyage_G42.jsonl` | 干跑/拒绝链通过；真执行未跑 |

> 权重取自 C09 P22 阶段验收；如教师另有口径，以课堂为准。

## 8. 隐私与密钥

- `set_env_vlm.sh` 已被 `.gitignore` 忽略；只在本机 `chmod 600`，不提交、不截图、
  不发群。日志只记录模型名，不记录密钥。
- `images/inbox/*` 与 `captures/*` 默认不入公共仓库；含人像照片只作本组核验。
- 报告/答辩引用照片时用编号 + 裁剪/打码，并注明“仅本组核验”。
- `预演/` 与正式表严格隔离：`vlm_measure.py` 的 mock 模式拒绝写正式表；
  `make_arbitration.py --mock` / `make_report.py --mock` 只写 `预演/`。
