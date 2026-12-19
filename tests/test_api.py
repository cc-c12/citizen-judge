"""整個流程：開庭 → 詰問 → 評議 → 宣判 → 統計（直接呼叫 API 函式，假 AI）。

測試環境沒有安裝 FastAPI 時，用一個極小的替身讓 main.py 可以被匯入。
"""
import asyncio
import sys
import types

import pytest

try:
    import fastapi  # noqa: F401
except ImportError:
    class HTTPException(Exception):
        def __init__(self, status_code, detail=None):
            super().__init__(detail)
            self.status_code, self.detail = status_code, detail

    class FastAPI:
        def __init__(self, **kw): ...
        def mount(self, *a, **k): ...
        def _deco(self, *a, **k): return lambda f: f
        get = post = _deco

    class _Resp:
        def __init__(self, content=None, *a, **k): self.content = content

    fa = types.ModuleType("fastapi"); fa.FastAPI, fa.HTTPException = FastAPI, HTTPException
    resp = types.ModuleType("fastapi.responses"); resp.FileResponse = resp.JSONResponse = _Resp
    st = types.ModuleType("fastapi.staticfiles"); st.StaticFiles = _Resp
    sys.modules.update({"fastapi": fa, "fastapi.responses": resp, "fastapi.staticfiles": st})

from app import main  # noqa: E402

HTTPException = sys.modules["fastapi"].HTTPException


def run(c):
    return asyncio.run(c)


def test_full_guilt_case():
    assert len(main.list_cases()["cases"]) >= 3
    sid = main.start(main.StartIn(case_id="ktv"))["session_id"]
    r = run(main.ask(main.AskIn(session_id=sid, target="defense", question="自白是怎麼取得的？")))
    assert r["answer"] and r["remaining"] == main.config.MAX_QUESTIONS - 1
    with pytest.raises(HTTPException):
        run(main.ask(main.AskIn(session_id=sid, target="nobody", question="?")))
    r = run(main.ask(main.AskIn(session_id=sid, target="W4", question="妳後來為什麼改口？")))
    assert "後來改口" in r["surfaced_topics"]
    r = run(main.ask(main.AskIn(session_id=sid, target="W4", question="請說明「包廂座位」的情況。", topic="包廂座位")))
    assert "包廂座位" in r["surfaced_topics"] and r["retrieved"] == ["E6"]
    with pytest.raises(HTTPException):                            # 不存在的話題
        run(main.ask(main.AskIn(session_id=sid, target="W4", question="?", topic="不存在")))
    assert main.flag(main.FlagIn(session_id=sid, index=1))["ok"]
    assert main.flag(main.FlagIn(session_id=sid, index=1))["ok"]  # 重複回報只記一次
    assert len([f for f in main.db.flags() if f["session"] == sid]) == 1
    with pytest.raises(HTTPException):
        main.flag(main.FlagIn(session_id=sid, index=99))
    d = dict(session_id=sid, verdict="convict", reason="被告自白兩次，證人也看到他拿槍。", evidence=["E1", "E2", "E99"])
    ch = run(main.deliberate(main.DecisionIn(**d)))
    assert ch["question"]
    d["verdict"] = "acquit"
    with pytest.raises(HTTPException):                            # 沒回應審判長的反問不能宣判
        run(main.final(main.DecisionIn(**d)))
    d["reply"] = "鑑定顯示子彈來自羅的方向，自白又和鑑定不符，所以我改判無罪。"
    out = run(main.final(main.DecisionIn(**d)))
    q = out["feedback"]["quality"]
    assert q["reply"] in (1, 2, 3) and "reply" in q["notes"] and "total" not in q
    assert out["changed"] and out["compare"]["same"]
    assert out["decision"]["evidence"] == ["E1", "E2"]          # 不存在的編號被濾掉
    assert out["reveal"]["title_full"].startswith("鄭性澤")
    assert out["stats"]["n"] >= 1
    assert "W4-2" in out["found"] and all(k["key"] != "W4-2" for k in out["missed"])
    assert out["keys_total"] == len(out["found"]) + len(out["missed"])
    assert any(k["key"] == "W4-2" and k["rate"] > 0 for k in out["stats"]["key_found"])
    with pytest.raises(HTTPException):                            # 不能宣判兩次
        run(main.final(main.DecisionIn(**d)))


