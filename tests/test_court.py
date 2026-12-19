"""AI 角色與護欄（假 AI）。"""
import asyncio

from app import cases, court, llm


def run(coro):
    return asyncio.run(coro)


def test_check_answer_rules():
    c = cases.get("ktv")
    allowed = {"E1", "E2"}
    assert court.check_answer(c, "依 E1，被告兩度自白。", ["E1"], allowed) == []
    assert any("不存在" in p for p in court.check_answer(c, "依 E99。", ["E99"], allowed))
    assert any("沒有提供" in p for p in court.check_answer(c, "依 E5。", ["E5"], allowed))
    assert any("真實姓名" in p for p in court.check_answer(c, "鄭性澤說了", ["E1"], allowed))
    assert any("後續" in p for p in court.check_answer(c, "後來再審改判", ["E1"], allowed))
    assert any("沒有引用" in p for p in court.check_answer(c, "我覺得他有罪", [], allowed))
    assert court.check_answer(c, "卷內沒有相關資料。", [], allowed) == []


def test_ask_each_role():
    for c in cases.load_all().values():
        b = llm.Budget(limit=100)
        for target in ["prosecutor", "defense"] + [w["id"] for w in c["witnesses"]]:
            r = run(court.ask(c, target, "請說明最重要的證據", [], b))
            assert r["answer"] and not r["fallback"]
            assert set(r["cites"]) <= set(r["retrieved"])


def test_witness_only_sees_own_evidence():
    c = cases.get("xizhi")
    w = c["witnesses"][0]
    r = run(court.ask(c, w["id"], "被告自白的內容是什麼", [], llm.Budget(limit=10)))
    assert set(r["retrieved"]) <= set(w["evidence"])


def test_bad_ai_answer_is_retried_then_falls_back(monkeypatch):
    c = cases.get("ktv")
    calls = []

    async def bad_chat(messages, **kw):
        calls.append(messages)
        return {"answer": "鄭性澤後來再審無罪", "cites": ["E99"]}

    monkeypatch.setattr(llm, "chat", bad_chat)
    r = run(court.ask(c, "defense", "自白可信嗎", [], llm.Budget(limit=10)))
    assert r["fallback"] and "鄭性澤" not in r["answer"]
    assert len(calls) == 3                       # 第一次 + 重答 2 次
    assert "沒有通過檢查" in calls[-1][-1]["content"]


def test_challenge_and_feedback():
    c = cases.get("ktv")
    d = {"verdict": "convict", "reason": "被告自白兩次，證人也說他拿槍。", "evidence": ["E1", "E2"]}
    ch = run(court.challenge(c, d, llm.Budget(limit=10)))
    assert ch["question"]
    fb = run(court.feedback(c, d, llm.Budget(limit=10)))
    assert set(fb["covered"]) <= {r["id"] for r in c["rubric"]}
    assert "K7" in fb["by_evidence"]
    assert court.compare(c, d) == {"same": False}


def test_sentence_compare():
    c = cases.get("xinbei")
    cmp_ = court.compare(c, {"months": 86, "jishou": True, "art59": False})
    assert cmp_["same"] and cmp_["diff_months"] == 0
    assert court._opposite_points(c, {"months": 60})[0]["leans"] == "heavier"
    assert court._opposite_points(c, {"months": 120})[0]["leans"] == "lighter"


def test_multi_part_question_finds_all_parts():
    """12/17 試玩發現的 bug：問題同時問精神鑑定與安眠藥，E10 被漏掉。"""
    c = cases.get("xinbei")
    q = "如果精神鑑定沒問題但確實有家暴歷史 這部分一樣要以精神狀態沒問題來判刑嗎 之前有嘗試下安眠藥這個可以當作壓力過大的一部分嗎"
    ids = [e["id"] for e in cases.retrieve_multi(c, q)]
    assert {"E9", "E4", "E10"} <= set(ids), ids


def test_law_lookup():
    assert [x["id"] for x in cases.retrieve_law("自首可以減刑嗎")][0] == "L8"
    assert "L9" in [x["id"] for x in cases.retrieve_law("精神鑑定沒問題的話還能減刑嗎")]
    assert cases.retrieve_law("今天天氣如何") == []


def test_lawyer_can_cite_law_and_catalog():
    c = cases.get("xinbei")
    assert court.check_answer(c, "依 L8，自首得減輕其刑。", ["L8"], {"L8"}) == []
    r = run(court.ask(c, "defense", "她以前下過安眠藥嗎", [], llm.Budget(limit=10)))
    assert "E10" in r["retrieved"]


