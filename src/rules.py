"""第 3 层：规则校验 + 申报闸门（gate）。

规则清单（全部可在页面/日志上追溯）：
  R1 完整性：缺失率 > 0 告警；> 15% 阻断
  R2 异常值：电价 <= 0 或 >= 1500，或相邻 15min 跳变 > 400 元/MWh 判异常
  R3 置信度：< 0.75 不得生成强建议，转人工接管
  R4 气象：气象特征缺失 -> 降级预测 + 置信度下降 + 提示人工复核
  R5 政策覆盖：输入的政策标签/说明不在规则库覆盖范围 -> 只告警、不自动出建议
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CONF_THRESHOLD = 0.75
MISSING_BLOCK_RATE = 0.15
PRICE_FLOOR, PRICE_CEIL = 0.0, 1500.0
MAX_JUMP = 400.0

# 规则库当前已覆盖的政策主题（模拟"政策知识库"版本 v0.1）
POLICY_KB = {
    "分时电价": "峰谷时段与浮动比例按当地分时电价目录执行",
    "需求响应": "需求响应邀约期间按邀约补贴标准结算，不改变日前申报曲线",
    "代理购电": "代理购电用户按当月代理购电价格申报",
    "现货限价": "申报价格不得超过市场申报上限/下限",
    "偏差考核": "实际用电与申报偏差超 ±5% 触发偏差考核",
}


def detect_anomalies(df: pd.DataFrame) -> dict:
    price = df["price_cny_mwh"]
    hard = (price <= PRICE_FLOOR) | (price >= PRICE_CEIL)
    jump = price.diff().abs() > MAX_JUMP
    mask = (hard.fillna(False) | jump.fillna(False)).to_numpy()
    idx = np.where(mask)[0]
    points = []
    for i in idx[:20]:
        row = df.iloc[i]
        points.append(
            {
                "timestamp": row["timestamp"].strftime("%Y-%m-%d %H:%M"),
                "price": None if pd.isna(row["price_cny_mwh"]) else float(row["price_cny_mwh"]),
                "reason": "越界" if hard.iloc[i] else f"相邻点跳变>{int(MAX_JUMP)}元/MWh",
            }
        )
    n = len(df)
    return {
        "count": int(mask.sum()),
        "rate": round(float(mask.sum() / max(n, 1)), 4),
        "points": points,
    }


def check_policy(policy_tags: list[str], policy_note: str) -> dict:
    covered, uncovered = [], []
    for t in [x.strip() for x in policy_tags if x and x.strip()]:
        (covered if t in POLICY_KB else uncovered).append(t)
    note = (policy_note or "").strip()
    if note:
        hit = [k for k in POLICY_KB if k in note]
        if hit:
            covered.extend([h for h in hit if h not in covered])
        elif not any(k in note for k in POLICY_KB):
            uncovered.append(f"说明文本未命中知识库: {note[:30]}")
    return {"covered": covered, "uncovered": uncovered, "kb_version": "v0.1", "kb_size": len(POLICY_KB)}


def evaluate(load_res, anomaly: dict, confidence: float, policy: dict) -> dict:
    alerts = []

    if load_res.missing_rows > 0:
        lvl = "critical" if load_res.missing_rate > MISSING_BLOCK_RATE else "warn"
        alerts.append({"code": "R1-MISSING", "level": lvl,
                       "msg": f"数据缺失 {load_res.missing_rows} 点（{load_res.missing_rate:.1%}）"})
    if anomaly["count"] > 0:
        alerts.append({"code": "R2-ANOMALY", "level": "warn",
                       "msg": f"检出 {anomaly['count']} 个异常价格点（{anomaly['rate']:.1%}）"})
    if not load_res.weather_available:
        alerts.append({"code": "R4-WEATHER-MISSING", "level": "warn",
                       "msg": "气象特征缺失，已降级为纯价格基线预测，置信度下调"})
    if confidence < CONF_THRESHOLD:
        alerts.append({"code": "R3-LOW-CONF", "level": "critical",
                       "msg": f"置信度 {confidence:.3f} < 阈值 {CONF_THRESHOLD}，不生成强建议，转人工接管"})
    if policy["uncovered"]:
        alerts.append({"code": "R5-POLICY-UNCOVERED", "level": "critical",
                       "msg": f"规则库未覆盖政策: {policy['uncovered']}；不自动生成申报建议，需人工确认"})

    # ---- 决策闸门 ----
    fatal_block = load_res.missing_rate > MISSING_BLOCK_RATE
    if policy["uncovered"]:
        mode, label = "blocked", "阻断：政策未覆盖，仅告警"
    elif fatal_block:
        mode, label = "blocked", "阻断：数据缺失超限"
    elif confidence < CONF_THRESHOLD:
        mode, label = "weak", "弱建议：置信度不足，仅供观察"
    elif (not load_res.weather_available) or anomaly["count"] > 0 or load_res.missing_rows > 0:
        mode, label = "degraded", "降级建议：可出草稿但须人工复核"
    else:
        mode, label = "strong", "强建议：可出申报草稿，须人工确认"

    human_takeover = mode in ("blocked", "weak")
    return {
        "alerts": alerts,
        "suggestion_mode": mode,
        "suggestion_label": label,
        "human_takeover_required": human_takeover,
        "gates": {
            "R3_confidence_threshold": CONF_THRESHOLD,
            "R1_missing_block_rate": MISSING_BLOCK_RATE,
            "R5_kb_coverage": "covered" if not policy["uncovered"] else "uncovered",
        },
    }
