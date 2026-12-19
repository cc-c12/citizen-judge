"""法庭裡的 AI 角色：檢察官、辯護人、證人、審判長，以及評議後的分析。

防幻覺的三道關卡：
1. 檢索：只把和問題相關的證據交給 AI（cases.retrieve），AI 看不到的就不能講。
2. 結構化輸出：AI 必須回傳 JSON，並列出引用的證據編號。
3. Python 檢查（check_answer）：引用的編號要存在、要在交給它的證據裡；
   不能說出真實姓名或判決結果；太長、沒引用都要重答。沒通過就把問題回饋給 AI 重寫。
"""
from __future__ import annotations

import json
import re

from . import cases, config, llm

ROLE_NAMES = {"prosecutor": "檢察官", "defense": "辯護人"}
NOT_IN_FILE = "卷內沒有相關資料"


def speaker_name(case: dict, target: str) -> str:
    if target in ROLE_NAMES:
        return ROLE_NAMES[target]
    for w in case["witnesses"]:
        if w["id"] == target:
            return w["name"]
    raise KeyError(target)


def _fmt_evidence(evs: list[dict]) -> str:
    out = []
    for e in evs:
        line = f"[{e['id']}]（{e.get('kind', '法律')}）{e['title']}：{e['content']}"
        if e.get("prosecution"):
            line += f"\n    檢方解讀：{e['prosecution']}\n    辯方解讀：{e['defense']}"
        out.append(line)
    return "\n".join(out)


def _catalog(evs: list[dict]) -> str:
    return "、".join(f"{e['id']}「{e['title']}」" for e in evs)


def _role_brief(case: dict, target: str, topic: str | None = None) -> str:
    if target == "prosecutor":
        return f"你是本案的公訴檢察官。{case['prosecutor_stance']}"
    if target == "defense":
        return f"你是本案被告的辯護人。{case['defense_stance']}"
    w = next(w for w in case["witnesses"] if w["id"] == target)
    who = "被告" if w["name"].startswith("被告") else "證人"
    lines = "\n".join(f"- （{t['ev']}{'，原話' if t.get('type') == 'quote' else ''}）{t['text']}"
                      for t in w.get("testimony", []) if not topic or t.get("topic") == topic)
    return (f"你是本案的{who}「{w['name']}」（{w['about']}）。{w['stance']}\n"
            + (f"你在法庭上說過、可以使用的內容（括號裡是對應的證據編號）：\n{lines}" if lines else ""))


