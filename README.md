# 日前电价预测与申报辅助 · 最小闭环 Demo

> 第 4 步交付物：**最小可运行闭环 demo + 自测记录**
> 一条命令跑通「CSV 输入 → 基线预测+置信区间 → 规则校验 → LLM 解读 → 人工确认 → 全程留痕」，正常与异常路径都有可复现的证据。

## 0. 在线演示（已发布，可直接点开）

**演示台地址**：https://a50907c772791f00e.app.workbuddy.host/?sharecode=OXYUAFBLLO

- 链接里的 `?sharecode=...` 是访问凭据，转发/粘贴时请整条带上，缺了会打不开。
- 打开后：首页 6 个一键用例按钮 + CSV 上传表单 → 点任意用例即生成一次真实运行，可看曲线、风险标签、建议草稿、人工确认，以及「日志」页的全部留痕。
- 线上是同一个仓库代码（`main.py` 监听 `PORT`），重新发布覆盖同一链接，本地改动不会自动同步。

---

## 1. 30 秒跑起来

```bash
cd price-forecast-mvp
pip install -r requirements.txt        # 仅 pandas / numpy / fastapi / uvicorn / python-multipart

python scripts/gen_data.py 10 data/sample_history.csv   # ① 生成脱敏合成样例（10 天 × 96 点）
python scripts/run_cli.py --input data/sample_history.csv --confirm   # ② 命令行跑完整个闭环
python selftest/run_selftest.py                          # ③ 自测：8 用例 / 39 断言
python -m uvicorn src.app:app --host 127.0.0.1 --port 8031   # ④ 打开 http://127.0.0.1:8031 演示台
```

演示台首页有 6 个一键按钮（正常 / 缺气象 / 低置信度 / 政策未覆盖 / 缺价阻断 / 缺列致命）+ 上传自己的 CSV。

## 2. 目录结构

```
price-forecast-mvp/
├── data/sample_history.csv            合成样例（960 行，含 price/load/temp/wind/solar）
├── src/
│   ├── loader.py                     ① 载入 + 结构体检（必需列、96 点补齐、缺失率、气象可用性）
│   ├── forecast.py                   ② 基线预测 + 80% 置信区间 + 置信度评分（可解释扣分）
│   ├── rules.py                      ③ 规则校验 R1~R5 + 建议闸门（strong/degraded/weak/blocked）
│   ├── llm.py                        ④ LLM 解读（OpenAI 兼容 API / 离线模板兜底）+ 闸门护栏
│   ├── pipeline.py                   ⑤ 串联 + 落盘 result.json / forecast_96.csv + 追加 logs.jsonl
│   ├── render.py                     纯 SVG 曲线 + 页面（零前端依赖，断网可用）
│   └── app.py                        FastAPI 演示台（首页 / 详情 / 上传 / 确认 / 日志）
├── scripts/
│   ├── gen_data.py                   合成样例数据
│   └── run_cli.py                    命令行入口
├── selftest/
│   ├── cases.py                      6 类用例的数据构造（Web 按钮与自测共用，保证"演示=自测"）
│   └── run_selftest.py               自测执行器 → output/selftest_report.md / .json
├── output/
│   ├── logs.jsonl                    全量日志（每次 run 一行 + 每次人工动作一行）
│   ├── selftest_report.md/.json      自测报告
│   └── runs/<run_id>/                result.json + forecast_96.csv + log_entry.json
└── docs/dev-log.md                   AI 编程协作 + 调试过程留痕
```

## 3. 闭环五步与代码映射