def test_question_limit():
    sid = main.start(main.StartIn(case_id="xizhi"))["session_id"]
    for _ in range(main.config.MAX_QUESTIONS):
        run(main.ask(main.AskIn(session_id=sid, target="prosecutor", question="證據是什麼")))
    with pytest.raises(HTTPException):
        run(main.ask(main.AskIn(session_id=sid, target="prosecutor", question="再一題")))


def test_sentence_case_bounds():
    sid = main.start(main.StartIn(case_id="xinbei"))["session_id"]
    bad = main.DecisionIn(session_id=sid, months=40, jishou=True, art59=False, reason="自首但手段兇殘，判輕一點")
    with pytest.raises(HTTPException):
        run(main.deliberate(bad))
    ok = main.DecisionIn(session_id=sid, months=86, jishou=True, art59=False, reason="自首減刑，但不符合情堪憫恕",
                         reply="我考慮過家暴紀錄，但她當時沒有立即危險。")
    run(main.deliberate(ok))
    out = run(main.final(ok))
    assert out["compare"]["same"] and out["compare"]["diff_months"] == 0 and not out["changed"]
    assert main.min_months(main.cases.get("xinbei")["sentence"], True, True) == 30


def test_unknown_session():
    with pytest.raises(HTTPException):
        run(main.ask(main.AskIn(session_id="nope", target="defense", question="hi")))


def test_elderly_sentence_case():
    sid = main.start(main.StartIn(case_id="tainan"))["session_id"]
    pv = main.get_case("tainan")
    assert pv["sentence"]["reduce1"]["name"].startswith("年滿 80 歲")
    assert "real" not in pv["sentence"]
    bad = main.DecisionIn(session_id=sid, months=40, jishou=True, art59=False, reason="照顧壓力大，但手段兇殘。")
    with pytest.raises(HTTPException):                    # 只有一個減輕事由時最低 5 年
        run(main.deliberate(bad))
    ok = main.DecisionIn(session_id=sid, months=40, jishou=True, art59=True, reason="照顧壓力大，家屬也原諒她。",
                         reply="手段雖然兇殘，但缺乏資源、家屬原諒，我仍認為可以再減輕。")
    run(main.deliberate(ok))
    out = run(main.final(ok))
    assert out["compare"]["diff_months"] == -8
    assert out["reveal"]["real"]["story"]


def test_topic_answer_cached(monkeypatch):
    calls = {"n": 0}
    orig = main.court.ask

    async def counting(*a, **k):
        calls["n"] += 1
        return await orig(*a, **k)

    monkeypatch.setattr(main.court, "ask", counting)
    q = dict(target="W1", question="請說明「評估結果」的情況。", topic="評估結果")
    s1 = main.start(main.StartIn(case_id="tainan"))["session_id"]
    r1 = run(main.ask(main.AskIn(session_id=s1, **q)))
    s2 = main.start(main.StartIn(case_id="tainan"))["session_id"]
    r2 = run(main.ask(main.AskIn(session_id=s2, **q)))
    assert calls["n"] == 1 and r2.get("cached") and r2["answer"] == r1["answer"]
    assert "評估結果" in r2["surfaced_topics"]
    main.flag(main.FlagIn(session_id=s2, index=0))             # 有人回報 → 下一個人重新生成
    s3 = main.start(main.StartIn(case_id="tainan"))["session_id"]
    r3 = run(main.ask(main.AskIn(session_id=s3, **q)))
    assert calls["n"] == 2 and not r3.get("cached")


def test_seed_roundtrip(tmp_path):
    import json, subprocess, sys
    exp = main.export_all()
    body = json.loads(exp.body) if hasattr(exp, "body") else exp.content
    assert "topic_cache" in body
    f = tmp_path / "e.json"; f.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    from scripts import make_seed
    make_seed.OUT = tmp_path / "seed.json"
    sys.argv = ["x", str(f)]; make_seed.main()
    assert json.loads(make_seed.OUT.read_text(encoding="utf-8"))["verdicts"]
