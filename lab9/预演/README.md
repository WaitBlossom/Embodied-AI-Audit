# 预演目录（mock，非实测）

本目录所有内容由 `make_fixture.py` / `vlm_measure.py --dry-run` /
`make_arbitration.py --mock` / `make_report.py --mock` 生成，用于**验证代码可行性**：

- 合成图是 PIL 画的，不是教室照片；
- mock 回答是脚本写死的，不是 VLM 输出；
- 百分比/仲裁理由都是预演数字，**不得**填入正式表、报告、预测题或第10课看板；
- 正式表 `../VLM幻觉率实测表_G42.csv`、`../仲裁规则表_G42.md`、
  `../VLM幻觉率实测报告_G42.md` 仍为空模板，未被本目录改动。

## 生成与复算

```bash
cd ~/ProjectLab/lab9
python3 make_fixture.py                 # 合成图 + mock manifest + mock 回答
python3 vlm_measure.py --dry-run        # 90 次 mock 调用
python3 make_arbitration.py --mock      # 预演仲裁表
python3 make_report.py --mock           # 预演报告
python3 selfcheck_lab9.py               # 离线自检（会另建临时目录，不污染本目录）
```

计数器是追加写：`--dry-run` 重跑前要先清掉旧预演产物（只是 mock，不是实测），
否则 90 + 90 会触发 100 次/组上限：

```bash
rm -f 预演/logs/vlm_measure_raw_G42_预演.jsonl \
      预演/logs/vlm_calls_G42_预演.jsonl \
      预演/VLM幻觉率实测表_G42_预演.csv
```

## 文件

| 文件 | 说明 |
|---|---|
| `fixtures_images/01.jpg` … `20.jpg` | 合成图；带 `MOCK` 水印 |
| `vlm_manifest_mock_G42.csv` | 预演 manifest（真值/mock 标签） |
| `mock_answers.json` | 写死的 mock 回答 |
| `VLM幻觉率实测表_G42_预演.csv` | 预演宽表；备注列标“预演（mock，非实测）” |
| `logs/vlm_measure_raw_G42_预演.jsonl` | 90 条预演原始记录 |
| `logs/vlm_calls_G42_预演.jsonl` | 预演计数器（90 行） |
| `captures/*.jpg` | 预演原图归档 |
| `仲裁规则表_G42_预演.md` | 预演仲裁表，带 mock 横幅 |
| `VLM幻觉率实测报告_G42_预演.md` | 预演报告，带 mock 横幅 |
| `大模型幻觉案例记录表_VLM条目_预演.md` | 预演案例表 |

## 清理

本目录可随时删除并重新生成；删除前确认没有把人工笔记只写在这里。
正式证据不要放本目录。