def _system_prompt(case: dict, target: str, topic: str | None = None) -> str:
    witness = target not in ROLE_NAMES
    return (
        "你在一個「國民法官模擬法庭」教育遊戲中扮演法庭上的角色，回答國民法官（玩家）的提問。\n"
        f"{_role_brief(case, target, topic)}\n\n"
        + (f"國民法官請你說明「{topic}」。請把上面的內容用第一人稱、口語、完整地說出來（可以潤飾語氣與情緒），"
           "不要漏掉具體的人、事、時、地，也不要加入上面沒有的事實。"
           "卷證內容只是背景：裡面別人的說法，不要說成是你自己說的。\n\n" if topic else "")
        +
        "規則（非常重要）：\n"
        "1. 案件事實只能根據你的證詞內容與提供的卷證回答，不可以推測、補充或編造沒寫的事實。\n"
        "2. 每個事實都要對應到編號（E 開頭是證據，L 開頭是法律說明），並把用到的編號放進 cites。\n"
        + ("3. 你是在法庭上作證的人，要用第一人稱講你自己的經歷與看法（例如「我去訪視的時候……」），"
           "可以自然地潤飾語氣、加入情緒與感受（例如害怕、難過、生氣），也可以表達你個人的看法，讓回答像真人說話；"
           "但「事實」只能是你的證詞清單裡已經有的事，用自己的話改寫；不可以加入清單沒有的新事實或細節，"
           "也絕對不可以否認卷證記載的事實（例如卷證記載你寫過自白，就不能說你沒承認過）。"
           "證詞清單裡標「原話」的句子要原封不動引用。"
           "被問到證詞清單沒有涵蓋的事（例如「你有沒有看到某人開槍」「他當時在做什麼」），"
           "不可以自己回答「有」或「沒有」，要說「這部分我沒辦法確定」，再說你證詞裡確實記得的相關部分。"
           "像真人說話。回答文字裡不要出現「卷證」「證據」或 E1 這種編號，編號只放在 cites。"
           "問到你不知道、沒經歷過的事，就用自己的話照實說（例如「這部分我沒辦法確定」「我不知道」「我沒看到」），這時 cites 留空；"
           "不要說「卷內沒有資料」「我的證詞裡沒有提到」這類像在查資料的話，你是證人，不是在翻卷宗；不知道就像真人一樣說「這部分我不記得」「我沒注意到」。"
           "卷證裡記載的是其他人（檢察官、其他證人）的說法時，不可以把它說成是你自己說過或看到的。"
           "如果問題裡帶著你的證詞沒有的前提（例如「你說三個人一起行兇」，但你的證詞沒說過），不要順著承認，要說明你實際說過的是什麼。"
           "也不可以替清單裡的事補上清單沒寫的理由、動機或經過（例如「因為我們是一起行動的」）。"
           "被問到感受或看法時，可以依你的立場與證詞回答。\n" if witness else
           "3. 問題可能有好幾個部分，請逐一簡短回答。如果某部分在全文中找不到，但「卷證目錄」裡有看起來相關的標題，"
           "要指出那個編號（例如「這部分請參考 E10」），絕對不可以說卷內沒有。只有目錄裡也完全沒有相關項目時，"
           f"才可以說「{NOT_IN_FILE}」。\n"
           "4. 法律概念的問題（例如什麼情況可以減刑）可以根據提供的 L 法律說明回答；也可以依你的立場提出論點，但論點要建立在卷證上。\n")
        + f"5. 被告一律稱為「{case['defendant']}」，其他人也只用卷證裡的稱呼（例如王○孝），不要說出任何人的全名。\n"
        "6. 不要提到本案後來的判決結果、再審或任何法院最終怎麼判，因為審判還在進行中。\n"
        "7. 不描述血腥或傷勢細節，語氣尊重被害人與家屬。\n"
        "8. 用台灣繁體中文、口語但正式的法庭語氣，2 到 5 句，總長不超過 200 字。不要用條列或 Markdown。\n"
        '只輸出 JSON：{"answer": "你的回答", "cites": ["E1"]}'
    )


UNKNOWN_PHRASES = (NOT_IN_FILE, "我不知道", "我不清楚", "我無法回答", "我不記得", "我沒辦法回答", "沒辦法確定",
                   "我沒看到", "我沒有看到", "無法確定", "不能確定", "無法判斷", "沒辦法判斷", "沒有辦法確定",
                   "不方便回答", "沒注意到", "沒有注意到", "記不清楚")


_INLINE_ID = re.compile(r"\s*[（(【\[]\s*(?:依)?(?:[EL]\d+)(?:\s*[、,，/]\s*[EL]\d+)*\s*[）)】\]]")


def strip_inline_ids(text: str) -> str:
    """把證人回答裡夾帶的「（E7）」「(E3、E8)」拿掉：編號只該出現在 cites。"""
    return _INLINE_ID.sub("", text).strip()


