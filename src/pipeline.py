"""主流程：载入 -> 预测 -> 校验 -> 解读 -> 留痕。所有路径都写日志（含失败/阻断场景）。"""
from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import forecast, llm, loader, rules

ROOT = Path(__file__).resolve().parent.parent


def _pick_out_root() -> Path:
    """优先写项目 output/；目录只读（云上只读镜像等）时自动回退到临时目录，保证应用不崩。"""
    env = os.environ.get("PF_OUT_ROOT")
    if env:
        p = Path(env)
        p.mkdir(parents=True, exist_ok=True)
        return p
    cand = ROOT / "output"
    try:
        cand.mkdir(parents=True, exist_ok=True)
        probe = cand / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return cand
    except OSError:
        fb = Path(tempfile.gettempdir()) / "price-forecast-mvp-output"
        fb.mkdir(parents=True, exist_ok=True)
        return fb


OUT_ROOT = _pick_out_root()
LOG_PATH = OUT_ROOT / "logs.jsonl"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def append_log(entry: dict) -> None:
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def run(input_csv: str, case: str = "adhoc", policy_tags: list[str] | None = None,
        policy_note: str = "", out_root: Path | None = None) -> dict:
    t0 = time.time()
    out_root = Path(out_root or OUT_ROOT)
    policy_tags = policy_tags or []
    run_id = f"{case}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    while (out_root / "runs" / run_id).exists():
        run_id += "x"
    run_dir = out_root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    load_res = loader.load_csv(input_csv)
    if not load_res.ok:
        result = {
            "run_id": run_id, "case": case, "created_at": _now(), "input_file": str(input_csv),
            "status": "fatal", "fatal": load_res.fatal, "alerts": [
                {"code": "R0-FATAL", "level": "critical", "msg": load_res.fatal}],
            "suggestion_mode": "blocked", "suggestion_label": "阻断：输入不可用",
            "human_takeover_required": True, "llm": None, "forecast": None,
            "confirmation": {"status": "pending", "by": None, "ts": None, "note": ""},
            "files": {}, "elapsed_ms": 0,
        }
        result["elapsed_ms"] = int((time.time() - t0) * 1000)
        _persist(result, run_dir, out_root)
        return result

    df = load_res.df
    anomaly = rules.detect_anomalies(df)
    pred = forecast.predict_next_day(df)
    confidence, conf_reasons = forecast.score_confidence(
        pred, load_res.missing_rate, anomaly["rate"], load_res.weather_available)
    policy = rules.check_policy(policy_tags, policy_note)
    ev = rules.evaluate(load_res, anomaly, confidence, policy)

    ci_halfwidth = float(((pred["upper"] - pred["lower"]) / 2).mean())
    forecast_summary = {
        "target_date": pred["target_date"], "days": load_res.n_days,
        "mean_price": pred["mean_price"], "peak_price": pred["peak_price"], "valley_price": pred["valley_price"],
        "ci_halfwidth": ci_halfwidth, "ci_low_mean": float(pred["lower"].mean()),
        "ci_high_mean": float(pred["upper"].mean()), "cv": pred["cv"],
        "weather_available": load_res.weather_available, "model": pred["model"],
    }
    ctx = {
        "case": case, "pred": pred, "forecast_summary": forecast_summary, "confidence": confidence,
        "confidence_reasons": conf_reasons, "alerts": ev["alerts"], "gates": {
            "missing_rate": load_res.missing_rate, "anomaly_count": anomaly["count"],
            "weather_missing": not load_res.weather_available,
            "policy_uncovered": policy["uncovered"]},
        "suggestion_mode": ev["suggestion_mode"],
        "policy": {k: policy[k] for k in ("covered", "uncovered", "kb_version")},
    }
    llm_out = llm.interpret(ctx)

    result = {
        "run_id": run_id, "case": case, "created_at": _now(), "status": "ok",
        "input_file": str(input_csv), "input": {
            "rows": load_res.n_rows, "expected_rows": load_res.expected_rows, "days": load_res.n_days,
            "date_range": load_res.date_range, "sha256_16": load_res.sha256,
            "missing_rows": load_res.missing_rows, "missing_rate": load_res.missing_rate,
            "weather_available": load_res.weather_available,
            "weather_cols_present": load_res.weather_cols_present, "notes": load_res.notes,
        },
        "anomaly": anomaly, "policy": policy,
        "confidence": {"score": confidence, "threshold": rules.CONF_THRESHOLD,
                       "reasons": conf_reasons, "passed": confidence >= rules.CONF_THRESHOLD},
        "alerts": ev["alerts"], "gates": ev["gates"],
        "suggestion_mode": ev["suggestion_mode"], "suggestion_label": ev["suggestion_label"],
        "human_takeover_required": ev["human_takeover_required"],
        "llm": llm_out,
        "forecast": {
            "model": pred["model"], "target_date": pred["target_date"],
            "target_weekday": pred["target_weekday"], "ci_level": pred["ci_level"],
            "n_days_used": pred["n_days_used"], "mean_slot_samples": pred["mean_slot_samples"],
            "peak_slot": pred["peak_slot"], "valley_slot": pred["valley_slot"],
            "summary": forecast_summary,
            "points": [
                {"slot": i, "time": pred["timestamps"][i].strftime("%H:%M"),
                 "pred": round(float(pred["pred"][i]), 2),
                 "lower": round(float(pred["lower"][i]), 2),
                 "upper": round(float(pred["upper"][i]), 2)}
                for i in range(96)
            ],
            "history_tail": [
                {"time": r["timestamp"].strftime("%m-%d %H:%M"), "price": round(float(r["price_cny_mwh"]), 2)}
                for _, r in df.dropna(subset=["price_cny_mwh"]).tail(96 * 2).iterrows()
            ],
        },
        "confirmation": {"status": "pending", "by": None, "ts": None, "note": ""},
        "files": {},
    }
    result["elapsed_ms"] = int((time.time() - t0) * 1000)
    _persist(result, run_dir, out_root)
    return result


