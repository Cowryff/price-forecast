"""页面渲染：96 点预测曲线（含置信带）+ 风险标签 + 建议草稿 + 人工确认。零前端依赖。"""
from __future__ import annotations

from html import escape as esc

LEVEL_COLOR = {"critical": "#c0392b", "warn": "#d68910", "info": "#2c7fb8"}
MODE_COLOR = {"strong": "#1e8449", "degraded": "#b9770e", "weak": "#c0392b", "blocked": "#7d3c98"}

# 界面层一律中文；枚举值（strong/degraded/weak/blocked 等）只保留在日志与接口里，作为机器可读的主键
MODE_ZH = {"strong": "强建议", "degraded": "降级建议", "weak": "弱建议·待接管", "blocked": "阻断·待接管"}
ALERT_ZH = {
    "R0-FATAL": "输入不可用", "R1-MISSING": "数据缺失", "R2-ANOMALY": "异常价格",
    "R3-LOW-CONF": "置信度不足", "R4-WEATHER-MISSING": "气象缺失", "R5-POLICY-UNCOVERED": "政策未覆盖",
}
LLM_ZH = {"api": "大模型接口", "template": "本地规则模板", "template_fallback": "接口失败·已回退模板"}
CASE_ZH = {
    "normal": "正常：完整 10 天数据", "missing_weather": "异常1：缺失气象数据",
    "low_confidence": "异常2：置信度低于阈值", "policy_uncovered": "异常3：规则库未覆盖政策",
    "missing_price": "附加：电价缺失 20%（阻断）", "fatal_schema": "附加：缺少电价列（致命）",
    "upload": "上传的 CSV", "adhoc": "临时运行", "cli": "命令行运行", "demo_cli": "命令行演示",
}


def mode_label(m: str) -> str:
    return MODE_ZH.get(m, m)


def alert_label(code: str) -> str:
    """R4-WEATHER-MISSING -> R4 气象缺失（规则编号保留，便于对照日志与文档）"""
    return f"{code.split('-')[0]} {ALERT_ZH[code]}" if code in ALERT_ZH else code


def case_label(case: str) -> str:
    key = case.replace("selftest_", "")
    if key in CASE_ZH:
        return ("自测 · " + CASE_ZH[key]) if case != key else CASE_ZH[key]
    return case


