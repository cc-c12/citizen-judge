"""假 LLM：FAKE_LLM=1 時使用，讓整個流程不花額度也能測試。"""
from __future__ import annotations


def respond(task: str, messages: list[dict], ctx: dict) -> dict:
    if task == "ask":
        evs = ctx.get("evidence") or []
        if not evs:
            return {"answer": "卷內沒有相關資料。", "cites": []}
        e = evs[0]
        t = ctx.get("target")
        if t not in ("prosecutor", "defense") and ctx.get("testimony"):
            q = ctx.get("question", "")
            best = max(ctx["testimony"], key=lambda x: sum(ch in q for ch in x.get("topic", "") + x["text"][:12]))
            return {"answer": f"（假 AI）{best['text']}", "cites": [best["ev"]]}
        if t not in ("prosecutor", "defense"):
            return {"answer": f"（假 AI）我記得的是：{e['content'][:70]}", "cites": [e["id"]]}
        side = {"prosecutor": e["prosecution"], "defense": e["defense"]}[t]
        return {"answer": f"（假 AI）依卷證 {e['id']}「{e['title']}」：{side[:80]}", "cites": [e["id"]]}
    if task == "verify":
        return {"ok": True, "problems": []}
    if task == "challenge":
        p = ctx["points"][0]
        return {"question": f"（假 AI）你有考慮到「{p['point']}」嗎？", "cites": p["evidence"][:1]}
    if task == "feedback":
        reason = ctx.get("reason", "")
        cov = [r["id"] for r in ctx["rubric"] if any(w in reason for w in ("自白", "證據", "家暴", "自首")) ][:2]
        return {"covered": cov, "specific": 2, "reply": 2, "reply_note": "（假 AI）你有回應審判長的反問。", "comment": "（假 AI）你的理由有提到關鍵證據，也可以再想想相反方向的論點。"}
    return {}
