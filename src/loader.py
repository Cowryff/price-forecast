"""数据载入 + 结构体检（第 1 层：规则校验里的完整性校验）。"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

REQUIRED = ["timestamp", "price_cny_mwh", "load_mw"]
WEATHER = ["temp_c", "wind_ms", "solar_wm2"]
SLOTS_PER_DAY = 96


@dataclass
class LoadResult:
    ok: bool
    df: pd.DataFrame | None = None
    n_rows: int = 0
    n_days: int = 0
    missing_rows: int = 0
    expected_rows: int = 0
    missing_rate: float = 0.0
    weather_available: bool = True
    weather_cols_present: list = field(default_factory=list)
    date_range: str = ""
    sha256: str = ""
    notes: list = field(default_factory=list)
    fatal: str = ""


def load_csv(path: str | Path) -> LoadResult:
    p = Path(path)
    if not p.exists():
        return LoadResult(ok=False, fatal=f"输入文件不存在: {p}")
    raw = p.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()[:16]
    try:
        df = pd.read_csv(p)
    except Exception as e:  # noqa: BLE001
        return LoadResult(ok=False, fatal=f"CSV 解析失败: {e}")

    missing_cols = [c for c in REQUIRED if c not in df.columns]
    if missing_cols:
        return LoadResult(ok=False, fatal=f"缺少必需列: {missing_cols}（无法预测）")
    if len(df) < SLOTS_PER_DAY:
        return LoadResult(ok=False, fatal=f"数据不足一天（{len(df)} 行 < 96），无法预测")

    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    bad_ts = int(df["timestamp"].isna().sum())
    df = df.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates("timestamp")
    if bad_ts:
        # 时间戳坏行直接丢弃，并按缺失计入
        pass
    for c in REQUIRED[1:] + WEATHER:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        else:
            df[c] = np.nan

    df["date"] = df["timestamp"].dt.normalize()
    df["slot"] = df["timestamp"].dt.hour * 4 + df["timestamp"].dt.minute // 15
    days = sorted(df["date"].unique())
    expected = len(days) * SLOTS_PER_DAY

    # 缺失 = 应有行里缺的整行 + price 为空的行
    n_price_na = int(df["price_cny_mwh"].isna().sum())
    missing_rows = max(0, expected - len(df)) + n_price_na + bad_ts
    missing_rate = min(1.0, missing_rows / max(expected, 1))

    wcols = [c for c in WEATHER if df[c].notna().any()]
    weather_available = len(wcols) == len(WEATHER)
    notes = []
    if not weather_available:
        lack = [c for c in WEATHER if c not in wcols]
        notes.append(f"气象字段缺失/全空: {lack}")
    if n_price_na:
        notes.append(f"price 空值 {n_price_na} 个")
    if len(df) < expected:
        notes.append(f"应收 {expected} 点，实收 {len(df)} 点")

    return LoadResult(
        ok=True,
        df=df,
        n_rows=len(df),
        n_days=len(days),
        missing_rows=missing_rows,
        expected_rows=expected,
        missing_rate=round(missing_rate, 4),
        weather_available=weather_available,
        weather_cols_present=wcols,
        date_range=f"{days[0]:%Y-%m-%d} ~ {days[-1]:%Y-%m-%d}",
        sha256=sha,
        notes=notes,
    )