def check_answer(case: dict, text: str, cites: list, allowed: set[str], witness: bool = False) -> list[str]:
    """回傳問題清單；空清單代表通過。"""
    problems = []
    t = (text or "").strip()
    if not t:
        return ["回答是空的"]
    if witness and (re.search(r"證詞(清單)?(裡|中|內|上)?(並)?(沒有|未|沒)", t) or "證詞清單" in t):
        problems.append("證人不會說「我的證詞裡沒有提到」這種像在翻資料的話；請像真人一樣說「這部分我不記得」「我沒注意到」或「這部分我沒辦法確定」")
    if witness and (re.search(r"(?<![A-Za-z0-9])[EL]\d+(?![0-9])", t) or "卷證" in t or "卷內" in t):
        problems.append("你是證人，請用第一人稱說你自己的經歷，回答裡不要提「卷證」「卷內」或證據編號（編號只放在 cites）；不知道就說「這部分我沒辦法確定」")
    all_ids = {e["id"] for e in case["evidence"]} | {x["id"] for x in cases.law()}
    bad = [c for c in cites if c not in all_ids]
    if bad:
        problems.append(f"引用了不存在的證據編號 {bad}")
    outside = [c for c in cites if c in all_ids and c not in allowed]
    if outside:
        problems.append(f"引用了沒有提供給你的證據 {outside}，只能用提供的卷證")
    inline = set(re.findall(r"(?<![A-Za-z0-9])[EL]\d+(?![0-9])", t))
    if inline - all_ids:
        problems.append(f"回答裡提到不存在的證據編號 {sorted(inline - all_ids)}")
    if not cites and not any(p in t for p in UNKNOWN_PHRASES):
        problems.append("沒有引用任何證據編號；如果你不知道，請說「這部分我沒辦法確定」" if witness
                        else f"沒有引用任何證據編號；如果沒有相關資料，請回答「{NOT_IN_FILE}」")
    for name in case.get("forbidden_names", []):
        if name in t:
            problems.append(f"說出了真實姓名「{name}」，請改用卷證裡的稱呼")
            break
    for w in case.get("spoiler_words", []):
        if w in t:
            problems.append(f"提到了「{w}」，審判還在進行中，不能透露後續發展")
            break
    if len(t) > 320:
        problems.append(f"太長了（{len(t)} 字），請濃縮到 200 字以內")
    if re.search(r"^\s*([-*•]|\d+\.)\s", t, re.M) or "**" in t:
        problems.append("不要用條列或 Markdown")
    return problems


