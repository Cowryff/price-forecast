# 自测报告

- 执行时间：2026-12-29 16:45:17
- 结论：**ALL PASS**（用例 8/8，断言 39/39）

| 用例 | 场景 | run_id | 置信度 | 建议模式 | 断言 | 结果 |
|---|---|---|---|---|---|---|
| normal | 正常：完整 10 天数据 | selftest_normal-20261229-164517 | 0.91 | strong | 8/8 | ✅ PASS |
| missing_weather | 异常1：缺失气象数据 | selftest_missing_weather-20261229-164517 | 0.83 | degraded | 6/6 | ✅ PASS |
| low_confidence | 异常2：置信度低于阈值 | selftest_low_confidence-20261229-164518 | 0.68 | weak | 7/7 | ✅ PASS |
| policy_uncovered | 异常3：规则库未覆盖政策 | selftest_policy_uncovered-20261229-164518 | 0.91 | blocked | 6/6 | ✅ PASS |
| missing_price | 附加：电价缺失 20%（阻断） | selftest_missing_price-20261229-164518 | 0.665 | blocked | 3/3 | ✅ PASS |
| fatal_schema | 附加：缺少 price 列（致命） | selftest_fatal_schema-20261229-164518 | — | blocked | 4/4 | ✅ PASS |
| human_confirm | 人工确认闭环 | selftest_normal-20261229-164517 | — | confirm | 3/3 | ✅ PASS |
| logging | 日志留痕 | - | — | - | 2/2 | ✅ PASS |

## 断言明细

### normal（正常：完整 10 天数据）
- ✅ **status=ok** — `ok`
- ✅ **置信度 >= 阈值 0.75** — `conf=0.91`
- ✅ **建议模式 strong** — `strong`
- ✅ **无告警** — `[]`
- ✅ **输出 96 点** — `96`
- ✅ **区间包含预测值** — `True`
- ✅ **生成申报建议草稿** — `建议草稿：目标日（2025-06-12）峰段（20:00 前后）按不高于 481 元/MWh 申报，谷段（03:00 前`
- ✅ **不强制人工接管** — `False`
- 证据：`/workspace/price-forecast-mvp/output/runs/selftest_normal-20261229-164517/result.json`

### missing_weather（异常1：缺失气象数据）
- ✅ **status=ok（降级但可跑）** — `ok`
- ✅ **识别气象缺失** — `[]`
- ✅ **告警 R4-WEATHER-MISSING** — `['R4-WEATHER-MISSING']`
- ✅ **置信度下降** — `0.83 < 0.91`
- ✅ **降级建议/弱建议（非 strong）** — `degraded`
- ✅ **仍输出 96 点** — `96`
- 证据：`/workspace/price-forecast-mvp/output/runs/selftest_missing_weather-20261229-164517/result.json`

### low_confidence（异常2：置信度低于阈值）
- ✅ **status=ok** — `ok`
- ✅ **置信度 < 阈值 0.75** — `conf=0.68`
- ✅ **建议模式 weak** — `weak`
- ✅ **要求人工接管** — `True`
- ✅ **告警 R3-LOW-CONF** — `['R3-LOW-CONF']`
- ✅ **草稿不含强建议** — `【弱建议·不建议自动申报】置信度 0.680 低于阈值 0.75，仅可参考区间：均价 336 元/MWh，区间 250~423 元/MWh。`
- ✅ **LLM 输出被闸门拦截** — `True`
- 证据：`/workspace/price-forecast-mvp/output/runs/selftest_low_confidence-20261229-164518/result.json`

### policy_uncovered（异常3：规则库未覆盖政策）
- ✅ **status=ok** — `ok`
- ✅ **识别未覆盖政策** — `{'covered': ['分时电价'], 'uncovered': ['容量电价'], 'kb_version': 'v0.1', 'kb_size': 5}`
- ✅ **告警 R5-POLICY-UNCOVERED** — `['R5-POLICY-UNCOVERED']`
- ✅ **建议模式 blocked** — `blocked`
- ✅ **要求人工接管** — `True`
- ✅ **不生成强建议（仅告警文案）** — `【已阻断·不生成申报建议】规则库未覆盖政策: ['容量电价']；不自动生成申报建议，需人工确认。请人工确认政策口径后再申报。`
- 证据：`/workspace/price-forecast-mvp/output/runs/selftest_policy_uncovered-20261229-164518/result.json`

### missing_price（附加：电价缺失 20%（阻断））
- ✅ **缺失率 >= 15%** — `0.2094`
- ✅ **R1 升级为 critical** — `[('R1-MISSING', 'critical'), ('R3-LOW-CONF', 'critical')]`
- ✅ **建议模式 blocked** — `blocked`
- 证据：`/workspace/price-forecast-mvp/output/runs/selftest_missing_price-20261229-164518/result.json`

### fatal_schema（附加：缺少 price 列（致命））
- ✅ **status=fatal** — `fatal`
- ✅ **告警 R0-FATAL** — `['R0-FATAL']`
- ✅ **建议模式 blocked** — `blocked`
- ✅ **失败也落盘证据** — `/workspace/price-forecast-mvp/output/runs/selftest_fatal_schema-20261229-164518/result.json`
- 证据：`/workspace/price-forecast-mvp/output/runs/selftest_fatal_schema-20261229-164518/result.json`

### human_confirm（人工确认闭环）
- ✅ **确认状态写回 result.json** — `{'status': 'confirmed', 'by': 'selftest', 'ts': '2026-12-29 16:45:18', 'note': '自测：人工确认采纳'}`
- ✅ **日志追加一条 human_action** — `51 -> 52`
- ✅ **日志内容正确** — `{"ts": "2026-12-29 16:45:18", "run_id": "selftest_normal-20261229-164517", "case": "selftest_normal", "event": "human_ac`
- 证据：`/workspace/price-forecast-mvp/output/runs/selftest_normal-20261229-164517/result.json`

### logging（日志留痕）
- ✅ **日志条数覆盖全部运行（6 次运行 + 1 次人工动作）** — `45 -> 52`
- ✅ **日志字段齐备(input/output/置信度/接管标记)** — `True`
