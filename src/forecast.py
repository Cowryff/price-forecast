"""第 2 层：可解释基线预测（同点位加权均值）+ 残差置信区间 + 置信度评分。

选型理由：96 点日前场景下"相似日 + 同时段加权均值"是工业界最常用的可解释 baseline，
零外部依赖、秒级出结果，适合现场演示；以后可替换为 LightGBM / Prophet / TimesFM，接口不变。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

Z80 = 1.2816  # 80% 双侧置信区间
MIN_SIGMA_RATIO = 0.04  # 防止区间过窄的保守下限


def predict_next_day(df: pd.DataFrame, z: float = Z80) -> dict:
    daily = df.pivot_table(index="date", columns="slot", values="price_cny_mwh", aggfunc="mean")
    daily = daily.reindex(columns=range(96))
    last_date = df["date"].max()
    target_date = last_date + pd.Timedelta(days=1)
    target_wd = target_date.weekday()

    dates = list(daily.index)
    weights, sigmas = [], []
    for d in dates:
        days_ago = (last_date - d).days
        w = float(np.exp(-0.15 * days_ago))
        if d.weekday() == target_wd:
            w *= 1.6  # 同星期几更可信
        weights.append(w)
    weights = np.array(weights)

    # 全局日内波动（样本不足时的兜底 sigma）
    slot_std = daily.std(axis=0, skipna=True)
    pooled_sigma = float(np.nanmedian(slot_std.values)) if np.isfinite(slot_std).any() else 20.0

    pred, sigma, n_used = np.zeros(96), np.zeros(96), np.zeros(96)
    for s in range(96):
        v = daily[s].values.astype(float)
        ok = ~np.isnan(v)
        n_used[s] = ok.sum()
        if ok.sum() == 0:
            pred[s] = float(np.nanmean(daily.values))
            sigma[s] = pooled_sigma * 1.5
            continue
        w = weights[ok]
        w = w / w.sum()
        pred[s] = float(np.sum(v[ok] * w))
        if ok.sum() >= 3:
            mu = np.sum(v[ok] * w)
            var = np.sum(w * (v[ok] - mu) ** 2)
            sigma[s] = float(np.sqrt(var * ok.sum() / max(ok.sum() - 1, 1)))
        else:
            sigma[s] = pooled_sigma
    # 平滑 sigma，避免单点抖动
    sigma = pd.Series(sigma).rolling(5, center=True, min_periods=1).mean().values
    sigma = np.maximum(sigma, np.abs(pred) * MIN_SIGMA_RATIO)

    mean_pred = float(np.mean(pred))
    cv = float(np.mean(sigma) / max(abs(mean_pred), 1.0))
    return {
        "target_date": target_date.strftime("%Y-%m-%d"),
        "target_weekday": target_wd,
        "timestamps": [target_date + pd.Timedelta(minutes=15 * s) for s in range(96)],
        "pred": pred,
        "lower": pred - z * sigma,
        "upper": pred + z * sigma,
        "sigma": sigma,
        "cv": cv,
        "n_days_used": len(dates),
        "min_slot_samples": int(n_used.min()),
        "mean_slot_samples": float(n_used.mean()),
        "peak_slot": int(np.argmax(pred)),
        "valley_slot": int(np.argmin(pred)),
        "peak_price": float(np.max(pred)),
        "valley_price": float(np.min(pred)),
        "mean_price": mean_pred,
        "ci_level": 0.8,
        "model": "seasonal_weighted_mean_v1",
    }


def score_confidence(pred: dict, missing_rate: float, anomaly_rate: float,
                     weather_available: bool) -> tuple[float, list[str]]:
    """置信度 0~1，扣分项全部显式可解释（便于演示"为什么低了"）。"""
    score = 0.95
    reasons = []

    n = pred["mean_slot_samples"]
    if n < 7:
        pen = min(0.20, (7 - n) * 0.030)
        score -= pen
        reasons.append(f"历史天数不足（可用样本 {n:.1f}/7 天） -{pen:.3f}")
    if missing_rate > 0:
        pen = min(0.25, missing_rate * 1.5)
        score -= pen
        reasons.append(f"数据缺失率 {missing_rate:.1%} -{pen:.3f}")
    if anomaly_rate > 0:
        pen = min(0.20, anomaly_rate * 0.8)
        score -= pen
        reasons.append(f"异常点占比 {anomaly_rate:.1%} -{pen:.3f}")
    if not weather_available:
        pen = 0.08
        score -= pen
        reasons.append(f"气象特征缺失，降级为纯价格基线 -{pen:.3f}")
    if pred["cv"] > 0.10:
        pen = min(0.25, (pred["cv"] - 0.10) * 1.5)
        score -= pen
        reasons.append(f"预测波动偏大（区间半宽/均值={pred['cv']:.3f}） -{pen:.3f}")
    score = float(np.clip(score, 0.05, 0.99))
    return round(score, 3), reasons
