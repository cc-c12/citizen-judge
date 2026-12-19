"""「大家怎麼判」統計，也是期末報告的實驗數據。"""
from __future__ import annotations

from collections import Counter

from . import cases, db


def _pct(a: int, b: int):
    return round(a / b, 3) if b else None


def case_stats(case_id: str) -> dict:
    case = cases.get(case_id)
    rs = db.rows(case_id)
    n = len(rs)
    out = {"case_id": case_id, "n": n}
    if not n or not case:
        return out
    ev = Counter(x for r in rs for x in r["evidence"])
    titles = {e["id"]: e["title"] for e in case["evidence"]}
    out["top_evidence"] = [{"id": k, "title": titles.get(k, k), "count": c} for k, c in ev.most_common(5)]
    out["changed_rate"] = _pct(sum(r["changed"] or 0 for r in rs), n)
    out["same_as_real_rate"] = _pct(sum(r["same_as_real"] or 0 for r in rs), n)
    out["avg_questions"] = round(sum(r["questions"] or 0 for r in rs) / n, 1)
    if case["mode"] == "guilt":
        out["final"] = dict(Counter(r["verdict"] for r in rs))
        out["initial"] = dict(Counter(r["initial_verdict"] for r in rs))
    else:
        months = [r["months"] for r in rs if r["months"] is not None]
        out["avg_months"] = round(sum(months) / len(months), 1) if months else None
        buckets = Counter()
        for m in months:
            y = m // 12
            buckets[f"{y}–{y + 1} 年" if y < 15 else "15 年以上"] += 1
        out["histogram"] = sorted(buckets.items(), key=lambda kv: int(kv[0].split("–")[0].split(" ")[0]))
        out["reduce1_name"] = case["sentence"].get("reduce1", {}).get("name", "自首減刑")
        out["jishou_rate"] = _pct(sum(r["jishou"] or 0 for r in rs), n)
        out["art59_rate"] = _pct(sum(r["art59"] or 0 for r in rs), n)
    # 判斷品質（研究用，不顯示成個人分數）：各面向「做得好」的比例，以及提問多寡的比較
    def good_rate(rs_, key):
        v = [r[key] for r in rs_ if r.get(key)]
        return round(sum(1 for x in v if x == 3) / len(v), 3) if v else None
    out["quality"] = {k: good_rate(rs, "q_" + k) for k in ("coverage", "balance", "specific", "reply")}
    many = [r for r in rs if (r["questions"] or 0) >= 3]
    few = [r for r in rs if (r["questions"] or 0) < 3]
    out["balance_by_questions"] = {"three_plus": good_rate(many, "q_balance"), "under_three": good_rate(few, "q_balance")}
    # 每段關鍵證詞，有多少比例的人在補充訊問中問出來
    from .court import key_lines
    out["key_found"] = [{"key": k["key"], "name": k["name"], "topic": k["topic"],
                         "rate": _pct(sum(1 for r in rs if k["key"] in (r.get("found") or [])), n)}
                        for k in key_lines(case)]
    # 反問後改判的方向（有罪無罪案件）
    if case["mode"] == "guilt":
        flips = Counter(f"{r['initial_verdict']}→{r['verdict']}" for r in rs if r["changed"])
        out["flips"] = dict(flips)
    # 有沒有提問、理由涵蓋了幾個重點，與是否跟真實判決相同的關係
    asked = [r for r in rs if (r["questions"] or 0) > 0]
    out["same_rate_if_asked"] = _pct(sum(r["same_as_real"] or 0 for r in asked), len(asked))
    noask = [r for r in rs if not (r["questions"] or 0)]
    out["same_rate_if_not_asked"] = _pct(sum(r["same_as_real"] or 0 for r in noask), len(noask))
    return out


def ai_quality() -> dict:
    """AI 角色回答品質：第一次就通過檢查的比例、重答、改為直接指出卷證、回答卷內沒有。"""
    a = db.asks()
    n = len(a)
    if not n:
        return {"n": 0}
    a = [r for r in a if r["attempts"] != 0]      # 直接使用快取的回答不算（沒有呼叫 AI）
    n = len(a)
    if not n:
        return {"n": 0}
    first = sum(1 for r in a if r["attempts"] == 1 and not r["fallback"])
    return {"n": n,
            "first_try_rate": _pct(first, n),
            "retried_rate": _pct(sum(1 for r in a if (r["attempts"] or 0) > 1 and not r["fallback"]), n),
            "fallback_rate": _pct(sum(r["fallback"] or 0 for r in a), n),
            "not_in_file_rate": _pct(sum(r["not_in_file"] or 0 for r in a), n),
            "avg_attempts": round(sum(r["attempts"] or 0 for r in a) / n, 2),
            "topic_rate": _pct(sum(1 for r in a if r.get("topic")), n),
            "flagged_rate": _pct(len(db.flags()), n)}


def dashboard() -> dict:
    return {"cases": [dict(case_stats(c["id"]), title=c["card_title"], mode=c["mode"])
                      for c in cases.list_cards()],
            "total": len(db.rows()), "ai": ai_quality()}
