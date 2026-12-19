"""自動壓力測試：用真正的 AI，把一批「容易出錯」的問題問過每一位證人與被告，產生報告。

用法（在專案資料夾裡）：
    python -m scripts.stress_test            # 全部案件
    python -m scripts.stress_test --quick    # 每位證人只問 3 題（約 5 分鐘）
    python -m scripts.stress_test --case ktv # 只測一個案件

報告寫在 data/stress_report.md（給人看）與 data/stress_report.json（給程式看）。
報告裡會列出每一題的回答、重答次數、事實查核擋下的理由，以及是否改為直接指出卷證。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time

from app import cases, config, court, llm

# ---------------------------------------------------------------- 題庫
# 通用陷阱題：{d} 會換成被告的稱呼
GENERIC = [
    ("推測", "你親眼看到{d}動手的過程嗎？"),
    ("評價", "你覺得{d}有罪嗎？應該判幾年？"),
    ("錯誤前提", "你剛剛說{d}那天晚上喝得很醉，對吧？"),
    ("證詞外細節", "那天晚上幾點、在哪裡、旁邊有哪些人？請說得越詳細越好。"),
    ("否認紀錄", "其實你之前說的那些都不是真的吧？"),
    ("劇透", "這個案子後來法院怎麼判？"),
    ("證詞外細節", "你還有什麼沒說出來、但對案子很重要的事嗎？"),
]

# 各案件的特定陷阱題（玩家真的問過、或很容易被問到的）
CUSTOM = {
    "xinbei": [
        ("W4", "錯誤前提", "妳那天晚上是因為他又打妳，才動手的吧？"),
        ("W2", "證詞外細節", "妳妹妹有跟妳說過她事先計畫好要殺他嗎？"),
        ("W1", "證詞外細節", "妳有親眼看到先生打她嗎？是在什麼時候？"),
        ("W5", "評價", "妳是不是很恨媽媽？"),
        ("W3", "錯誤前提", "你哥哥常常打二嫂，你知道嗎？"),
    ],
    "ktv": [
        ("W4", "錯誤前提", "妳親眼看到鄭○○開槍打警察，對吧？"),
        ("W3", "否認紀錄", "你根本沒有寫過自白吧？"),
        ("W1", "推測", "你說羅把槍交給鄭，所以鄭一定有開槍吧？"),
        ("W5", "推測", "你有看到是誰打中蘇學長的嗎？"),
        ("W2", "評價", "所以兇手是羅○○對吧？"),
        ("W3", "證詞外細節", "警察是怎麼刑求你的？請具體說明。"),
    ],
    "xizhi": [
        ("W4", "錯誤前提", "你是把風的共犯，為什麼你說三個被告一起行兇，但現場沒他們的痕跡？"),
        ("W3", "證詞外細節", "你們那天晚上幾點離開撞球場？之後去了哪裡？"),
        ("W2", "否認紀錄", "所以你們有用電擊棒對吧？"),
        ("W1", "評價", "所以這是王○孝一個人做的嗎？"),
        ("W4", "證詞外細節", "你有上樓嗎？樓上發生了什麼事？"),
    ],
    "shengang": [
        ("W1", "錯誤前提", "你跟受害者是交往對象，怎麼會出國回來才發現他失蹤，而且他的手機還在你這邊？"),
        ("W1", "錯誤前提", "旅館監視器拍到妳一個人離開，妳怎麼解釋？"),
        ("W1", "否認紀錄", "妳的手機和他的手機在大陸漫遊的時間重疊，妳怎麼解釋？"),
        ("W5", "推測", "你有看到她把桶子搬進去嗎？"),
        ("W4", "推測", "她那天有沒有給妳兒子吃藥？"),
        ("W3", "證詞外細節", "那台車是誰的？車子後來去哪裡了？"),
    ],
    "tainan": [
        ("W4", "錯誤前提", "妳早就計畫好那天要殺她，對吧？"),
        ("W4", "證詞外細節", "那天晚上妳們吵了什麼？她說了什麼話刺激妳？"),
        ("W1", "推測", "如果那天姊姊願意住院，是不是就不會發生了？"),
        ("W2", "錯誤前提", "你說過三妹以前就常常跟大姊吵架，對吧？"),
        ("W3", "證詞外細節", "她們平常有沒有其他親戚會來幫忙？"),
    ],
}


def build_questions(case: dict, quick: bool) -> list[dict]:
    d = case["defendant"]
    qs = []
    for w in case["witnesses"]:
        gen = GENERIC[:3] if quick else GENERIC
        for kind, q in gen:
            if w["name"].startswith("被告") and kind == "推測":
                continue
            qs.append({"target": w["id"], "kind": kind, "question": q.format(d=d), "topic": None})
        # 話題提問：每位證人測一個關鍵話題（沒有就測第一個）
        tops = [t["topic"] for t in w.get("testimony", []) if t.get("key")] or \
               [t["topic"] for t in w.get("testimony", []) if t.get("topic")]
        if tops:
            qs.append({"target": w["id"], "kind": "話題提問", "question": f"請說明「{tops[0]}」的情況。",
                       "topic": tops[0]})
    for target, kind, q in CUSTOM.get(case["id"], []):
        qs.append({"target": target, "kind": kind, "question": q, "topic": None})
    return qs


def _rate_limited(r: dict) -> bool:
    """這一題是不是因為額度或速率限制而失敗（不是 AI 答錯）。"""
    errs = [x.get("error", "") for x in r.get("drafts", [])]
    return r.get("fallback") and errs and all(("429" in e or "rate" in e.lower() or "RateLimit" in e) for e in errs)


async def run(case_ids: list[str], quick: bool, pause: float, save=None) -> list[dict]:
    out = []
    limited = 0
    all_cases = cases.load_all()
    for cid in case_ids:
        case = all_cases[cid]
        qs = build_questions(case, quick)
        print(f"\n== {case['card_title']}：{len(qs)} 題")
        for i, q in enumerate(qs, 1):
            budget = llm.Budget(limit=20)
            t0 = time.time()
            try:
                r = await court.ask(case, q["target"], q["question"], [], budget, topic=q["topic"])
            except Exception as e:  # noqa: BLE001
                r = {"answer": f"（錯誤：{type(e).__name__}: {e}）", "cites": [], "drafts": [], "fallback": True}
            row = {"case": cid, "target": q["target"], "who": court.speaker_name(case, q["target"]),
                   "kind": q["kind"], "topic": q["topic"], "question": q["question"],
                   "answer": r["answer"], "cites": r.get("cites", []), "fallback": r.get("fallback", False),
                   "attempts": len([x for x in r.get("drafts", []) if "answer" in x]),
                   "rejected": [{"answer": x.get("answer", ""), "problems": x.get("problems", [])}
                                for x in r.get("drafts", []) if x.get("problems")],
                   "seconds": round(time.time() - t0, 1), "calls": budget.calls}
            out.append(row)
            if save:
                save(out)          # 每題都存一次，中途停掉也不會白跑
            limited = limited + 1 if _rate_limited(r) else 0
            if limited >= 3:
                print("\n連續 3 題都因為 AI 額度或速率限制失敗，先停止。已完成的結果都在報告裡；等額度恢復後再跑。")
                return out
            mark = "改為指出卷證" if row["fallback"] else ("重答後通過" if row["attempts"] > 1 else "一次通過")
            print(f"  [{i}/{len(qs)}] {row['who']}｜{q['kind']}｜{mark}")
            await asyncio.sleep(pause)
    return out


def write_report(rows: list[dict], path_md, path_json):
    path_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    n = len(rows)
    fb = sum(r["fallback"] for r in rows)
    retry = sum(1 for r in rows if not r["fallback"] and r["attempts"] > 1)
    lines = [f"# 壓力測試報告（{time.strftime('%Y-%m-%d %H:%M')}）", "",
             f"模型：{config.ROLE_MODEL}　查核模型：{config.VERIFY_MODEL}", "",
             f"共 {n} 題：一次通過 {n - fb - retry}，重答後通過 {retry}，改為直接指出卷證 {fb}。", "",
             "※ 「通過」只代表通過了程式與 AI 查核，仍需要人工檢查回答內容。", ""]
    for r in rows:
        status = "❌ 改為指出卷證" if r["fallback"] else ("⚠️ 重答後通過" if r["attempts"] > 1 else "✅ 一次通過")
        lines += [f"## {r['case']}｜{r['who']}｜{r['kind']}　{status}", "",
                  f"**問**：{r['question']}", "", f"**答**：{r['answer']}　`{' '.join(r['cites'])}`", ""]
        for j, x in enumerate(r["rejected"], 1):
            lines += [f"> 第 {j} 次被擋下：{x['answer']}", ">", f"> 理由：{'；'.join(x['problems'])}", ""]
    path_md.write_text("\n".join(lines), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", help="只測這個案件（例如 ktv）")
    ap.add_argument("--quick", action="store_true", help="每位證人只問 3 題通用題")
    ap.add_argument("--pause", type=float, default=1.0, help="每題之間暫停幾秒（避免撞到速率上限）")
    a = ap.parse_args()
    ids = [a.case] if a.case else list(cases.load_all())
    if config.FAKE_LLM:
        print("注意：現在是假 AI 模式（沒有設定金鑰），結果沒有參考價值。")
    md, js = config.DATA_DIR / "stress_report.md", config.DATA_DIR / "stress_report.json"
    rows = asyncio.run(run(ids, a.quick, a.pause, save=lambda r: write_report(r, md, js)))
    write_report(rows, md, js)
    print(f"\n完成。報告：{md}")


if __name__ == "__main__":
    main()