def test_witness_must_speak_in_first_person():
    c = cases.get("xinbei")
    assert any("第一人稱" in p for p in court.check_answer(c, "根據卷證E4顯示她被家暴。", ["E4"], {"E4"}, witness=True))
    assert court.check_answer(c, "我去訪視的時候，她很快就拒絕了庇護。", ["E5"], {"E5"}, witness=True) == []
    assert court.check_answer(c, "這件事我不清楚。", [], {"E5"}, witness=True) == []


def test_inline_ids_next_to_chinese_are_detected():
    c = cases.get("ktv")
    assert any("不存在" in p for p in court.check_answer(c, "依E99顯示", ["E1"], {"E1"}))


def test_every_issue_question_gets_an_answer():
    for c in cases.load_all().values():
        assert c.get("issues"), c["id"]
        for iss in c["issues"]:
            for a in iss["ask"]:
                r = run(court.ask(c, a["target"], a["q"], [], llm.Budget(limit=10)))
                assert not r["fallback"], (c["id"], a)


def test_witness_gets_all_own_material():
    c = cases.get("xinbei")
    r = run(court.ask(c, "W4", "妳當時有想過其他離開的方法嗎？", [], llm.Budget(limit=10)))
    assert {"E2", "E3", "E4", "E5", "E6", "E10"} <= set(r["retrieved"])


def test_daily_limit(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "FAKE_LLM", False)
    monkeypatch.setattr(config, "DAILY_LLM_LIMIT", 2)
    monkeypatch.setattr(llm, "_call_sync", lambda *a, **k: ('{"answer": "ok", "cites": []}', None))
    llm._DAILY.update(day=llm._today(), calls=0)
    for _ in range(2):
        run(llm.chat([{"role": "user", "content": "x"}], model="m", task="t"))
    import pytest
    with pytest.raises(llm.BudgetExceeded):
        run(llm.chat([{"role": "user", "content": "x"}], model="m", task="t"))
    llm._DAILY.update(calls=0)


def test_quality_scoring():
    c = cases.get("ktv")
    # 只考慮有罪方向
    q = court.quality(c, {"verdict": "convict"}, {"K7"}, {"K7"}, None)
    assert q["balance"] == 1 and q["coverage"] == 1 and q["specific"] == 2 and q["specific_source"] == "rule"
    assert "有利被告" in q["notes"]["balance"]
    # 兩邊都有、涵蓋多數重點
    q = court.quality(c, {"verdict": "acquit"}, {"K1", "K2", "K3", "K7", "K5"}, {"K1", "K2"}, 3)
    assert (q["coverage"], q["balance"], q["specific"]) == (3, 3, 3)
    assert q["good"] == ["coverage", "balance", "specific"] and q["improve"] == [] and q["reply"] is None
    # 量刑案件用 lighter/heavier
    s = cases.get("xinbei")
    q = court.quality(s, {"months": 86}, {"K1", "K4"}, set(), 1)
    assert q["balance"] == 3 and q["specific"] == 1


def test_balance_uses_reason_not_marks():
    """標記了有利被告的證據，但理由只主張有罪：正反兼顧不能給滿分。"""
    c = cases.get("ktv")
    q = court.quality(c, {"verdict": "convict"}, {"K1", "K2", "K7"}, {"K7"}, 2, ai_ok=True)
    assert q["balance"] == 1
    q = court.quality(c, {"verdict": "convict"}, {"K1", "K7"}, {"K1", "K7"}, 2, ai_ok=True)
    assert q["balance"] == 3



def test_reply_quality_fallback():
    c = cases.get("ktv")
    d = {"verdict": "convict", "challenge": "彈道指向羅○○，你怎麼解釋？", "reply": "我維持原判"}
    q = court.quality(c, d, {"K7"}, {"K7"}, 2, ai_ok=True)
    assert q["reply"] == 1 and "reply" in q["improve"]
    d["reply"] = "傷口與彈道鑑定雖然指向羅，但被告兩次自白，我仍然認為他有開槍。"
    assert court.quality(c, d, {"K7"}, {"K7"}, 2, ai_ok=True)["reply"] == 3


def test_surfaced_and_key_lines():
    from app import cases, court
    for c in cases.load_all().values():
        keys = court.key_lines(c)
        assert keys, c["id"] + " 沒有關鍵證詞"
        for k in keys:
            assert k["why"] and k["topic"]
        # 原句（或只改了一點的句子）要能被認出來；無關的回答不能
        w = c["witnesses"][0]
        t0 = w["testimony"][0]["text"]
        assert 0 in court.surfaced(c, w["id"], "嗯，" + t0[:-2])
        assert court.surfaced(c, w["id"], "這部分我沒辦法確定。") == []


