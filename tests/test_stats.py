from app import config, db, stats


def test_stats_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.save({"id": "t1", "case_id": "ktv", "mode": "guilt", "initial_verdict": "convict", "initial_months": None,
             "verdict": "acquit", "months": None, "jishou": 0, "art59": 0, "changed": 1, "reason": "x",
             "evidence": ["E1"], "covered": ["K1"], "questions": 2, "same_as_real": 1, "llm_calls": 5})
    db.save({"id": "t2", "case_id": "xinbei", "mode": "sentence", "initial_verdict": "sentence", "initial_months": 90,
             "verdict": "sentence", "months": 86, "jishou": 1, "art59": 0, "changed": 1, "reason": "x",
             "evidence": ["E4"], "covered": [], "questions": 0, "same_as_real": 1, "llm_calls": 2})
    s = stats.case_stats("ktv")
    assert s["n"] == 1 and s["final"] == {"acquit": 1} and s["flips"] == {"convict→acquit": 1}
    s = stats.case_stats("xinbei")
    assert s["avg_months"] == 86 and s["histogram"] == [("7–8 年", 1)]
    assert stats.dashboard()["total"] == 2


def test_import_seed(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "s.db")
    row = {"id": "x1", "ts": 1.0, "case_id": "ktv", "mode": "guilt", "initial_verdict": "convict", "initial_months": None,
           "verdict": "acquit", "months": None, "jishou": 0, "art59": 0, "changed": 1, "reason": "r",
           "evidence": ["E1"], "covered": [], "questions": 1, "same_as_real": 1, "llm_calls": 3}
    ask = {"ts": 1.0, "session": "x1", "case_id": "ktv", "target": "defense", "question": "q", "answer": "a",
           "cites": "[]", "retrieved": "[]", "attempts": 1, "fallback": 0, "not_in_file": 0}
    f = tmp_path / "seed.json"
    f.write_text(json.dumps({"verdicts": [row], "asks": [ask]}), encoding="utf-8")
    assert db.import_seed(f) == 1
    assert db.import_seed(f) == 0            # 已經有資料就不重複匯入
    assert len(db.asks()) == 1 and db.rows()[0]["evidence"] == ["E1"]
