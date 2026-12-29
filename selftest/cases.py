"""自助演示用例的数据构造（Web 按钮与自测脚本共用同一套用例，保证"演示=自测"）。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from gen_data import gen  # noqa: E402

CASES_DIR = ROOT / "selftest" / "cases"

CASES = {
    "normal": {"title": "正常：完整 10 天数据", "policy_tags": [], "policy_note": ""},
    "missing_weather": {"title": "异常1：缺失气象数据", "policy_tags": [], "policy_note": ""},
    "low_confidence": {"title": "异常2：置信度低于阈值", "policy_tags": [], "policy_note": ""},
    "policy_uncovered": {"title": "异常3：规则库未覆盖政策", "policy_tags": ["分时电价", "容量电价"], "policy_note": ""},
    "missing_price": {"title": "附加：电价缺失 20%（阻断）", "policy_tags": [], "policy_note": ""},
    "fatal_schema": {"title": "附加：缺少 price 列（致命）", "policy_tags": [], "policy_note": ""},
}


def build_cases(cases_dir: Path | None = None) -> dict:
    cand = Path(cases_dir or CASES_DIR)
    try:
        cand.mkdir(parents=True, exist_ok=True)
        probe = cand / ".wtest"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        d = cand
    except OSError:  # 只读环境（云上镜像）回退到临时目录
        import tempfile
        d = Path(tempfile.gettempdir()) / "price-forecast-mvp-cases"
        d.mkdir(parents=True, exist_ok=True)
    out = {}

    df = gen(10, seed=42)
    df.to_csv(d / "normal.csv", index=False)
    out["normal"] = d / "normal.csv"

    # 异常1：气象三列全空
    df2 = df.copy()
    for c in ("temp_c", "wind_ms", "solar_wm2"):
        df2[c] = np.nan
    df2.to_csv(d / "missing_weather.csv", index=False)
    out["missing_weather"] = d / "missing_weather.csv"

    # 异常2：仅 3 天 + 每天价格带随机日偏移（噪声大、样本少）
    df3 = gen(3, seed=7, noise_scale=1.0)
    rng = np.random.default_rng(7)
    for day, idx in df3.groupby(df3["timestamp"].str[:10]).groups.items():
        df3.loc[idx, "price_cny_mwh"] = (df3.loc[idx, "price_cny_mwh"] * rng.uniform(0.75, 1.35)
                                         + rng.normal(0, 40)).round(2)
    df3.to_csv(d / "low_confidence.csv", index=False)
    out["low_confidence"] = d / "low_confidence.csv"

    # 异常3：政策标签未覆盖（用正常数据）
    df.to_csv(d / "policy_uncovered.csv", index=False)
    out["policy_uncovered"] = d / "policy_uncovered.csv"

    # 附加：随机挖掉 20% 电价值（保留行，制造缺失）
    df5 = df.copy()
    rng5 = np.random.default_rng(11)
    mask = rng5.random(len(df5)) < 0.20
    df5.loc[mask, "price_cny_mwh"] = np.nan
    df5.to_csv(d / "missing_price.csv", index=False)
    out["missing_price"] = d / "missing_price.csv"

    # 附加：schema 错误（删掉 price 列）
    df6 = df.drop(columns=["price_cny_mwh"])
    df6.to_csv(d / "fatal_schema.csv", index=False)
    out["fatal_schema"] = d / "fatal_schema.csv"
    return out


if __name__ == "__main__":
    paths = build_cases()
    for k, v in paths.items():
        print(k, v, v.stat().st_size, "bytes")
