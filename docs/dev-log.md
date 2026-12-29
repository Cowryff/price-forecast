# 开发留痕：AI 编程协作 + 调试记录

> 目的：说明这套 demo 是「用 AI 编程工具快速生成 + 人工审查 + 真跑真修」出来的，而不是手搓。
> 记录包含：任务怎么拆、哪些交给工具生成、实测暴露了什么问题、怎么定位怎么修、哪些方案被否掉。

## 0. 起点与约束

| 约束 | 判断 | 决策 |
|---|---|---|
| 现场限时跑通，不能装包/连网翻车 | 环境只有 pandas/numpy/fastapi/uvicorn，无 prophet/lightgbm/ML key | 预测用纯 numpy 的可解释 baseline；LLM 用「API 可选 + 本地模板兜底」 |
| 要能演示"异常也要有反应" | 单靠真实数据碰不到低置信度场景 | 用例数据显式构造（`selftest/cases.py`） |
| 要给评审看证据 | 需要落盘产物 | 每个 run 一个目录 + 全局 `logs.jsonl` |

## 1. 拆解：先把闭环拆成 6 个可独立验证的单元

| # | 模块 | 职责 | 输入 → 输出 | 可独立验证的点 |
|---|---|---|---|---|
| 1 | `loader.py` | 结构体检 | CSV → LoadResult | 缺列/缺行/气象空 能否如实报缺失率 |
| 2 | `forecast.py` | 预测 + 区间 + 置信度 | df → 96 点 + score | 区间是否包住预测、扣分是否可解释 |
| 3 | `rules.py` | 规则校验 + 闸门 | 体检/异常/置信度 → mode | 四档 mode 是否互斥且可触发 |
| 4 | `llm.py` | 解读 + 护栏 | ctx → drivers/risks/draft | 无 key 能否跑、闸门能否拦住强建议 |
| 5 | `pipeline.py` | 串联 + 留痕 | 参数 → result + 日志 | 失败路径是否也写日志 |
| 6 | `render.py` / `app.py` | 展示 + 确认 | result → 页面 | 确认动作是否落日志 |

生成顺序按依赖走：1→2→3 并行生成（互不依赖），再 4→5，最后 6（依赖 result schema 定稿）。`loader/forecast/rules` 三个文件同一批发出，`render/app` 同一批发出。

## 2. 调试记录（全部为首次真跑后暴露）

| # | 现象 | 定位 | 修复 | 复测 |
|---|---|---|---|---|
| D1 | 首次自测：normal 置信度 0.812、missing_weather 0.732 —— 异常1 直接掉进「低置信度」规则，被标成 weak 并要求接管，和异常2 的验证目的撞在一起，演示时两种异常分不出来 | `score_confidence` 里波动扣分基线定在 cv=0.05、系数 1.8，而 10 天数据的 cv=0.126（区间半宽 ±52 / 均价 319），一步就扣掉 0.138 | cv 基线放宽到 0.10、系数降到 1.5（日前电价 ±13% 区间属正常水平，不该重罚） | normal 0.910 / missing_weather 0.830(degraded) / low_confidence 0.680(weak) 三档彻底分离 |
| D2 | `logging` 用例失败：断言日志 ≥ 8 条，实际 7 条 | 6 次 run + 1 次 confirm = 7，断言写错 | 断言改 7 并写清构成（6 次运行 + 1 次人工动作） | 通过 |
| D3 | `logging` 用例第二条失败：字段齐备检查 False | `pipeline.confirm` 写的 human_action 日志少了 `input` 字段（只有 run 日志才有） | confirm 日志补 `input.file` | 通过 |
| D4 | 详情页 X 轴标签糊成一片 | 96×3=288 个点按每 12 点打标签 = 24 个标签挤在 960px 里 | 步长改 24 点（6h），预测段标签补 `MM-DD` 前缀 | 截图复查，标签间隔正常 |
| D5 | 图表左上「元/MWh」和 y 轴顶刻度「800」重叠 | 单位标签画在 (12,12)，与 y 轴顶端标签同一水平带 | 单位移到右上角右对齐 | 截图复查，无重叠 |
| D6 | 首页列表「告警」列显示 `[]` | `str(out.get("alert_codes", ""))` 对空列表输出 `[]` | 改成 `", ".join(...) or "—"` | 首页显示 `—` |
| D7 | 只有内置按钮，没法传自己的 CSV | 首版为省事跳过了上传 | 确认 `python-multipart` 可用后补 `/api/upload-run`（File + Form + 303 跳转） | 表单可提交，产物落到 `data/uploads/` |
| D8 | 启动服务后第二次改代码不生效 | uvicorn 未开 `--reload`，进程还在 | 显式停掉旧进程重启（顺带踩了个坑：`pkill -f` 的模式匹配到了自己的 bash 命令行，把自己也 SIGTERM 了，改用任务句柄停进程） | 页面更新生效 |
| D9 | 页面中英文混杂：徽标 `strong/degraded`、告警 `R4-WEATHER-MISSING`、`gated=True`、`run_id` 列头（演示对象反馈"为什么用英文"） | 首版图省事，把枚举值直接渲染到界面上了 | 展示层全部中文化（`render.MODE_ZH / ALERT_ZH / LLM_ZH / CASE_ZH`，告警显示为「R4 气象缺失」），**枚举值与 JSON 字段名仍保留英文**（日志主键、API 契约、自测断言都依赖），并在页面加了一行字段对照说明 | 首页/详情/日志三页复查，无残留英文枚举；自测 39/39 不受影响 |

## 3. 关键设计决策与被否方案

- **否掉 Prophet / TimesFM**：现场装包 + 首次加载模型至少几十秒、还要吃网络和 token，且异常场景下不好解释「为什么置信度低」。改为自写 20 行的相似日加权均值 + 残差 σ，秒级、可解释、`forecast.py` 换实现不影响上下游。
- **置信度必须扣分可解释**：如果只给一个黑盒分数，评审问「为什么低」就答不上来。改成 `score starts 0.95` + 5 条扣分明细写进 `confidence.reasons`，页面上直接列出来。
- **闸门放在 LLM 之后**：先让模型/模板自由生成，再由 `llm.interpret` 末尾按 `suggestion_mode` 强制改写草稿。这样即使接了真实大模型、模型"很想给建议"，在 weak/blocked 下也出不来强建议 —— 护栏不依赖模型自觉。
- **LLM 模板兜底**：`llm_mode=template` 会在页面和日志上明示，不冒充大模型调用；配了 Key 就走真实 API，失败回退记 `template_fallback` + `fallback_reason`。
- **失败也要留痕**：`fatal_schema`（缺 price 列）照样产出 result.json + 日志条目 + R0 告警，证明"异常输入不会静默失败"。
- **演示=自测同一套数据**：`selftest/cases.py` 被 Web 按钮和自测脚本共用，避免"演示用的数据"和"自测跑的数据"两张皮。

## 4. 验证方式

- 自测：`python selftest/run_selftest.py` → 8 用例 / 39 断言，结果写 `output/selftest_report.md`（断言级明细）。
- 界面：用无头 Chromium 对首页、正常页、低置信度页截图逐张目检（发现了 D4/D5/D6）。
- 接口：curl 冒烟 `/`、`/api/demo-run`、`/run/{id}`、`/api/confirm`、`/logs`，均为 200。
- 命令行：`run_cli.py --confirm` 验证 人工动作 写入日志。