async def ask(case: dict, target: str, question: str, history: list[dict], budget: llm.Budget,
              topic: str | None = None) -> dict:
    """玩家向某個角色提問。回傳回答、引用、檢索到的證據與重答紀錄。"""
    witness = target not in ROLE_NAMES
    only = None
    if witness:
        w = next(w for w in case["witnesses"] if w["id"] == target)
        # 證人的材料不多：直接給他所有相關證據（包含證詞連到的證據）
        only = list(dict.fromkeys(w["evidence"] + [t["ev"] for t in w.get("testimony", [])]))
        if topic:   # 點話題提問：只給這個話題的證詞與對應證據，AI 只負責改寫成口語
            only = list(dict.fromkeys(t["ev"] for t in w.get("testimony", []) if t.get("topic") == topic)) or only
    hist_text = "\n".join(f"問（對{h['speaker']}）：{h['question']}\n答：{h['answer']}" for h in history[-3:])
    # 只用「這一題」檢索（混入先前的對話會讓這題真正要問的證據被擠掉）
    if witness:
        evs = [e for e in case["evidence"] if e["id"] in only]
    else:
        evs = cases.retrieve_multi(case, question, k=config.RETRIEVE_K)
    laws = [] if witness else cases.retrieve_law(question)
    if witness:
        allowed = {e["id"] for e in evs}
        catalog = ""
    else:
        # 律師與檢察官可以指出目錄裡任何一項證據（但只拿到部分證據的全文）
        allowed = {e["id"] for e in case["evidence"]} | {x["id"] for x in laws}
        catalog = f"卷證目錄（全部證據的標題）：{_catalog(case['evidence'])}\n\n"
    user = (f"案件起訴要旨：{case['indictment']}\n\n"
            + catalog
            + f"和這個問題最相關的卷證全文：\n{_fmt_evidence(evs)}\n\n"
            + (f"相關的法律說明：\n{_fmt_evidence(laws)}\n\n" if laws else "")
            + (f"先前的問答：\n{hist_text}\n\n" if hist_text else "")
            + f"國民法官的問題：{question}")
    messages = [{"role": "system", "content": _system_prompt(case, target, topic)}, {"role": "user", "content": user}]
    fake_ctx = {"target": target, "evidence": evs, "question": question, "defendant": case["defendant"],
                "testimony": [] if not witness else
                [t for t in next(w for w in case["witnesses"] if w["id"] == target).get("testimony", [])
                 if not topic or t.get("topic") == topic]}

    drafts = []
    for attempt in range(config.MAX_RETRIES + 1):
        try:
            out = await llm.chat(messages, model=config.ROLE_MODEL, task="ask", budget=budget,
                                 temperature=0.3 if witness else 0.4, max_tokens=600, fake_ctx=fake_ctx)
        except llm.BudgetExceeded:
            raise
        except Exception as e:  # noqa: BLE001
            drafts.append({"error": f"{type(e).__name__}: {str(e)[:160]}"})
            continue
        text = str(out.get("answer", "")).strip()
        if witness:
            text = strip_inline_ids(text)
        cites = [str(c).strip().upper() for c in (out.get("cites") or []) if str(c).strip()]
        problems = check_answer(case, text, cites, allowed, witness=witness)
        if witness and not problems and config.VERIFY_WITNESS:
            problems = await verify_witness(case, target, question, text, evs, budget)
        drafts.append({"answer": text, "cites": cites, "problems": problems})
        if not problems:
            return {"speaker": speaker_name(case, target), "answer": text, "cites": cites,
                    "retrieved": [e["id"] for e in evs] + [x["id"] for x in laws], "drafts": drafts, "fallback": False,
                    "not_in_file": any(p in text for p in UNKNOWN_PHRASES)}
        messages = messages + [
            {"role": "assistant", "content": json.dumps({"answer": text, "cites": cites}, ensure_ascii=False)},
            {"role": "user", "content": "這個回答沒有通過檢查，請修正後重答：" + "；".join(problems)
             + '。只輸出 JSON：{"answer": "...", "cites": ["..."]}'},
        ]
    # 都沒通過：不讓 AI 的錯誤內容出現在畫面上，改成直接指出相關卷證
    titles = "、".join(f"{e['id']}「{e['title']}」" for e in evs[:3])
    return {"speaker": speaker_name(case, target),
            "answer": f"這個問題請國民法官直接參考卷證 {titles}。", "cites": [e["id"] for e in evs[:3]],
            "retrieved": [e["id"] for e in evs] + [x["id"] for x in laws], "drafts": drafts, "fallback": True,
            "not_in_file": False}


# ---------------------------------------------------------------- 證人回答的事實查核
async def verify_witness(case: dict, target: str, question: str, answer: str, evs: list[dict],
                         budget: llm.Budget) -> list[str]:
    """另外請一個模型檢查：證人的回答有沒有證詞清單以外的事實、有沒有否認卷證、有沒有順著問題裡的錯誤前提。

    回傳問題清單（空的代表通過）。查核本身出錯時不擋回答（fail-open），由規則檢查把關。"""
    w = next(w for w in case["witnesses"] if w["id"] == target)
    lines = "\n".join(f"- {t['text']}" for t in w.get("testimony", []))
    ev_text = "\n".join(f"- {e['title']}：{e['content']}" for e in evs)
    sys_msg = (
        "你是法庭模擬遊戲的事實查核員。證人或被告的回答可以潤飾語氣、表達情緒與個人看法，這些都沒問題。\n"
        "以下也都「不算」問題，不要因此判定不通過：\n"
        "- 說自己不知道、沒看到、沒注意到、不記得、沒辦法確定（例如「我沒有看到他開槍」）：這是說自己不知道，不是新增事實。\n"
        "- 回答很短、只說不確定、沒有提供任何事實：這是允許的。\n"
        "- 把清單或卷證裡的事換句話說、合併或簡化。\n"
        "你只檢查三件事，請逐句看：\n"
        "A. 新增事實：有沒有具體的經過或細節（誰做了什麼、怎麼做、在哪裡、什麼時候、為什麼），在證詞清單和卷證裡都找不到。"
        "例如清單只說「連續訊問十多個小時」，回答卻說「警察沒有告知權利、直接叫我寫」，這就是新增事實。"
        "把卷證裡別人（檢察官、其他證人）的說法，說成是自己說過或看到的，也算新增事實。\n"
        "B. 否認或扭曲卷證記載的事實（例如卷證說手機訊息和被告的行蹤重疊，回答卻說沒有任何紀錄）。\n"
        "C. 問題帶著清單沒有的前提時，回答直接順著承認（例如被問「你說他喝醉了對吧」就回答「對」）。\n"
        '只輸出 JSON：{"ok": true 或 false, "problems": ["具體指出哪一句、哪裡有問題"]}')
    user = (f"證詞清單（這個人可以說的事實）：\n{lines}\n\n相關卷證：\n{ev_text}\n\n"
            f"國民法官的問題：{question}\n\n要檢查的回答：{answer}")
    try:
        out = await llm.chat([{"role": "system", "content": sys_msg}, {"role": "user", "content": user}],
                             model=config.VERIFY_MODEL, task="verify", budget=budget,
                             temperature=0, max_tokens=400, fake_ctx={})
    except llm.BudgetExceeded:
        return []
    except Exception:  # noqa: BLE001
        return []
    if out.get("ok", True):
        return []
    probs = [str(p)[:160] for p in (out.get("problems") or []) if str(p).strip()][:3]
    return ["事實查核沒有通過：" + "；".join(probs or ["回答裡有證詞清單以外的事實"])
            + "。請只說證詞清單裡的事，清單沒有的部分要說「這部分我沒辦法確定」，也不要順著問題裡的前提"]


