"""國民法官模擬器：FastAPI 後端。"""
from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import cases, config, court, db, llm, stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = FastAPI(title="國民法官模擬器")
STATIC = config.ROOT / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# 第一次啟動時，如果有打包好的歷史紀錄（app/seed/verdicts.json），就匯入給「大家怎麼判」使用
_seeded = db.import_seed(config.ROOT / "app" / "seed" / "verdicts.json")
if _seeded:
    logging.getLogger("main").info("匯入 %d 筆歷史判決紀錄", _seeded)

SESSIONS: dict[str, dict] = {}
SESSION_TTL = 6 * 3600


def _session(sid: str) -> dict:
    s = SESSIONS.get(sid)
    if not s:
        raise HTTPException(404, "找不到這場審判，請重新開始")
    return s


def _cleanup():
    now = time.time()
    for k in [k for k, v in SESSIONS.items() if now - v["t"] > SESSION_TTL]:
        SESSIONS.pop(k, None)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/cases")
def list_cases():
    return {"cases": cases.list_cards(), "fake": config.FAKE_LLM, "max_questions": config.MAX_QUESTIONS,
            "invalid": cases.load_errors()}


@app.get("/api/cases/{case_id}")
def get_case(case_id: str):
    c = cases.get(case_id)
    if not c:
        raise HTTPException(404, "沒有這個案件")
    return cases.public_view(c)


class StartIn(BaseModel):
    case_id: str


@app.post("/api/session")
def start(body: StartIn):
    _cleanup()
    if not cases.get(body.case_id):
        raise HTTPException(404, "沒有這個案件")
    sid = uuid.uuid4().hex[:12]
    SESSIONS[sid] = {"id": sid, "case_id": body.case_id, "t": time.time(), "history": [],
                     "budget": llm.Budget(limit=config.MAX_LLM_CALLS_PER_GAME), "initial": None, "done": False}
    return {"session_id": sid, "max_questions": config.MAX_QUESTIONS}


class AskIn(BaseModel):
    session_id: str
    target: str
    question: str = Field(min_length=1, max_length=config.QUESTION_MAX_CHARS)
    topic: str | None = None     # 點證人的話題標籤提問


@app.post("/api/ask")
async def ask(body: AskIn):
    s = _session(body.session_id)
    case = cases.get(s["case_id"])
    if s["done"]:
        raise HTTPException(400, "已經宣判了")
    if len(s["history"]) >= config.MAX_QUESTIONS:
        raise HTTPException(400, f"每場最多提問 {config.MAX_QUESTIONS} 題")
    try:
        court.speaker_name(case, body.target)
    except KeyError:
        raise HTTPException(400, "沒有這個角色") from None
    topic = None
    if body.topic:
        w = next((w for w in case["witnesses"] if w["id"] == body.target), None)
        if not w or body.topic not in {t.get("topic") for t in w.get("testimony", [])}:
            raise HTTPException(400, "這位證人沒有這個話題")
        topic = body.topic
    ckey = court.topic_key(case, body.target, topic) if topic else None
    cached = db.cache_get(ckey) if ckey else None
    if cached:
        # 同一個話題已經有人問過、而且通過檢查：直接用存好的回答，不再呼叫 AI
        r = {"speaker": court.speaker_name(case, body.target), "answer": cached["answer"], "cites": cached["cites"],
             "retrieved": cached["cites"], "drafts": [], "fallback": False, "not_in_file": False, "cached": True}
    else:
        try:
            r = await court.ask(case, body.target, body.question.strip(), s["history"], s["budget"], topic=topic)
        except llm.BudgetExceeded as e:
            raise HTTPException(429, str(e)) from None
        if ckey and not r["fallback"] and not r.get("not_in_file"):
            db.cache_put(ckey, r["answer"], r["cites"])
    r["surfaced"] = [] if r["fallback"] else court.surfaced(case, body.target, r["answer"])
    w = next((w for w in case["witnesses"] if w["id"] == body.target), None)
    r["surfaced_topics"] = list(dict.fromkeys(w["testimony"][i].get("topic", "") for i in r["surfaced"])) if w else []
    s["history"].append({"target": body.target, "speaker": r["speaker"], "question": body.question.strip(),
                         "answer": r["answer"], "cites": r["cites"], "surfaced": r["surfaced"], "topic": topic,
                         "cache_key": ckey})
    db.save_ask({"session": s["id"], "case_id": case["id"], "target": body.target, "question": body.question.strip(),
                 "answer": r["answer"], "cites": r["cites"], "retrieved": r["retrieved"],
                 "attempts": 0 if r.get("cached") else (len([d for d in r["drafts"] if "answer" in d]) or len(r["drafts"])),
                 "fallback": int(r["fallback"]), "not_in_file": int(r.get("not_in_file", False)),
                 "topic": topic or ""})
    return {**r, "remaining": config.MAX_QUESTIONS - len(s["history"])}


class DecisionIn(BaseModel):
    session_id: str
    verdict: str | None = None          # convict / acquit（有罪無罪案件）
    months: int | None = None           # 量刑案件
    jishou: bool = False
    art59: bool = False
    reason: str = Field(min_length=config.REASON_MIN_CHARS, max_length=config.REASON_MAX_CHARS)
    evidence: list[str] = []
    reply: str = Field(default="", max_length=400)   # 對審判長反問的回應（最後判決時填）


