"""Web 演示台（FastAPI）：选择/上传 CSV → 一键跑闭环 → 看曲线、风险标签、建议草稿 → 人工确认。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "selftest"))

from src import pipeline, render  # noqa: E402
from cases import CASES, build_cases  # noqa: E402

app = FastAPI(title="电价申报辅助 MVP")


def _upload_dir() -> Path:
    import tempfile
    d = ROOT / "data" / "uploads"
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".wtest"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return d
    except OSError:
        fb = Path(tempfile.gettempdir()) / "price-forecast-mvp-uploads"
        fb.mkdir(parents=True, exist_ok=True)
        return fb


UPLOAD_DIR = _upload_dir()


def _all_runs() -> list[dict]:
    runs_dir = pipeline.OUT_ROOT / "runs"
    if not runs_dir.exists():
        return []
    items = []
    for p in sorted(runs_dir.glob("*/result.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
            out = {
                "output": {
                    "suggestion_mode": r.get("suggestion_mode"),
                    "confidence": (r.get("confidence") or {}).get("score"),
                    "alert_codes": [a["code"] for a in r.get("alerts", [])],
                }
            }
            items.append({"run_id": r["run_id"], "case": r["case"], "ts": r.get("created_at", ""), **out})
        except Exception:  # noqa: BLE001
            continue
    return items


@app.get("/", response_class=HTMLResponse)
def home():
    return render.render_home(_all_runs()[:40], CASES)


@app.get("/run/{run_id}", response_class=HTMLResponse)
def run_page(run_id: str):
    p = pipeline.OUT_ROOT / "runs" / run_id / "result.json"
    if not p.exists():
        return HTMLResponse("<h3>run 不存在</h3><a href='/'>返回</a>", status_code=404)
    return render.render_run(json.loads(p.read_text(encoding="utf-8")))


@app.post("/api/demo-run")
def demo_run(case: str):
    if case not in CASES:
        return JSONResponse({"detail": f"未知用例: {case}"}, status_code=400)
    paths = build_cases()
    meta = CASES[case]
    res = pipeline.run(str(paths[case]), case=case, policy_tags=meta["policy_tags"],
                       policy_note=meta["policy_note"])
    return {"run_id": res["run_id"], "suggestion_mode": res["suggestion_mode"],
            "confidence": (res.get("confidence") or {}).get("score")}


@app.post("/api/upload-run")
async def upload_run(file: UploadFile = File(...), case: str = Form("upload"),
                     policy_tags: str = Form(""), policy_note: str = Form("")):
    dst = UPLOAD_DIR / Path(file.filename or "upload.csv").name
    dst.write_bytes(await file.read())
    tags = [t.strip() for t in policy_tags.replace("，", ",").split(",") if t.strip()]
    res = pipeline.run(str(dst), case=case, policy_tags=tags, policy_note=policy_note)
    return RedirectResponse(f"/run/{res['run_id']}", status_code=303)


@app.post("/api/confirm")
async def confirm(payload: dict):
    try:
        res = pipeline.confirm(payload["run_id"], payload["action"],
                               payload.get("by", "operator"), payload.get("note", ""))
        return {"ok": True, "confirmation": res["confirmation"]}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "detail": str(e)}, status_code=400)


@app.get("/api/run/{run_id}")
def api_run(run_id: str):
    p = pipeline.OUT_ROOT / "runs" / run_id / "result.json"
    if not p.exists():
        return JSONResponse({"detail": "not found"}, status_code=404)
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/logs", response_class=HTMLResponse)
def logs():
    p = pipeline.LOG_PATH
    rows = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            out = e.get("output", {})
            ev = e.get("event", "run")
            rows.append(
                "<tr>"
                f"<td>{e.get('ts', '')}</td><td>{ev}</td>"
                f"<td><a href='/run/{e.get('run_id', '')}'>{e.get('run_id', '')}</a></td>"
                f"<td>{e.get('status', '')}</td>"
                f"<td>{out.get('confidence', '')}</td><td>{out.get('suggestion_mode', out.get('action', ''))}</td>"
                f"<td>{e.get('human_takeover_required', '')}</td>"
                f"<td>{json.dumps(e.get('confirmation', {}), ensure_ascii=False)}</td>"
                "</tr>"
            )
    body = "".join(reversed(rows)) or '<tr><td colspan="8">暂无日志</td></tr>'
    return HTMLResponse(f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>日志</title>
<style>{render.CSS}</style></head><body><div class="wrap"><div class="top"><h1>运行日志 <span class="sub">output/logs.jsonl</span></h1>
<a href="/">← 返回演示台</a></div><div class="card"><table>
<thead><tr><th>时间</th><th>事件</th><th>run_id</th><th>状态</th><th>置信度</th><th>模式/动作</th><th>需人工接管</th><th>确认状态</th></tr></thead>
<tbody>{body}</tbody></table></div></div></body></html>""")
