"""自测自检：正常 1 条 + 异常 5 条（4 类必需 + 2 类附加），全部真实走 pipeline，产出证据文件。

用法: python selftest/run_selftest.py
产物: output/selftest_report.md, output/selftest_report.json
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "selftest"))

from cases import CASES, build_cases  # noqa: E402
from src import pipeline  # noqa: E402


def check(res: dict, cond: bool, name: str, detail: str, bag: list):
    bag.append({"check": name, "pass": bool(cond), "detail": detail})


def main() -> int:
    paths = build_cases()
    log_before = sum(1 for _ in open(pipeline.LOG_PATH, encoding="utf-8")) if pipeline.LOG_PATH.exists() else 0
    report = {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "cases": []}
    all_pass = True
    normal_conf = None

    # ---------------- 正常用例 ----------------
    r = pipeline.run(str(paths["normal"]), case="selftest_normal")
    c = r["confidence"]["score"]
    normal_conf = c
    bag = []
    check(r, r["status"] == "ok", "status=ok", r["status"], bag)
    check(r, c >= 0.75, "置信度 >= 阈值 0.75", f"conf={c}", bag)
    check(r, r["suggestion_mode"] == "strong", "建议模式 strong", r["suggestion_mode"], bag)
    check(r, len(r["alerts"]) == 0, "无告警", str([a["code"] for a in r["alerts"]]), bag)
    check(r, len(r["forecast"]["points"]) == 96, "输出 96 点", str(len(r["forecast"]["points"])), bag)
    ok_ci = all(p["lower"] <= p["pred"] <= p["upper"] for p in r["forecast"]["points"])
    check(r, ok_ci, "区间包含预测值", str(ok_ci), bag)
    draft = r["llm"]["draft"]
    check(r, ("建议草稿" in draft) and ("不建议自动申报" not in draft), "生成申报建议草稿", draft[:60], bag)
    check(r, r["human_takeover_required"] is False, "不强制人工接管", str(r["human_takeover_required"]), bag)
    report["cases"].append({"case": "normal", "title": CASES["normal"]["title"], "run_id": r["run_id"],
                            "confidence": c, "mode": r["suggestion_mode"], "checks": bag,
                            "pass": all(x["pass"] for x in bag), "files": r["files"]})

    # ---------------- 异常1：缺失气象 ----------------
    r = pipeline.run(str(paths["missing_weather"]), case="selftest_missing_weather")
    c = r["confidence"]["score"]
    bag = []
    check(r, r["status"] == "ok", "status=ok（降级但可跑）", r["status"], bag)
    check(r, r["input"]["weather_available"] is False, "识别气象缺失", str(r["input"]["weather_cols_present"]), bag)
    check(r, any(a["code"] == "R4-WEATHER-MISSING" for a in r["alerts"]), "告警 R4-WEATHER-MISSING",
          str([a["code"] for a in r["alerts"]]), bag)
    check(r, c < normal_conf, "置信度下降", f"{c} < {normal_conf}", bag)
    check(r, r["suggestion_mode"] in ("degraded", "weak"), "降级建议/弱建议（非 strong）", r["suggestion_mode"], bag)
    check(r, len(r["forecast"]["points"]) == 96, "仍输出 96 点", str(len(r["forecast"]["points"])), bag)
    report["cases"].append({"case": "missing_weather", "title": CASES["missing_weather"]["title"], "run_id": r["run_id"],
                            "confidence": c, "mode": r["suggestion_mode"], "checks": bag,
                            "pass": all(x["pass"] for x in bag), "files": r["files"]})

    # ---------------- 异常2：置信度低于阈值 ----------------
    r = pipeline.run(str(paths["low_confidence"]), case="selftest_low_confidence")
    c = r["confidence"]["score"]
    bag = []
    check(r, r["status"] == "ok", "status=ok", r["status"], bag)
    check(r, c < 0.75, "置信度 < 阈值 0.75", f"conf={c}", bag)
    check(r, r["suggestion_mode"] == "weak", "建议模式 weak", r["suggestion_mode"], bag)
    check(r, r["human_takeover_required"] is True, "要求人工接管", str(r["human_takeover_required"]), bag)
    check(r, any(a["code"] == "R3-LOW-CONF" for a in r["alerts"]), "告警 R3-LOW-CONF",
          str([a["code"] for a in r["alerts"]]), bag)
    check(r, "不建议自动申报" in r["llm"]["draft"], "草稿不含强建议", r["llm"]["draft"][:70], bag)
    check(r, r["llm"]["gated"] is True, "LLM 输出被闸门拦截", str(r["llm"]["gated"]), bag)
    report["cases"].append({"case": "low_confidence", "title": CASES["low_confidence"]["title"], "run_id": r["run_id"],
                            "confidence": c, "mode": r["suggestion_mode"], "checks": bag,
                            "pass": all(x["pass"] for x in bag), "files": r["files"]})

    # ---------------- 异常3：政策未覆盖 ----------------
    meta = CASES["policy_uncovered"]
    r = pipeline.run(str(paths["policy_uncovered"]), case="selftest_policy_uncovered",
                     policy_tags=meta["policy_tags"], policy_note=meta["policy_note"])
    c = r["confidence"]["score"]
    bag = []
    check(r, r["status"] == "ok", "status=ok", r["status"], bag)
    check(r, r["policy"]["uncovered"] == ["容量电价"], "识别未覆盖政策", str(r["policy"]), bag)
    check(r, any(a["code"] == "R5-POLICY-UNCOVERED" for a in r["alerts"]), "告警 R5-POLICY-UNCOVERED",
          str([a["code"] for a in r["alerts"]]), bag)
    check(r, r["suggestion_mode"] == "blocked", "建议模式 blocked", r["suggestion_mode"], bag)
    check(r, r["human_takeover_required"] is True, "要求人工接管", str(r["human_takeover_required"]), bag)
    check(r, ("答案" not in r["llm"]["draft"]) and ("已阻断" in r["llm"]["draft"]) and ("建议草稿：" not in r["llm"]["draft"]),
          "不生成强建议（仅告警文案）", r["llm"]["draft"][:70], bag)
    report["cases"].append({"case": "policy_uncovered", "title": meta["title"], "run_id": r["run_id"],
                            "confidence": c, "mode": r["suggestion_mode"], "checks": bag,
                            "pass": all(x["pass"] for x in bag), "files": r["files"]})

    # ---------------- 附加：电价缺失 20% -> 阻断 ----------------
    r = pipeline.run(str(paths["missing_price"]), case="selftest_missing_price")
    c = r["confidence"]["score"]
    bag = []
    check(r, r["input"]["missing_rate"] >= 0.15, "缺失率 >= 15%", str(r["input"]["missing_rate"]), bag)
    check(r, any(a["code"] == "R1-MISSING" and a["level"] == "critical" for a in r["alerts"]), "R1 升级为 critical",
          str([(a["code"], a["level"]) for a in r["alerts"]]), bag)
    check(r, r["suggestion_mode"] == "blocked", "建议模式 blocked", r["suggestion_mode"], bag)
    report["cases"].append({"case": "missing_price", "title": CASES["missing_price"]["title"], "run_id": r["run_id"],
                            "confidence": c, "mode": r["suggestion_mode"], "checks": bag,
                            "pass": all(x["pass"] for x in bag), "files": r["files"]})

    # ---------------- 附加：schema 错误 -> 致命但留痕 ----------------
    r = pipeline.run(str(paths["fatal_schema"]), case="selftest_fatal_schema")
    bag = []
    check(r, r["status"] == "fatal", "status=fatal", r["status"], bag)
    check(r, any(a["code"] == "R0-FATAL" for a in r["alerts"]), "告警 R0-FATAL", str([a["code"] for a in r["alerts"]]), bag)
    check(r, r["suggestion_mode"] == "blocked", "建议模式 blocked", r["suggestion_mode"], bag)
    check(r, Path(r["files"]["result_json"]).exists(), "失败也落盘证据", r["files"]["result_json"], bag)
    report["cases"].append({"case": "fatal_schema", "title": CASES["fatal_schema"]["title"], "run_id": r["run_id"],
                            "confidence": None, "mode": r["suggestion_mode"], "checks": bag,
                            "pass": all(x["pass"] for x in bag), "files": r["files"]})

    # ---------------- 人工确认闭环 ----------------
    norm_run = report["cases"][0]["run_id"]
    before = sum(1 for _ in open(pipeline.LOG_PATH, encoding="utf-8"))
    r2 = pipeline.confirm(norm_run, "confirm", by="selftest", note="自测：人工确认采纳")
    after = sum(1 for _ in open(pipeline.LOG_PATH, encoding="utf-8"))
    bag = []
    check(r2, r2["confirmation"]["status"] == "confirmed", "确认状态写回 result.json", str(r2["confirmation"]), bag)
    check(r2, after == before + 1, "日志追加一条 human_action", f"{before} -> {after}", bag)
    last = json.loads(open(pipeline.LOG_PATH, encoding="utf-8").read().strip().splitlines()[-1])
    check(last, last.get("event") == "human_action" and last.get("run_id") == norm_run, "日志内容正确",
          json.dumps(last, ensure_ascii=False)[:120], bag)
    report["cases"].append({"case": "human_confirm", "title": "人工确认闭环", "run_id": norm_run,
                            "confidence": None, "mode": "confirm", "checks": bag,
                            "pass": all(x["pass"] for x in bag), "files": r2["files"]})

    # ---------------- 全局：日志完整性 ----------------
    lines = open(pipeline.LOG_PATH, encoding="utf-8").read().strip().splitlines()
    bag = []
    check({}, len(lines) >= log_before + 7, "日志条数覆盖全部运行（6 次运行 + 1 次人工动作）", f"{log_before} -> {len(lines)}", bag)
    keys_ok = all(all(k in json.loads(ln) for k in ("ts", "run_id", "input", "output", "human_takeover_required")) for ln in lines[-8:])
    check({}, keys_ok, "日志字段齐备(input/output/置信度/接管标记)", str(keys_ok), bag)
    report["cases"].append({"case": "logging", "title": "日志留痕", "run_id": "-", "confidence": None,
                            "mode": "-", "checks": bag, "pass": all(x["pass"] for x in bag), "files": {}})

    report["summary"] = {
        "total_cases": len(report["cases"]),
        "passed_cases": sum(1 for x in report["cases"] if x["pass"]),
        "total_checks": sum(len(x["checks"]) for x in report["cases"]),
        "passed_checks": sum(1 for x in report["cases"] for y in x["checks"] if y["pass"]),
    }
    all_pass = report["summary"]["passed_cases"] == report["summary"]["total_cases"]
    report["summary"]["result"] = "ALL PASS" if all_pass else "HAS FAILURE"

    (pipeline.OUT_ROOT / "selftest_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (pipeline.OUT_ROOT / "selftest_report.md").write_text(render_md(report), encoding="utf-8")

    # 控制台摘要
    for c_ in report["cases"]:
        mark = "PASS" if c_["pass"] else "FAIL"
        print(f"[{mark}] {c_['case']:<20} conf={c_['confidence']} mode={c_['mode']}")
        for ch in c_["checks"]:
            if not ch["pass"]:
                print(f"       ✗ {ch['check']} -> {ch['detail']}")
    print(f"\n{report['summary']['passed_checks']}/{report['summary']['total_checks']} checks, "
          f"{report['summary']['passed_cases']}/{report['summary']['total_cases']} cases -> {report['summary']['result']}")
    return 0 if all_pass else 1


def render_md(report: dict) -> str:
    s = report["summary"]
    out = [f"# 自测报告\n", f"- 执行时间：{report['ts']}", f"- 结论：**{s['result']}**（用例 {s['passed_cases']}/{s['total_cases']}，断言 {s['passed_checks']}/{s['total_checks']}）\n"]
    out.append("| 用例 | 场景 | run_id | 置信度 | 建议模式 | 断言 | 结果 |")
    out.append("|---|---|---|---|---|---|---|")
    for c in report["cases"]:
        ok = sum(1 for x in c["checks"] if x["pass"])
        out.append(f"| {c['case']} | {c['title']} | {c['run_id']} | {c['confidence'] if c['confidence'] is not None else '—'} "
                   f"| {c['mode']} | {ok}/{len(c['checks'])} | {'✅ PASS' if c['pass'] else '❌ FAIL'} |")
    out.append("\n## 断言明细\n")
    for c in report["cases"]:
        out.append(f"### {c['case']}（{c['title']}）")
        for ch in c["checks"]:
            out.append(f"- {'✅' if ch['pass'] else '❌'} **{ch['check']}** — `{ch['detail']}`")
        if c.get("files", {}).get("result_json"):
            out.append(f"- 证据：`{c['files']['result_json']}`")
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    sys.exit(main())