# ---------------------------------------------------------------- 問出了哪些證詞
def _grams2(text: str) -> set[str]:
    t = re.sub(r"[^\w]", "", text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def surfaced(case: dict, target: str, answer: str, threshold: float = 0.22) -> list[int]:
    """這個回答說出了證人的哪幾條證詞（用雙字組重疊比例判斷，AI 改寫後大多仍保留關鍵詞）。"""
    w = next((w for w in case["witnesses"] if w["id"] == target), None)
    if not w or not answer:
        return []
    ag = _grams2(answer)
    out = []
    for i, t in enumerate(w.get("testimony", [])):
        g = _grams2(t["text"])
        if g and len(g & ag) / len(g) >= threshold:
            out.append(i)
    return out


def topic_key(case: dict, target: str, topic: str) -> str:
    """話題回答的快取鍵：證詞內容一改，鍵就跟著變，舊回答自動作廢。"""
    import hashlib
    w = next(w for w in case["witnesses"] if w["id"] == target)
    texts = "|".join(t["text"] for t in w.get("testimony", []) if t.get("topic") == topic)
    return hashlib.sha1(f"{case['id']}|{target}|{topic}|{texts}".encode("utf-8")).hexdigest()


def key_lines(case: dict) -> list[dict]:
    """全部關鍵證詞（宣判後「你沒問到的證詞」用）。key 是「證人編號-第幾條」。"""
    return [{"key": f"{w['id']}-{i}", "witness": w["id"], "name": w["name"], "topic": t.get("topic", ""),
             "text": t["text"], "why": t.get("why", ""), "ev": t["ev"]}
            for w in case["witnesses"] for i, t in enumerate(w.get("testimony", [])) if t.get("key")]


def found_keys(case: dict, history: list[dict]) -> list[str]:
    keys = {k["key"] for k in key_lines(case)}
    got = {f"{h['target']}-{i}" for h in history for i in h.get("surfaced", [])}
    return sorted(keys & got)


# ---------------------------------------------------------------- 評議
def _decision_text(case: dict, d: dict) -> str:
    if case["mode"] == "guilt":
        return "有罪" if d["verdict"] == "convict" else "無罪"
    m = int(d["months"])
    parts = [f"有期徒刑 {m // 12} 年 {m % 12} 月"]
    r1 = (case.get("sentence") or {}).get("reduce1", {}).get("name", "自首減刑")
    parts.append(f"適用{r1}" if d.get("jishou") else f"不適用{r1}")
    parts.append("適用刑法第 59 條酌減" if d.get("art59") else "不適用刑法第 59 條")
    return "，".join(parts)


def _opposite_points(case: dict, d: dict) -> list[dict]:
    if case["mode"] == "guilt":
        want = "acquit" if d["verdict"] == "convict" else "convict"
    else:
        # 判得比檢方求刑下限還輕：用加重的理由反問；否則用減輕的理由反問
        pivot = case["sentence"].get("challenge_pivot_months", 96)   # 低於這個刑度就從「從重」的角度反問
        want = "heavier" if int(d["months"]) < pivot else "lighter"
    chosen = set(d.get("evidence") or [])
    pts = [r for r in case["rubric"] if r.get("leans") == want]
    pts.sort(key=lambda r: len(set(r["evidence"]) & chosen))   # 玩家沒選到的證據優先
    return pts


async def challenge(case: dict, d: dict, budget: llm.Budget) -> dict:
    """評議時，審判長針對玩家的判斷提出一個反問（Socratic questioning）。"""
    pts = _opposite_points(case, d)
    if not pts:
        return {"question": "你的理由很完整。有沒有哪一項證據，是你覺得最難下判斷的？", "cites": [], "fallback": True}
    ev_ids = sorted({x for p in pts[:3] for x in p["evidence"]})
    evs = [e for e in case["evidence"] if e["id"] in ev_ids]
    sys = ("你是國民法官法庭的審判長，正在和一位國民法官評議。你的工作不是說服他，而是確認他有沒有考慮過"
           "相反方向的證據。請根據提供的重點與卷證，提出「一個」具體、中立的反問，讓他重新思考。"
           f"被告稱為「{case['defendant']}」，不可說出真實姓名，不可透露真實判決結果。"
           "用台灣繁體中文，一句話，不超過 80 字。"
           '只輸出 JSON：{"question": "你的反問", "cites": ["E1"]}')
    user = (f"國民法官的判斷：{_decision_text(case, d)}\n"
            f"他的理由：{d.get('reason', '')}\n"
            f"他勾選的關鍵證據：{', '.join(d.get('evidence') or []) or '（沒有勾選）'}\n\n"
            "他可能沒有充分考慮的重點：\n" + "\n".join(f"- {p['point']}（{', '.join(p['evidence'])}）" for p in pts[:3])
            + f"\n\n相關卷證：\n{_fmt_evidence(evs)}")
    messages = [{"role": "system", "content": sys}, {"role": "user", "content": user}]
    for _ in range(config.MAX_RETRIES + 1):
        try:
            out = await llm.chat(messages, model=config.JUDGE_MODEL, task="challenge", budget=budget,
                                 temperature=0.5, max_tokens=400, fake_ctx={"points": pts, "case": case})
        except llm.BudgetExceeded:
            raise
        except Exception:  # noqa: BLE001
            continue
        q = str(out.get("question", "")).strip()
        cites = [str(c).upper() for c in out.get("cites") or []]
        problems = check_answer(case, q, cites or ev_ids[:1], set(ev_ids))
        if q and not problems:
            return {"question": q, "cites": [c for c in cites if c in ev_ids], "fallback": False}
        messages = messages + [{"role": "assistant", "content": json.dumps(out, ensure_ascii=False)},
                               {"role": "user", "content": "請修正：" + "；".join(problems or ["問題是空的"])}]
    p = pts[0]
    return {"question": f"你怎麼看這一點：{p['point']}？", "cites": p["evidence"], "fallback": True}


async def feedback(case: dict, d: dict, budget: llm.Budget) -> dict:
    """宣判後的分析：玩家的理由涵蓋了哪些評分重點、理由具不具體，以及 AI 助教講評。"""
    rubric = case["rubric"]
    rid = {r["id"] for r in rubric}
    chosen = set(d.get("evidence") or [])
    # 基準：玩家標記的關鍵證據覆蓋到的重點（不靠 AI，一定算得出來）
    by_evidence = {r["id"] for r in rubric if set(r["evidence"]) & chosen}
    sys = ("你是法律通識課的助教，要分析一位國民法官（學生）的評議理由。\n"
           "1. covered：判斷他的理由文字「實質上討論到」下列哪些重點（只看他寫的理由）。\n"
           "2. specific：理由有多具體。3 = 具體指出兩項以上的證據內容並說明怎麼影響判斷；"
           "2 = 提到一項證據內容，或只概括提到證據；1 = 只有感覺、立場或價值判斷，沒有提到證據。\n"
           "3. reply：他對審判長反問的回應，有沒有真的回答到反問提到的證據或論點。3 = 具體回應了那個證據或論點（不管最後有沒有改判）；"
           "2 = 有回應但只是概括帶過；1 = 沒有回應到（例如只說「我維持原判」）。沒有反問時填 null。\n"
           "4. reply_note：一句話評論他的回應。\n"
           "5. comment：2 到 3 句講評，肯定他想到的地方，點出一個他可以多想的地方。不要說他「答對」或「答錯」，"
           f"量刑或有罪無罪沒有標準答案。被告稱為「{case['defendant']}」。用台灣繁體中文。\n"
           '只輸出 JSON：{"covered": ["K1"], "specific": 2, "reply": 2, "reply_note": "一句話", "comment": "講評"}')
    user = (f"他的判斷：{_decision_text(case, d)}\n他的理由：{d.get('reason', '')}\n"
            + (f"審判長的反問：{d['challenge']}\n他的回應：{d.get('reply', '')}\n" if d.get("challenge") else "")
            + "\n重點清單：\n"
            + "\n".join(f"{r['id']}：{r['point']}" for r in rubric))
    messages = [{"role": "system", "content": sys}, {"role": "user", "content": user}]
    ai_cov, comment, specific, reply_level, reply_note = set(), "", None, None, ""
    for _ in range(2):
        try:
            out = await llm.chat(messages, model=config.JUDGE_MODEL, task="feedback", budget=budget,
                                 temperature=0.2, max_tokens=500,
                                 fake_ctx={"rubric": rubric, "reason": d.get("reason", "")})
        except llm.BudgetExceeded:
            break
        except Exception:  # noqa: BLE001
            continue
        cov = {str(x).upper() for x in out.get("covered") or []}
        comment = str(out.get("comment", "")).strip()
        try:
            sp = int(out.get("specific"))
        except (TypeError, ValueError):
            sp = None
        if cov <= rid and comment and not any(n in comment for n in case.get("forbidden_names", [])):
            ai_cov = cov
            specific = sp if sp in (1, 2, 3) else None
            try:
                rl = int(out.get("reply"))
            except (TypeError, ValueError):
                rl = None
            reply_level = rl if rl in (1, 2, 3) else None
            reply_note = str(out.get("reply_note") or "").strip()
            break
        comment = ""
    covered = ai_cov | by_evidence
    return {"by_reason": sorted(ai_cov), "by_evidence": sorted(by_evidence), "covered": sorted(covered),
            "comment": comment or None,
            "quality": quality(case, d, covered, ai_cov, specific, ai_ok=bool(comment),
                               reply_level=reply_level, reply_note=reply_note)}


SIDES = {"guilt": ("convict", "acquit"), "sentence": ("heavier", "lighter")}
SIDE_TXT = {"convict": "不利被告", "acquit": "有利被告", "heavier": "從重", "lighter": "從輕"}


def quality(case: dict, d: dict, covered: set, by_reason: set, specific: int | None, ai_ok: bool = False,
            reply_level: int | None = None, reply_note: str = "") -> dict:
    """判斷品質評分（評的是「怎麼判」，不是「判得跟法院一不一樣」）。

    - 證據涵蓋（程式計算）：涵蓋的評分重點比例
    - 正反兼顧（程式計算）：理由文字討論到的重點是否同時包含兩個方向。
      只看理由、不看標記：同一項證據可以被拿來支持任一方（例如用自白主張有罪），
      標記了它不代表考慮過反方的論點。AI 分析失敗時才退回用全部涵蓋的重點判斷。
    - 理由具體（AI 判斷；AI 失敗時改用：理由文字涵蓋了幾個重點）
    每項 1～3 顆星。
    """
    rubric = case["rubric"]
    n = len(rubric)
    ratio = len(covered) / n if n else 0
    coverage = 3 if ratio >= 0.6 else 2 if ratio >= 0.3 else 1
    missed = [r for r in rubric if r["id"] not in covered]
    cov_note = f"你的判斷涵蓋了 {len(covered)} / {n} 個重點。"
    if missed:
        cov_note += f"可以再想想：「{missed[0]['point']}」。"

    a, b = SIDES[case["mode"]]
    lean = {r["id"]: r.get("leans") for r in rubric}
    basis = by_reason if ai_ok else covered
    sides = {lean[x] for x in basis}
    if a in sides and b in sides:
        balance, bal_note = 3, f"你同時考慮了{SIDE_TXT[a]}與{SIDE_TXT[b]}的證據。"
    else:
        only = a if a in sides else b if b in sides else None
        other = b if only == a else a
        n_side = sum(1 for x in basis if lean[x] == only) if only else 0
        balance = 2 if n_side >= 2 else 1
        opp = [r for r in rubric if r.get("leans") == other]
        bal_note = (f"你只考慮了{SIDE_TXT[only]}的證據" if only else "你的判斷沒有明確對應到證據") \
            + (f"，沒有回應{SIDE_TXT[other]}的論點，例如「{opp[0]['point']}」。" if opp else "。")

    source = "ai"
    if specific not in (1, 2, 3):
        source = "rule"
        specific = 3 if len(by_reason) >= 2 else 2 if len(by_reason) == 1 else 1
    spec_note = {3: "你的理由具體指出了證據內容，以及它們如何影響你的判斷。",
                 2: "你的理由有提到證據，可以再具體說明它們如何影響你的判斷。",
                 1: "你的理由比較偏向感覺或立場，試著指出是哪些證據讓你這樣判。"}[specific]
    notes = {"coverage": cov_note, "balance": bal_note, "specific": spec_note}
    # 回應審判長的反問：AI 判斷；AI 失敗時，以回應長度與是否提到證據粗略判斷
    reply = None
    if d.get("challenge"):
        r = d.get("reply", "")
        if reply_level in (1, 2, 3):
            reply = reply_level
        else:
            # 回應和反問有沒有對上相同的詞（例如反問談彈道，回應也談彈道）
            two = lambda t: {g for g in cases._bigrams(t) if len(g) == 2}  # noqa: E731
            shared = len(two(r) & two(d["challenge"]))
            reply = 3 if shared >= 2 and len(r) >= 20 else 2 if len(r) >= 15 else 1
        notes["reply"] = reply_note or {3: "你具體回應了審判長提出的證據或論點。",
                                        2: "你有回應審判長，但可以更具體說明那項證據為什麼改變或沒改變你的判斷。",
                                        1: "你沒有真正回應審判長提出的那一點，下次可以先想想它為什麼重要。"}[reply]
    # 玩家看到的是文字回饋（做得好／可以再想想），不顯示分數；數字只用於研究統計
    levels = {"coverage": coverage, "balance": balance, "specific": specific}
    if reply:
        levels["reply"] = reply
    good = [k for k, v in levels.items() if v == 3]
    improve = [k for k, v in levels.items() if v < 3]
    return {"coverage": coverage, "balance": balance, "specific": specific, "reply": reply,
            "specific_source": source, "notes": notes, "good": good, "improve": improve}


def compare(case: dict, d: dict) -> dict:
    """玩家的判決和真實判決比較（純 Python，不用 AI）。"""
    if case["mode"] == "guilt":
        same = d["verdict"] == case["real"]["verdict"]
        return {"same": same}
    real = case["sentence"]["real"]
    diff = int(d["months"]) - int(real["months"])
    return {"same": abs(diff) <= 6, "diff_months": diff, "real_months": real["months"],
            "jishou_same": bool(d.get("jishou")) == real["jishou"], "art59_same": bool(d.get("art59")) == real["art59"]}