| 步骤 | 做什么 | 代码 | 产物 |
|---|---|---|---|
| ① 输入 | 读 CSV，校验必需列/时间戳/96 点/缺失率/气象列 | `loader.py` | `input` 块（rows、sha256、missing_rate） |
| ② 预测 | 同点位指数加权均值（同星期几权重 ×1.6）+ 加权残差 σ → 80% 区间 | `forecast.py:predict_next_day` | `forecast.points` 96 点 + `forecast_96.csv` |
| ③ 规则校验 | 缺失 / 异常 / 置信度阈值 / 气象降级 / 政策覆盖 → 闸门定档 | `rules.py` | `alerts[]`、`suggestion_mode`、`human_takeover_required` |
| ④ LLM 解读 | 关键驱动因素 + 风险提示 + 申报建议草稿；被闸门拦截时强制改写 | `llm.py` | `llm{drivers,risks,draft,llm_mode,gated}` |
| ⑤ 输出/确认 | 页面：曲线 + 风险标签 + 草稿 + 「确认并采纳」/「转人工接管」 | `render.py`、`app.py` | `confirmation{status,by,ts,note}` |
| ⑥ 日志 | 每次运行/每次人工动作各一行 JSONL | `pipeline.py` | `output/logs.jsonl` |

**基线模型为什么这么选**：96 点日前场景下「相似日 + 同时段加权均值」是最稳的工业 baseline，零外部依赖、单次 0.3 秒出结果，现场不会因装包/网络翻车；`forecast.py` 输出 schema 固定，后续换成 LightGBM / Prophet / TimesFM 只改这一个函数，其余链路不动。

## 4. 规则清单与闸门

| 编号 | 规则 | 触发条件 | 处置 |
|---|---|---|---|
| R0 | 文件/结构致命 | 文件不存在、缺 `price_cny_mwh`/`load_mw`/`timestamp`、不足 96 行 | `status=fatal`，阻断，仍写日志 |
| R1 | 完整性 | 缺失率 >0 告警；>15% 升级 critical | critical 直接阻断 |
| R2 | 异常值 | 电价 ≤0 或 ≥1500，或相邻 15min 跳变 >400 元/MWh | 告警 + 置信度扣分 |
| R3 | 置信度 | `confidence < 0.75` | 只出弱建议（不给申报动作），**强制人工接管** |
| R4 | 气象可用性 | `temp_c/wind_ms/solar_wm2` 缺列或全空 | 降级为纯价格基线，置信度 −0.08，提示复核 |
| R5 | 政策覆盖 | 政策标签/说明未命中知识库（v0.1 共 5 类：分时电价、需求响应、代理购电、现货限价、偏差考核） | **只告警、不自动出建议**，强制人工接管 |

**置信度公式**（`forecast.score_confidence`，全部扣分项可解释）：

```
score = 0.95
      − min(0.20, (7 − 可用天数) × 0.03)      # 历史样本不足
      − min(0.25, missing_rate × 1.5)         # 缺失率
      − min(0.20, anomaly_rate × 0.8)         # 异常点占比
      − 0.08  (气象特征缺失时)
      − min(0.25, max(0, cv − 0.10) × 1.5)    # 区间半宽/均值，波动过大
      clamp 到 [0.05, 0.99]
```

**建议四档闸门**（`rules.evaluate`）：

| mode | 条件 | 草稿形态 | 需人工接管 |
|---|---|---|---|
| `strong` | 无告警且置信度达标 | 正常申报草稿 | 否（但仍需点确认） |
| `degraded` | 仅 R2/R4/R1 轻微告警 | 草稿前缀「【降级建议·须人工复核】」 | 否 |
| `weak` | 置信度 < 0.75 | 改写为「不建议自动申报」+ 参考区间 | **是** |
| `blocked` | 政策未覆盖 / 缺失超限 / 致命错误 | 改写为「已阻断·不生成申报建议」 | **是** |

## 5. 自测结果（真实执行）

`python selftest/run_selftest.py` → **8 用例 / 39 断言 全部通过**，报告见 `output/selftest_report.md`。

| 用例 | 场景 | 置信度 | 建议模式 | 关键断言 | 结果 |
|---|---|---|---|---|---|
| normal | 完整 10 天数据 | 0.910 | strong | 96 点、区间包住预测、草稿非空、无告警 | ✅ |
| missing_weather | 异常1：气象三列全空 | 0.830 | degraded | R4 告警、置信度低于正常 0.08、仍出 96 点 | ✅ |
| low_confidence | 异常2：仅 3 天 + 高波动 | 0.680 | weak | R3 告警、`draft` 含「不建议自动申报」、gated=True | ✅ |
| policy_uncovered | 异常3：政策标签含「容量电价」 | 0.910 | blocked | R5 告警、未生成「建议草稿：」正文、接管=是 | ✅ |
| missing_price | 附加：电价缺失 20% | 0.665 | blocked | R1 升级 critical、阻断 | ✅ |
| fatal_schema | 附加：删掉 price 列 | — | blocked | status=fatal、R0、仍落盘证据 | ✅ |
| human_confirm | 人工确认闭环 | — | confirm | 状态写回 result.json、日志 +1 条 human_action | ✅ |
| logging | 日志留痕 | — | — | 覆盖 6 次运行 + 1 次动作、字段齐备 | ✅ |