def test_public_view_topics_without_testimony():
    from app import cases
    for c in cases.load_all().values():
        pv = cases.public_view(c)
        for w in pv["witnesses"]:
            assert w["topics"]
            assert "testimony" not in w
        blob = str(pv["witnesses"])
        for w in c["witnesses"]:
            for t in w["testimony"]:
                if t.get("why"):
                    assert t["why"] not in blob


def test_witness_cannot_say_juannei():
    from app import cases, court
    c = cases.load_all()["xizhi"]
    probs = court.check_answer(c, "我在樓下把風，樓上的事卷內沒有相關資料。", ["E3"], {"E3"}, witness=True)
    assert any("卷內" in p for p in probs)
    assert court.check_answer(c, "我在樓下把風，樓上留下什麼痕跡，這部分我沒辦法確定。", [], {"E3"}, witness=True) == []


def test_verify_witness_blocks_and_retries(monkeypatch):
    import asyncio
    from app import cases, court, llm
    c = cases.load_all()["shengang"]
    calls = {"verify": 0, "ask": 0}

    async def fake_chat(messages, *, model, task, budget=None, **kw):
        budget and budget.take(task)
        calls[task] = calls.get(task, 0) + 1
        if task == "verify":
            return {"ok": calls["verify"] > 1, "problems": ["「手機在我這裡」不在證詞裡"]}
        return {"answer": "4 月 2 日我跟朋友出國去印尼。", "cites": ["E8"]}

    monkeypatch.setattr(llm, "chat", fake_chat)
    r = asyncio.run(court.ask(c, "W1", "妳為什麼出國？", [], llm.Budget(limit=20)))
    assert not r["fallback"] and calls["verify"] == 2 and calls["ask"] == 2
    assert "事實查核" in r["drafts"][0]["problems"][0]


def test_witness_answer_cleanup_and_phrases():
    from app import cases, court
    c = cases.load_all()["ktv"]
    assert court.strip_inline_ids("我右手驗出火藥殘跡。（E7）我坐在中間（E6、E2）。") == "我右手驗出火藥殘跡。我坐在中間。"
    # 用「無法確定」也算說不知道，不必引用編號
    assert court.check_answer(c, "我腿被打中，對他有沒有罪我無法確定。", [], {"E2"}, witness=True) == []
    # 「我的證詞裡沒有提到」很出戲，要重答
    probs = court.check_answer(c, "這部分我沒辦法確定，我的證詞裡沒有提到他喝酒。", [], {"E2"}, witness=True)
    assert any("證詞" in p for p in probs)


def test_quota_exhausted_switches_model_immediately(monkeypatch):
    import asyncio, time
    from app import llm, config
    monkeypatch.setattr(config, "FAKE_LLM", False)
    monkeypatch.setattr(llm, "_BAD_MODELS", {})
    monkeypatch.setattr(config, "DAILY_LLM_LIMIT", 0)
    tried = []

    def fake_call(model, messages, temperature, json_mode, max_tokens):
        tried.append(model)
        if model != config.FALLBACK_CHAIN[-1]:
            raise RuntimeError("Error code: 429 - Rate limit reached ... tokens per day (TPD): Limit 200000. Please try again in 7m12s.")
        return '{"answer": "ok", "cites": []}', None

    monkeypatch.setattr(llm, "_call_sync", fake_call)
    t0 = time.time()
    out = asyncio.run(llm.chat([{"role": "user", "content": "hi"}], model=config.ROLE_MODEL, task="ask"))
    assert out["answer"] == "ok" and time.time() - t0 < 2
    assert tried == [config.ROLE_MODEL, *config.FALLBACK_CHAIN]
    # 用完額度的模型暫停約一小時，下一次直接從還有額度的模型開始
    tried.clear()
    asyncio.run(llm.chat([{"role": "user", "content": "hi"}], model=config.ROLE_MODEL, task="ask"))
    assert tried[0] == config.FALLBACK_CHAIN[-1]


def test_quota_gone_detection():
    from app import llm
    assert llm._quota_gone(RuntimeError("429 Rate limit reached for tokens per day (TPD). Please try again in 7m12s"))
    assert not llm._quota_gone(RuntimeError("429 Rate limit reached for tokens per minute (TPM). Please try again in 2.5s"))
