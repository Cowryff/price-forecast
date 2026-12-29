"""
生成脱敏的合成样例数据：连续 N 天、每天 96 点（15 分钟粒度）的电价 / 负荷 / 气象。
合成逻辑尽量接近真实日前市场：早晚双峰、午间光伏压价、周末负荷偏低。
用法: python scripts/gen_data.py [days] [out_path]
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def gen(days: int = 10, seed: int = 42, noise_scale: float = 1.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    start = pd.Timestamp("2025-06-02")  # 周一
    for d in range(days):
        day = start + pd.Timedelta(days=d)
        weekday = day.weekday()
        is_weekend = weekday >= 5
        for s in range(96):
            hour = s / 4.0
            # 负荷双峰：早 8-11，晚 18-21
            morning = np.exp(-((hour - 9.5) ** 2) / 5.0)
            evening = np.exp(-((hour - 20.0) ** 2) / 4.0)
            valley = np.exp(-((hour - 3.5) ** 2) / 8.0)
            load = 600 + 210 * morning + 250 * evening - 90 * valley
            load *= 0.86 if is_weekend else 1.0
            load += rng.normal(0, 12)
            # 气象
            solar = max(0.0, 760 * np.sin(np.pi * (hour - 6) / 12)) if 6 <= hour <= 18 else 0.0
            solar *= 0.85 if is_weekend else 0.95
            temp = 22 + 4.5 * np.sin(np.pi * (hour - 8) / 12) + rng.normal(0, 0.6) + 0.3 * d
            wind = max(0.5, 5.5 + 1.8 * np.sin(2 * np.pi * (hour + 3 * d) / 24) + rng.normal(0, 0.8))
            # 电价：负荷驱动 - 光伏压价 + 噪声
            price = 305 + 0.95 * (load - 600) - 0.085 * solar + rng.normal(0, 16 * noise_scale)
            price = max(-80.0, price)
            rows.append(
                {
                    "timestamp": (day + pd.Timedelta(minutes=15 * s)).strftime("%Y-%m-%d %H:%M:%S"),
                    "price_cny_mwh": round(float(price), 2),
                    "load_mw": round(float(load), 1),
                    "temp_c": round(float(temp), 1),
                    "wind_ms": round(float(wind), 1),
                    "solar_wm2": round(float(solar), 1),
                }
            )
    return pd.DataFrame(rows)


if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/sample_history.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    df = gen(days)
    df.to_csv(out, index=False)
    print(f"saved {len(df)} rows ({days} days x 96) -> {out}")
    print(df.head(4).to_string(index=False))
