"""第 4 层：LLM 解读（关键驱动因素 / 风险提示 / 申报建议草稿）。

- 支持任意 OpenAI 兼容接口：设置环境变量 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL 即走真实大模型；
- 未配置 Key 时自动走本地模板引擎（offline 兜底），保证现场断网也能跑通，日志里标注 llm_mode；
- 无论哪种模式，最终草稿都要过"闸门护栏"：blocked/weak 时强制替换为不生成强建议的文案。
"""
from __future__ import annotations

import json
import os
import urllib.request

from .rules import CONF_THRESHOLD

SYSTEM_PROMPT = """你是电力交易申报辅助助手。根据给定的次日 96 点电价预测摘要、置信度与规则校验结果，
输出 JSON：{"drivers":["关键驱动因素"],"risks":["风险提示"],"draft":"申报建议草稿"}。
要求：只引用输入里出现的数字；不得编造政策；若输入 suggestion_mode 不是 strong，草稿必须写明"不建议自动申报"。"""


def _local_template(ctx: dict) -> dict:
    p, f = ctx["pred"], ctx["forecast_summary"]
    peak_h = p["peak_slot"] // 4
    valley_h = p["valley_slot"] // 4
    spread = p["peak_price"] - p["valley_price"]
    drivers = [
        f"历史 {f['days']} 天同点位加权均值给出目标日（{f['target_date']}，周{'一二三四五六日'[p['target_weekday']]}）"
        f"均价 {p['mean_price']:.0f} 元/MWh，峰谷价差 {spread:.0f} 元/MWh",
        f"预测最高点出现在 {peak_h:02d}:{(p['peak_slot'] % 4) * 15:02d}（{p['peak_price']:.0f} 元/MWh），"
        f"最低点在 {valley_h:02d}:{(p['valley_slot'] % 4) * 15:02d}（{p['valley_price']:.0f} 元/MWh），呈典型双峰形态",
        "午间光伏出力压价、晚间负荷抬升是价差的主要来源"
        + ("；本次气象特征缺失，未纳入气温/风速/辐照修正" if not f["weather_available"] else "；气象特征已纳入基线评估"),
        f"80% 置信区间半宽约 ±{f['ci_halfwidth']:.0f} 元/MWh（平均），历史波动系数 CV={p['cv']:.3f}",
    ]
    risks = []
    if ctx["gates"]["weather_missing"]:
        risks.append("气象数据缺失：高温/大风导致的负荷与价格偏移无法刻画，区间可能被低估")
    if ctx["gates"]["anomaly_count"] > 0:
        risks.append(f"历史存在 {ctx['gates']['anomaly_count']} 个异常价格点，基线均值已被轻微污染")
    if ctx["gates"]["missing_rate"] > 0:
        risks.append(f"历史数据缺失率 {ctx['gates']['missing_rate']:.1%}，同日样本不均")
    if ctx["confidence"] < CONF_THRESHOLD:
        risks.append(f"置信度 {ctx['confidence']:.3f} 低于阈值 {CONF_THRESHOLD}，预测不确定性高")
    for a in ctx["alerts"]:
        if a["code"] == "R5-POLICY-UNCOVERED":
            risks.append(a["msg"])
    if not risks:
        risks.append("现货价格受机组检修、外送通道与突发天气影响，实际值可能偏离区间")
    risks.append(f"置信区间覆盖率按历史残差估计（80%），仍有约 20% 概率落在区间外")

    q_bid = p["peak_price"] * 0.92
    draft = (
        f"建议草稿：目标日（{f['target_date']}）峰段（{peak_h:02d}:00 前后）按不高于 {q_bid:.0f} 元/MWh 申报，"
        f"谷段（{valley_h:02d}:00 前后）按不低于 {p['valley_price'] * 1.03:.0f} 元/MWh 申报；"
        f"整体申报曲线参考 96 点预测中位区间，留出 ±{f['ci_halfwidth'] * 0.6:.0f} 元/MWh 安全边际。"
    )
    return {"drivers": drivers, "risks": risks, "draft": draft, "llm_mode": "template", "model": "local-rules-v1"}


def _call_openai(ctx: dict) -> dict:
    key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(ctx, ensure_ascii=False, default=str)},
            ],
        }
    ).encode()
    req = urllib.request.Request(
        f"{base}/chat/completions", data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read())
    out = json.loads(data["choices"][0]["message"]["content"])
    return {
        "drivers": list(out.get("drivers", []))[:6],
        "risks": list(out.get("risks", []))[:6],
        "draft": str(out.get("draft", "")),
        "llm_mode": "api",
        "model": model,
    }


def interpret(ctx: dict) -> dict:
    mode = os.environ.get("LLM_MODE", "auto")  # auto | template
    has_key = bool(os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"))
    if mode != "template" and has_key:
        try:
            res = _call_openai(ctx)
        except Exception as e:  # noqa: BLE001
            res = _local_template(ctx)
            res["llm_mode"] = "template_fallback"
            res["fallback_reason"] = f"{type(e).__name__}: {e}"
    else:
        res = _local_template(ctx)

    # ---- 闸门护栏：强建议必须在允许的 mode 下才保留 ----
    sm = ctx["suggestion_mode"]
    if sm == "blocked":
        res["draft"] = ("【已阻断·不生成申报建议】" + (ctx["alerts"][-1]["msg"] if ctx["alerts"] else "")
                        + "。请人工确认政策口径后再申报。")
    elif sm == "weak":
        res["draft"] = (f"【弱建议·不建议自动申报】置信度 {ctx['confidence']:.3f} 低于阈值 {CONF_THRESHOLD}，"
                        f"仅可参考区间：均价 {ctx['pred']['mean_price']:.0f} 元/MWh，"
                        f"区间 {ctx['forecast_summary']['ci_low_mean']:.0f}~{ctx['forecast_summary']['ci_high_mean']:.0f} 元/MWh。"
                        "已转人工接管，请人工判断后再申报。")
    elif sm == "degraded":
        res["draft"] = "【降级建议·须人工复核】" + res["draft"]
    res["gated"] = sm != "strong"
    return res
