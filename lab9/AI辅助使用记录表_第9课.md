# AI 辅助使用记录表 · 第9课

> 组号：G42 ｜ 日期：2026-10-27 ｜ 记录人：________
>
> 说明：本目录的 `vlm_client.py`、`cross_check.py`、`vlm_measure.py`、
> `make_arbitration.py`、`make_report.py`、`first_voyage.py`、`make_fixture.py`
> 由 AI 助手起草/协助，人工逐项核验后才可进入实测链。**离线自检通过只证明代码
> 能跑通，不证明 VLM 实测数据已产生**；正式表与报告仍为空，待上传图片/相机。

## 一、AI 起草后必审四点（C09 P14）

| # | 审查点 | 代码位置 | 本目录现状 | 核验方式 | 结论 |
|---|---|---|---|---|---|
| 1 | resize 是否在 imencode 前 | `vlm_client.py`：`resize_to_width()` → `encode_jpeg()` | 是；始终输出 640 宽 | `selfcheck_lab9.py` 构造 1000×500 图，断言 640×320 | 待人工复核 |
| 2 | data URL 前缀是否正确 | `vlm_client.py`：`jpeg_data_url()` | `data:image/jpeg;base64,` | 自检断言前缀与 base64 可解码 | 待人工复核 |
| 3 | temperature 是否 0.1 | `vlm_client.py`：`TEMPERATURE = 0.1` | 是 | 自检断言常量与请求元数据 | 待人工复核 |
| 4 | 是否取同帧 YOLO | `yolo_source.py` / `vlm_measure.py` manifest | 首航：`--yolo-labels` 或 ROS `/detections`；20 张实测：manifest 的 `YOLO标签` 列（同一图片离线检测结果） | 自检检查 manifest 列；首航干跑检查三件套含 yolo | 待人工复核 |

> 第 4 点的口径：20 张是静态图片，不是相机实时帧；“同帧”指**同一张图片**的
> YOLO 标签。若课堂要求实时 `/detections`，把图片显示给相机后由第5课节点检测，
> 再把标签填入 manifest，或用 `--yolo-source ros` 跑首航。

## 二、逐项记录

| 编号 | 日期 | 任务 | AI 产出 | 人工核验点 | 核验结论 | 证据 |
|---|---|---|---|---|---|---|
| A1 | 2026-10-27 | VLM 客户端 | `vlm_client.py`：640 宽、JPEG/data URL、三句约束、三件套、计数器 | 四点必审；mock 首拍回显 | 离线自检通过；真实 API 未调用 | `selfcheck_lab9.py` 输出 |
| A2 | 2026-10-27 | 三态交叉验证 | `cross_check.py`：MAP/否定优先/未提及不比较/三态 | 20 条离线断言，含否定句、别名、无人机假朋友 | 20/20 PASS | `python3 cross_check.py --selftest` |
| A3 | 2026-10-27 | 90 次协议 | `vlm_measure.py` + `vlm_stats.py`：真值先写、两配置、宽表/JSONL | 20 行模板、90 条 mock 调用、人工列留空 | 预演通过；正式表未改 | `预演/` 与自检输出 |
| A4 | 2026-10-27 | 仲裁规则 | `make_arbitration.py`：四情形、数据理由、来源行号 | 用 mock 表生成，检查四行齐全、比例带分子/分母 | 预演通过；正式表仍为模板 | `预演/仲裁规则表_G42_预演.md` |
| A5 | 2026-10-27 | 报告 | `make_report.py`：三段式 + 偏差 + 待补证据 | 检查 mock 横幅、三段结构、无伪造实测 | 预演通过；正式报告仍为模板 | `预演/VLM幻觉率实测报告_G42_预演.md` |
| A6 | 2026-10-27 | 全栈首航 | `first_voyage.py`：plan→audit→exec→capture→report | 干跑成功链/拒绝链；事件顺序；不调服务 | 预演通过；真实导航/相机未执行 | `selfcheck_lab9.py` G1（临时目录，已清理） |
| A7 | 2026-10-27 | 预演夹具 | `make_fixture.py`：20 张合成图 + mock 回答 | 合成图水印、mock 回答非实测、只写 `预演/` | 已生成；不得当实测 | `预演/README.md` |
| A8 | 2026-10-27 | 离线验收 | `selfcheck_lab9.py`：A–H 共 14 项 | 无相机/不联网/不写正式表；逐项断言 | 14/14 PASS；真实 API/ROS/相机仍未测 | `python3 selfcheck_lab9.py` |

## 三、AI 产出的已知限制（人工必须知道）

1. **mock 不是实测**：`make_fixture.py` 的回答是写死的，用于验证代码；
   它与 VLM 的真实行为无关。预演百分比不得填入正式表或预测题。
2. **cross_check 只比存在性**：人数错但画面中有人时仍为 consistent；
   Q1 必须人工判读。
3. **YOLO 80 类边界**：灭火器不在 COCO 80 类内；YOLO 无该类不能反证 VLM 错。
4. **本机 cv2/NumPy ABI 不兼容**：相机路径 `grab_camera()` 可能失败；
   本目录用 `--image` + PIL 绕开。真实相机前需修复环境。
5. **无真实密钥**：未调用任何 VLM API；`VLM_*` 环境变量只检查存在，不打印值。

## 四、签字

| 角色 | 姓名 | 签字 | 日期 |
|---|---|---|---|
| 代码审查 |  |  |  |
| 实验主试 |  |  |  |
| 审核员 |  |  |  |
