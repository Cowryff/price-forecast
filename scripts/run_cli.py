"""命令行入口：一条命令跑完整闭环并打印结果（现场演示/无浏览器时使用）。

用法:
  python scripts/run_cli.py --input data/sample_history.csv
  python scripts/run_cli.py --input x.csv --policy-tags "分时电价,容量电价" --policy-note "..."
  python scripts/run_cli.py --input x.csv --confirm            # 跑完后模拟人工确认
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import pipeline  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--case", default="cli")
    ap.add_argument("--policy-tags", default="")
    ap.add_argument("--policy-note", default="")
    ap.add_argument("--confirm", action="store_true", help="跑完后自动记录一次人工确认（演示留痕）")
    ap.add_argument("--json", action="store_true", help="打印完整 JSON")
    a = ap.parse_args()

    tags = [t.strip() for t in a.policy_tags.replace("，", ",").split(",") if t.strip()]
    res = pipeline.run(a.input, case=a.case, policy_tags=tags, policy_note=a.policy_note)

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"\n=== run {res['run_id']} ===  status={res['status']}")
        if res["status"] != "ok":
            print("FATAL:", res.get("fatal"))
            sys.exit(0)
        inp, conf, fc = res["input"], res["confidence"], res["forecast"]
        print(f"输入: {inp['rows']} 行 / {inp['days']} 天 / 缺失率 {inp['missing_rate']:.1%} / 气象可用={inp['weather_available']}")
        print(f"预测: 目标日 {fc['target_date']} 均价 {fc['summary']['mean_price']:.1f} 峰 {fc['summary']['peak_price']:.1f} 谷 {fc['summary']['valley_price']:.1f}"
              f" 区间半宽 ±{fc['summary']['ci_halfwidth']:.1f}")
        print(f"置信度: {conf['score']:.3f}（阈值 {conf['threshold']}） passed={conf['passed']}")
        for r in conf["reasons"]:
            print("   -", r)
        print("告警:", [f"{x['code']}({x['level']})" for x in res["alerts"]] or "无")
        print("建议模式:", res["suggestion_mode"], "| 需人工接管:", res["human_takeover_required"])
        print("LLM 解读:", res["llm"]["llm_mode"], "/", res["llm"]["model"], "| gated:", res["llm"]["gated"])
        for d in res["llm"]["drivers"]:
            print("  驱动:", d)
        for r in res["llm"]["risks"]:
            print("  风险:", r)
        print("草稿:", res["llm"]["draft"])
        print("产物:", res["files"])

    if a.confirm and res["status"] == "ok":
        action = "takeover" if res["human_takeover_required"] else "confirm"
        r2 = pipeline.confirm(res["run_id"], action, by="cli-demo", note="demo confirm")
        print(f"[人工动作] {action} -> {r2['confirmation']['status']} @ {r2['confirmation']['ts']}")


if __name__ == "__main__":
    main()