def _persist(result: dict, run_dir: Path, out_root: Path) -> None:
    # 预测明细 CSV
    if result.get("forecast"):
        pd.DataFrame(result["forecast"]["points"]).to_csv(run_dir / "forecast_96.csv", index=False)
    (run_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["files"] = {
        "result_json": str(run_dir / "result.json"),
        "forecast_csv": str(run_dir / "forecast_96.csv") if result.get("forecast") else "",
        "log_entry": str(run_dir / "log_entry.json"),
    }
    (run_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    entry = {
        "ts": result["created_at"], "run_id": result["run_id"], "case": result["case"],
        "status": result["status"],
        "input": result.get("input", {"file": result.get("input_file")}),
        "output": {
            "forecast_points": 96 if result.get("forecast") else 0,
            "target_date": result["forecast"]["target_date"] if result.get("forecast") else None,
            "confidence": result["confidence"]["score"] if result.get("confidence") else None,
            "confidence_threshold": result["confidence"]["threshold"] if result.get("confidence") else None,
            "suggestion_mode": result["suggestion_mode"],
            "alert_codes": [a["code"] for a in result["alerts"]],
            "llm_mode": result["llm"]["llm_mode"] if result.get("llm") else None,
            "llm_gated": result["llm"]["gated"] if result.get("llm") else None,
        },
        "human_takeover_required": result["human_takeover_required"],
        "confirmation": result["confirmation"],
        "elapsed_ms": result["elapsed_ms"],
        "files": result["files"],
    }
    append_log(entry)
    # 同时存一份到 run 目录，方便单 run 追溯
    (run_dir / "log_entry.json").write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")


def confirm(run_id: str, action: str, by: str = "operator", note: str = "") -> dict:
    """人工确认 / 接管：写回 result.json 并追加一条日志。"""
    run_dir = OUT_ROOT / "runs" / run_id
    rp = run_dir / "result.json"
    if not rp.exists():
        raise FileNotFoundError(run_id)
    result = json.loads(rp.read_text(encoding="utf-8"))
    if action not in ("confirm", "takeover"):
        raise ValueError("action must be confirm|takeover")
    result["confirmation"] = {"status": "confirmed" if action == "confirm" else "taken_over",
                               "by": by, "ts": _now(), "note": note}
    rp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    append_log({
        "ts": _now(), "run_id": run_id, "case": result["case"], "event": "human_action",
        "action": action, "by": by, "note": note,
        "input": {"file": result.get("input_file")},
        "status": result["status"], "human_takeover_required": result["human_takeover_required"],
        "output": {"suggestion_mode": result["suggestion_mode"],
                   "confidence": result["confidence"]["score"] if result.get("confidence") else None},
        "confirmation": result["confirmation"],
    })
    return result