def _check_decision(case: dict, d: DecisionIn) -> dict:
    ev_ids = {e["id"] for e in case["evidence"]}
    out = {"reason": d.reason.strip(), "evidence": list(dict.fromkeys(x for x in d.evidence if x in ev_ids))[:3]}
    if case["mode"] == "guilt":
        if d.verdict not in ("convict", "acquit"):
            raise HTTPException(400, "請選擇有罪或無罪")
        out["verdict"] = d.verdict
    else:
        s = case["sentence"]
        lo = min_months(s, d.jishou, d.art59)
        if d.months is None or not (lo <= d.months <= s["max_months"]):
            raise HTTPException(400, f"刑度必須在 {lo // 12} 年 {lo % 12} 月到 {s['max_months'] // 12} 年之間")
        out.update(months=int(d.months), jishou=d.jishou, art59=d.art59, verdict="sentence")
    return out


def min_months(s: dict, jishou: bool, art59: bool) -> int:
    if jishou and art59:
        return s["art59_min_months"]
    if jishou or art59:
        return s["jishou_min_months"]
    return s["base_min_months"]


@app.post("/api/deliberate")
async def deliberate(body: DecisionIn):
    """第一次評議：記下玩家原本的判斷，審判長提出反問。"""
    s = _session(body.session_id)
    case = cases.get(s["case_id"])
    d = _check_decision(case, body)
    s["initial"] = d
    try:
        ch = await court.challenge(case, d, s["budget"])
    except llm.BudgetExceeded:
        ch = {"question": "請再檢視一次卷證，確認你的判斷。", "cites": [], "fallback": True}
    s["challenge"] = ch
    return ch


@app.post("/api/final")
async def final(body: DecisionIn):
    """最後判決：揭曉真實判決、分析、存進統計。"""
    s = _session(body.session_id)
    case = cases.get(s["case_id"])
    if s["done"]:
        raise HTTPException(400, "已經宣判了")
    d = _check_decision(case, body)
    if s.get("challenge") and len(body.reply.strip()) < 5:
        raise HTTPException(400, "請先寫幾句話回應審判長的反問（至少 5 個字）")
    d["reply"] = body.reply.strip()
    d["challenge"] = (s.get("challenge") or {}).get("question", "")
    init = s["initial"] or d
    cmp_ = court.compare(case, d)
    try:
        fb = await court.feedback(case, d, s["budget"])
    except llm.BudgetExceeded:
        cov = {r["id"] for r in case["rubric"] if set(r["evidence"]) & set(d["evidence"])}
        fb = {"covered": sorted(cov), "by_reason": [], "by_evidence": sorted(cov), "comment": None,
              "quality": court.quality(case, d, cov, set(), None, reply_level=None)}
    changed = (init.get("verdict") != d.get("verdict")) if case["mode"] == "guilt" \
        else (init.get("months") != d.get("months"))
    db.save({"id": s["id"], "case_id": case["id"], "mode": case["mode"],
             "initial_verdict": init.get("verdict"), "initial_months": init.get("months"),
             "verdict": d.get("verdict"), "months": d.get("months"),
             "jishou": int(bool(d.get("jishou"))), "art59": int(bool(d.get("art59"))),
             "changed": int(changed), "reason": d["reason"], "evidence": d["evidence"],
             "covered": fb["covered"], "questions": len(s["history"]), "same_as_real": int(cmp_["same"]),
             "llm_calls": s["budget"].calls,
             "q_coverage": (fb.get("quality") or {}).get("coverage"),
             "q_balance": (fb.get("quality") or {}).get("balance"),
             "q_specific": (fb.get("quality") or {}).get("specific"),
             "q_reply": (fb.get("quality") or {}).get("reply"), "reply": d.get("reply", ""),
             "found": court.found_keys(case, s["history"])})
    s["done"] = True
    found = set(court.found_keys(case, s["history"]))
    keys = court.key_lines(case)
    return {"found": sorted(found), "keys_total": len(keys),
            "missed": [k for k in keys if k["key"] not in found],"decision": d, "initial": init, "changed": changed, "compare": cmp_, "feedback": fb,
            "reveal": cases.reveal_view(case), "stats": stats.case_stats(case["id"]),
            "history": s["history"]}


class FlagIn(BaseModel):
    session_id: str
    index: int                      # 第幾題（從 0 開始）
    note: str = Field(default="", max_length=200)


@app.post("/api/flag")
def flag(body: FlagIn):
    """玩家回報「這個回答怪怪的」：記下來，之後匯出檢查、修正。"""
    s = _session(body.session_id)
    if not (0 <= body.index < len(s["history"])):
        raise HTTPException(400, "找不到這一題")
    h = s["history"][body.index]
    if h.get("flagged"):
        return {"ok": True}
    h["flagged"] = True
    if h.get("cache_key"):
        db.cache_drop(h["cache_key"])
    db.save_flag({"session": s["id"], "case_id": s["case_id"], "target": h["target"], "topic": h.get("topic") or "",
                  "question": h["question"], "answer": h["answer"], "note": body.note.strip()})
    return {"ok": True}


@app.get("/api/stats")
def get_stats():
    return dict(stats.dashboard(), usage=llm.daily_usage())


@app.get("/api/export")
def export_all():
    """下載全部判決紀錄（免費的 Hugging Face Space 重啟後資料會消失，報告前先備份）。"""
    return JSONResponse({"exported": time.time(), "verdicts": db.rows(), "asks": db.asks(), "flags": db.flags(),
                         "topic_cache": db.cache_all()},
                        headers={"Content-Disposition": "attachment; filename=citizen-judge-export.json"})