**证据链（可直接翻）**
- 输入指纹：每个 run 的 `result.json → input.sha256_16 / rows / date_range`
- 输出明细：`output/runs/<run_id>/forecast_96.csv`（slot, time, pred, lower, upper）
- 日志：`output/logs.jsonl`（每行含 ts / run_id / input / output.confidence / suggestion_mode / alert_codes / human_takeover_required / confirmation）
- 人工动作：日志中 `event=human_action` 的行即「是否人工接管」的最终凭证

## 6. 接入真实大模型（可选）

```bash
export LLM_API_KEY=sk-xxx                     # 也兼容 OPENAI_API_KEY
export LLM_BASE_URL=https://api.openai.com/v1 # 可指向任意 OpenAI 兼容网关
export LLM_MODEL=gpt-4o-mini
```
未配置时自动走本地规则模板（`llm_mode=template`），页面与日志都会标注；API 调用异常时回退并记录 `llm_mode=template_fallback` + `fallback_reason`。
无论哪种模式，`llm.interpret` 末尾的**闸门护栏**都会在 `weak/blocked` 时覆盖草稿，保证"模型想说强建议也说不了"。

## 7. 现场 5 分钟演示脚本

1. `python scripts/run_cli.py --input data/sample_history.csv --confirm` → 讲 96 点预测、±52 元区间、置信度 0.910、草稿、人工确认落日志（1 分钟）
2. 打开演示台，点「正常：完整 10 天数据」→ 看曲线/置信带/驱动/草稿/点确认（1.5 分钟）
3. 点「异常1：缺失气象数据」→ 置信度 0.910→0.830、degraded 徽标、R4 告警、草稿带降级前缀（1 分钟）
4. 点「异常2：置信度低于阈值」→ 0.680 < 0.75、weak、草稿被改写成"不建议自动申报"、gated=True、提示接管（1 分钟）
5. 点「异常3：规则库未覆盖政策」→ R5 告警、blocked、无申报建议正文、接管（0.5 分钟）
6. `python selftest/run_selftest.py` 现场重跑 → 8/8 通过；打开 `output/logs.jsonl` 展示证据（1 分钟）

## 8. 边界与下一步

- 数据为**合成脱敏样例**（无任何真实企业数据），schema 与真实日前数据对齐即可直接替换。
- 基线模型未使用负荷/气象作为特征（仅用价格历史），`load_mw`/气象列目前参与校验与警示，不参与回归 —— 下一步把负荷预测 + 气象残差作为回归项接进 `forecast.py`。
- 政策知识库是**手工字典**（5 类），生产中应换成向量检索 + 版本号，未命中即走 R5 阻断（当前已是这个行为）。
- 申报接口未对接（无真实交易系统权限），仅输出建议草稿 + 人工确认。

## 9. 考核点对照

| 考核点 | 对应物 |
|---|---|
| 现场限时能跑通 | 4 条命令、单次 run 0.3–0.6 秒、零外部依赖/断网可跑，演示台一键出结果 |
| 会用 AI 编程工具快速生成/调试 | `docs/dev-log.md`：模块拆解 → 生成 → 实测暴露 6 个缺陷 → 逐个修复的完整留痕 |
| 自测覆盖正常 + 异常 | 8 用例 / 39 断言，正常 1 + 异常 4 类必需 + 2 类附加，含 fatal 与人工动作闭环 |
| 留输入输出证据 | `output/logs.jsonl` + 每个 run 的 `result.json` / `forecast_96.csv` / `log_entry.json` + `selftest_report.md` |
