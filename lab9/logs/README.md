# 日志目录（logs）

| 文件 | 写入者 | 内容 |
|---|---|---|
| `vlm_calls_G42.jsonl` | `vlm_client.CallCounter` | 每次调用一行：时间戳、调用序号、分辨率、问题、配置、模型、图片路径、状态 |
| `vlm_measure_raw_G42.jsonl` | `vlm_measure.py` | 90 条原始记录：照片id、配置、题型、真值、回答、YOLO、三态、detail |
| `first_voyage_G42.jsonl` | `first_voyage.py` | 首航事件：plan/audit/exec/report |

## 纪律

- 计数器是**追加写**，不要手删/手改；课内上限 100 次/组；
- 正式实测前 `vlm_calls_G42.jsonl` 应不存在或为空；预演计数器在
  `../预演/logs/`，不要混用；
- 原始记录是报告数字的唯一依据；宽表的人工判读必须能回查到 raw 的 `calls` 序号；
- 日志不含 API 密钥；如果误把密钥写进日志，立即轮换密钥并删除该行；
- 含人像的原图路径会出现在日志中，日志同样只作本组核验，不入公共目录。