def _nice_range(vmin: float, vmax: float):
    span = max(vmax - vmin, 1.0)
    step = 10 ** (len(str(int(span))) - 1)
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= 6:
            step *= m
            break
    lo = step * int(vmin // step)
    hi = step * (int(vmax // step) + 1)
    return lo, hi, step


def svg_chart(result: dict) -> str:
    fc = result["forecast"]
    pts = fc["points"]
    hist = fc["history_tail"]
    n_h, n_f = len(hist), len(pts)
    total = n_h + n_f
    W, H, padL, padR, padT, padB = 1040, 330, 58, 16, 16, 30
    pw, ph = W - padL - padR, H - padT - padB

    vals = [h["price"] for h in hist] + [p["lower"] for p in pts] + [p["upper"] for p in pts] + [p["pred"] for p in pts]
    lo, hi, step = _nice_range(min(vals), max(vals))

    def X(i):
        return padL + pw * i / max(total - 1, 1)

    def Y(v):
        return padT + ph * (1 - (v - lo) / (hi - lo))

    s = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="96点预测曲线" '
         f'style="font-family:system-ui,-apple-system,Segoe UI,sans-serif">']
    s.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>')
    # 网格 + y 轴
    v = lo
    while v <= hi + 1e-6:
        y = Y(v)
        s.append(f'<line x1="{padL}" y1="{y:.1f}" x2="{W - padR}" y2="{y:.1f}" stroke="#eceff3" stroke-width="1"/>')
        s.append(f'<text x="{padL - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="#6b7280">{v:.0f}</text>')
        v += step
    s.append(f'<text x="{W - padR}" y="12" text-anchor="end" font-size="11" fill="#6b7280">元/MWh</text>')
    # 历史-预测分界
    xd = X(n_h - 1) + (X(n_h) - X(n_h - 1)) / 2
    s.append(f'<line x1="{xd:.1f}" y1="{padT}" x2="{xd:.1f}" y2="{H - padB}" stroke="#9aa5b1" '
             f'stroke-dasharray="4 4" stroke-width="1"/>')
    s.append(f'<text x="{xd - 6:.1f}" y="{padT + 12}" text-anchor="end" font-size="11" fill="#6b7280">历史（近2天）</text>')
    s.append(f'<text x="{xd + 6:.1f}" y="{padT + 12}" font-size="11" fill="#6b7280">次日预测（{fc["target_date"]}，80% 置信带）</text>')
    # 置信带
    up = " ".join(f"{X(n_h + i):.1f},{Y(p['upper']):.1f}" for i, p in enumerate(pts))
    dn = " ".join(f"{X(n_h + i):.1f},{Y(p['lower']):.1f}" for i, p in reversed(list(enumerate(pts))))
    s.append(f'<polygon points="{up} {dn}" fill="#e67e22" fill-opacity="0.16"/>')
    # 曲线
    hist_line = " ".join(f"{X(i):.1f},{Y(h['price']):.1f}" for i, h in enumerate(hist))
    s.append(f'<polyline points="{hist_line}" fill="none" stroke="#5d6d7e" stroke-width="1.6"/>')
    pred_line = " ".join(f"{X(n_h + i):.1f},{Y(p['pred']):.1f}" for i, p in enumerate(pts))
    s.append(f'<polyline points="{pred_line}" fill="none" stroke="#e67e22" stroke-width="2.2"/>')
    # x 轴刻度（每 24 点 = 6h）
    md = fc["target_date"][5:]
    for i in range(0, total, 24):
        label = hist[i]["time"] if i < n_h else f"{md} {pts[i - n_h]['time']}"
        s.append(f'<text x="{X(i):.1f}" y="{H - 10}" text-anchor="middle" font-size="10" fill="#6b7280">{label}</text>')
    s.append("</svg>")
    return "".join(s)


CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f4f6f9;color:#1f2933;font-family:system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;font-size:14px;line-height:1.55}
a{color:#1a5fb4;text-decoration:none}
.wrap{max-width:1120px;margin:0 auto;padding:18px 20px 60px}
.top{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px}
h1{font-size:20px;margin:0}
h2{font-size:15px;margin:0 0 8px}
.sub{color:#6b7280;font-size:12px}
.card{background:#fff;border:1px solid #e3e8ef;border-radius:10px;padding:14px 16px;margin-bottom:14px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:14px}
.kpi{background:#fff;border:1px solid #e3e8ef;border-radius:10px;padding:12px 14px}
.kpi .k{font-size:12px;color:#6b7280}
.kpi .v{font-size:22px;font-weight:650;margin-top:2px}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;color:#fff}
.alert{display:flex;gap:8px;align-items:flex-start;padding:7px 10px;border-radius:8px;margin-bottom:6px;font-size:13px;background:#fbfbfc;border-left:3px solid #cbd5e1}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
ul{margin:6px 0 0 18px;padding:0}
li{margin-bottom:4px}
.draft{background:#fff8ec;border:1px dashed #e0a458;border-radius:8px;padding:10px 12px;font-size:13.5px}
.draft.blocked{background:#f6eefc;border-color:#a569bd}
.draft.weak{background:#fdeeee;border-color:#e6a0a0}
.btn{display:inline-block;border:0;border-radius:8px;padding:9px 14px;font-size:13.5px;font-weight:600;cursor:pointer}
.btn.ok{background:#1e8449;color:#fff}
.btn.warn{background:#fff;color:#a04000;border:1px solid #e0a458}
.btn.run{background:#1a5fb4;color:#fff;margin:0 8px 8px 0}
.btn:disabled{opacity:.45;cursor:not-allowed}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #eef1f5;vertical-align:top}
th{color:#6b7280;font-weight:600;font-size:12px}
code{background:#f1f3f6;padding:1px 5px;border-radius:4px;font-size:12px}
pre{background:#0f172a;color:#d6e2f0;padding:12px;border-radius:8px;overflow:auto;font-size:11.5px;max-height:320px}
.muted{color:#6b7280}
.pill{display:inline-block;background:#eef2f7;border-radius:999px;padding:1px 8px;font-size:11.5px;color:#475467;margin-right:6px;white-space:nowrap}
.step{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:4px}
.step span{background:#eef4fb;color:#1a5fb4;border-radius:6px;padding:3px 9px;font-size:12px}
"""


def _badge(text: str, color: str) -> str:
    return f'<span class="badge" style="background:{color}">{esc(text)}</span>'


def render_home(runs: list[dict], cases: dict) -> str:
    rows = []
    for r in runs:
        out = r.get("output", {})
        mode = out.get("suggestion_mode") or "blocked"
        conf = out.get("confidence")
        codes = "，".join(alert_label(c) for c in (out.get("alert_codes") or [])) or "—"
        rows.append(
            "<tr>"
            f'<td><a href="/run/{esc(r["run_id"])}">{esc(r["run_id"])}</a></td>'
            f'<td>{esc(case_label(str(r.get("case", ""))))}</td>'
            f'<td>{_badge(mode_label(mode), MODE_COLOR.get(mode, "#666"))}</td>'
            f'<td>{"" if conf is None else f"{conf:.3f}"}</td>'
            f'<td>{esc(codes)}</td>'
            f'<td>{esc(str(r.get("ts", "")))}</td>'
            "</tr>"
        )
    table = "".join(rows) or '<tr><td colspan="6" class="muted">暂无运行记录</td></tr>'
    buttons = "".join(
        f'<button class="btn run" onclick="runCase(\'{k}\')">{esc(v["title"])}</button>' for k, v in cases.items()
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>电价申报辅助 · MVP 演示台</title><style>{CSS}</style></head><body><div class="wrap">
<div class="top"><div><h1>日前电价预测与申报辅助 · 最小闭环 Demo</h1>
<div class="sub">输入 CSV → 基线预测+区间 → 规则校验 → LLM 解读 → 人工确认 → 全程留痕</div></div></div>
<div class="card">
<h2>① 选择输入（内置自测用例，一键跑闭环）</h2>
<div>{buttons}</div>
<div style="margin-top:10px;padding-top:10px;border-top:1px dashed #e3e8ef">
<form action="/api/upload-run" method="post" enctype="multipart/form-data" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
  <input type="file" name="file" accept=".csv" required style="font-size:12.5px">
  <input name="policy_tags" placeholder="政策标签，逗号分隔，如: 分时电价,容量电价" style="flex:1;min-width:220px;padding:6px 9px;border:1px solid #cbd5e1;border-radius:8px">
  <button class="btn run" type="submit">上传 CSV 并运行</button>
</form>
</div>
<div class="sub" style="margin-top:8px">命令行等价写法：<code>python scripts/run_cli.py --input your.csv --policy-tags "分时电价"</code></div>
</div>
<div class="card">
<h2>② 历史运行与证据</h2>
<table><thead><tr><th>运行编号</th><th>用例</th><th>建议模式</th><th>置信度</th><th>告警</th><th>时间</th></tr></thead>
<tbody>{table}</tbody></table>
</div>
</div>
<script>
async function runCase(name){{
  const r = await fetch('/api/demo-run?case='+encodeURIComponent(name), {{method:'POST'}});
  const j = await r.json();
  if(j.run_id) window.location.href = '/run/' + j.run_id; else alert(j.detail || '运行失败');
}}
</script></body></html>"""


def render_run(result: dict) -> str:
    mode = result["suggestion_mode"]
    color = MODE_COLOR.get(mode, "#666")
    conf = result.get("confidence")
    inp = result.get("input", {})
    fc = result.get("forecast") or {}
    summ = (fc or {}).get("summary", {})
    llm_out = result.get("llm") or {}

    kpis = [
        ("置信度 / 阈值", f'{conf["score"]:.3f} <span class="sub">/ {conf["threshold"]}</span>' if conf else "—"),
        ("建议模式", f'<span class="badge" style="background:{color}">{esc(mode_label(mode))}</span>'),
        ("缺失率", f'{inp.get("missing_rate", 0):.1%}<span class="sub"> / {inp.get("missing_rows", 0)} 点</span>' if inp else "—"),
        ("异常点 / 预警", f'{len(result.get("anomaly", {}).get("points", []))} <span class="sub">/ {len(result.get("alerts", []))} 条</span>'),
    ]
    kpi_html = "".join(f'<div class="kpi"><div class="k">{k}</div><div class="v">{v}</div></div>' for k, v in kpis)

    alerts_html = "".join(
        f'<div class="alert" style="border-left-color:{LEVEL_COLOR.get(a["level"], "#999")}">'
        f'<span class="pill">{esc(alert_label(a["code"]))}</span><span>{esc(a["msg"])}</span></div>'
        for a in result["alerts"]
    ) or '<div class="sub">无告警</div>'

    reasons = ""
    if conf:
        reasons = "".join(f"<li>{esc(r)}</li>" for r in conf["reasons"]) or "<li>无扣分项（满分基线 0.95）</li>"

    drivers = "".join(f"<li>{esc(d)}</li>" for d in llm_out.get("drivers", []))
    risks = "".join(f"<li>{esc(r)}</li>" for r in llm_out.get("risks", []))
    draft_cls = "draft" + (" blocked" if mode == "blocked" else " weak" if mode == "weak" else "")
    draft_text = esc(llm_out.get("draft", "（无）"))

    # 政策
    pol = result.get("policy", {})
    pol_txt = ""
    if pol:
        pol_txt = (f'<span class="pill">已覆盖: {esc("、".join(pol.get("covered", [])) or "无")}</span>'
                   f'<span class="pill">未覆盖: {esc("、".join(pol.get("uncovered", [])) or "无")}</span>'
                   f'<span class="pill">知识库 {esc(pol.get("kb_version", ""))}（{pol.get("kb_size", 0)} 类）</span>')

    conf_state = result.get("confirmation", {})
    disabled = "disabled" if conf_state.get("status", "pending") != "pending" else ""
    state_map = {"pending": "待人工确认", "confirmed": "已人工确认采纳", "taken_over": "已转人工接管"}
    conf_html = f"""
<div class="card">
<h2>⑤ 人工确认（必须由人拍板）</h2>
<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
  <span id="conf-state" class="badge" style="background:{'#1e8449' if conf_state.get('status')=='confirmed' else '#7d3c98' if conf_state.get('status')=='taken_over' else '#475467'}">{state_map.get(conf_state.get('status','pending'))}</span>
  <input id="conf-note" placeholder="确认意见（可选）" style="flex:1;min-width:200px;padding:8px 10px;border:1px solid #cbd5e1;border-radius:8px" {disabled}>
  <button class="btn ok" id="btn-ok" onclick="act('confirm')" {disabled}>确认并采纳草稿</button>
  <button class="btn warn" id="btn-tk" onclick="act('takeover')" {disabled}>转人工接管</button>
</div>
<div class="sub" style="margin-top:8px">确认动作会写入 <code>output/logs.jsonl</code>（event=human_action），作为人工接管/确认的证据。</div>
</div>
<script>
async function act(kind){{
  const note = document.getElementById('conf-note').value || '';
  const r = await fetch('/api/confirm', {{method:'POST',headers:{{'Content-Type':'application/json'}},
     body: JSON.stringify({{run_id:'{result["run_id"]}', action:kind, note:note}})}});
  const j = await r.json();
  if(j.ok) location.reload(); else alert(j.detail || '操作失败');
}}
</script>"""

    log_json = esc(open(_log_path(result)).read()) if _log_path(result) and _log_path(result).exists() else "（日志文件缺失）"

    chart = svg_chart(result) if fc else '<div class="sub">无预测结果</div>'
    fc_meta = (f'模型 <code>{esc(fc.get("model", ""))}</code> · 目标日 <b>{esc(fc.get("target_date", ""))}</b> · '
               f'历史 {fc.get("n_days_used", "")} 天 · 80% 区间半宽 ±{summ.get("ci_halfwidth", 0):.0f} 元/MWh · '
               f'均价 {summ.get("mean_price", 0):.0f} · 峰值 {summ.get("peak_price", 0):.0f} · 谷值 {summ.get("valley_price", 0):.0f}') if fc else ""

    anchors = '<div class="step"><span>① 载入 {rows} 行</span><span>② 基线预测 96 点</span><span>③ 规则校验：命中 {n} 条告警</span><span>④ LLM 解读（{lm}）</span><span>⑤ 人工确认</span></div>'.format(
        rows=inp.get("rows", 0), n=len(result["alerts"]),
        lm=LLM_ZH.get(llm_out.get("llm_mode"), "未执行"))
    gated_txt = "—" if llm_out.get("gated") is None else ("是" if llm_out.get("gated") else "否")

    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{esc(result["case"])} · {esc(result["run_id"])}</title><style>{CSS}</style></head><body><div class="wrap">
<div class="top">
  <div><h1>{esc(case_label(result["case"]))} <span class="sub">· {esc(result["run_id"])}</span></h1>
  <div class="sub">{esc(result.get("input_file", ""))} · sha256:{esc(inp.get("sha256_16", "—"))} · {esc(inp.get("date_range", ""))}</div></div>
  <div><a href="/">← 返回演示台</a> &nbsp; <a href="/logs">日志</a></div>
</div>
{anchors}
<div class="kpis">{kpi_html}</div>
<div class="card"><h2>预测曲线（历史 2 天 + 次日 96 点 + 80% 置信带）</h2>{chart}<div class="sub" style="margin-top:6px">{fc_meta}</div></div>
<div class="grid2">
  <div class="card"><h2>③ 风险标签 / 规则校验</h2>{alerts_html}</div>
  <div class="card"><h2>③ 置信度扣分明细</h2><ul>{reasons}</ul>
    <div class="sub" style="margin-top:8px">政策规则库：{pol_txt}</div>
    <div class="sub" style="margin-top:6px">建议模式：{esc(result.get("suggestion_label", ""))}；需人工接管：<b>{'是' if result.get("human_takeover_required") else '否'}</b></div>
  </div>
</div>
<div class="card"><h2>④ LLM 解读
  <span class="pill">解读方式：{esc(LLM_ZH.get(llm_out.get("llm_mode"), "未执行"))}</span>
  <span class="pill">模型：{esc(llm_out.get("model", "—"))}</span>
  <span class="pill">闸门改写草稿：{gated_txt}</span></h2>
  {('<div class="sub" style="margin-bottom:8px">API 调用失败已回退模板：' + esc(str(llm_out.get("fallback_reason", ""))) + '</div>') if llm_out.get("fallback_reason") else ""}
  <div class="grid2">
    <div><b>关键驱动因素</b><ul>{drivers}</ul></div>
    <div><b>风险提示</b><ul>{risks}</ul></div>
  </div>
  <div style="margin-top:10px"><b>申报建议草稿</b>
    <div class="{draft_cls}" style="margin-top:6px">{draft_text}</div>
  </div>
</div>
{conf_html}
<div class="card"><h2>⑥ 留痕证据</h2>
<div class="sub" style="margin-bottom:6px">下面日志为机器可读原文，字段名固定英文（ts / run_id / input / output / confidence / human_takeover_required / confirmation），便于程序检索与对账。</div>
<table><tbody>
<tr><th>result.json</th><td><code>{esc(_rel(result.get("files", {}).get("result_json", "")))}</code></td></tr>
<tr><th>forecast_96.csv</th><td><code>{esc(_rel(result.get("files", {}).get("forecast_csv", "")))}</code></td></tr>
<tr><th>日志条目</th><td><pre>{log_json}</pre></td></tr>
</tbody></table></div>
</div></body></html>"""


def _log_path(result: dict):
    from pathlib import Path

    from . import pipeline
    return pipeline.OUT_ROOT / "runs" / result["run_id"] / "log_entry.json"


def _rel(p: str) -> str:
    """把绝对路径收敛成项目内相对路径，页面换机器也能对上。"""
    from pathlib import Path
    root = str(Path(__file__).resolve().parent.parent) + "/"
    return str(p).replace(root, "") if p else ""
