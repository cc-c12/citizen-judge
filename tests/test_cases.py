"""案件資料：每個案件都要通過格式檢查，且不能在遊戲中洩漏答案。"""
import json

from app import cases, config


def test_all_cases_valid():
    errs = cases.load_errors()
    assert errs == {}, errs
    assert len(cases.load_all()) >= 3


def test_public_view_hides_answer():
    for c in cases.load_all().values():
        pub = json.dumps(cases.public_view(c), ensure_ascii=False)
        for name in c["forbidden_names"]:
            assert name not in pub, (c["id"], name)
        assert "real" not in cases.public_view(c)
        assert "rubric" not in cases.public_view(c)


def test_every_evidence_has_source():
    for c in cases.load_all().values():
        src = {s["id"] for s in c["sources"]}
        for e in c["evidence"]:
            assert e["src"] and set(e["src"]) <= src


def test_validate_catches_errors():
    c = json.loads((config.CASES_DIR / "ktv.json").read_text(encoding="utf-8"))
    c["evidence"][0]["src"] = ["S99"]
    c["rubric"][0]["evidence"] = ["E99"]
    errs = cases.validate(c)
    assert any("S99" in e for e in errs) and any("E99" in e for e in errs)


def test_retrieve_relevant():
    c = cases.get("ktv")
    top = [e["id"] for e in cases.retrieve(c, "被告的自白是怎麼取得的？有沒有被刑求？")]
    assert "E1" in top
    top = [e["id"] for e in cases.retrieve(c, "彈殼掉在哪裡")]
    assert "E5" in top
    assert cases.retrieve(c, "請說明 E8")[0]["id"] == "E8"
    only = [e["id"] for e in cases.retrieve(c, "你看到什麼", only=["E2", "E7"])]
    assert set(only) <= {"E2", "E7"}


GAME_SPOILERS = ["原判決", "原審", "再審", "法院認定", "民事法院", "定讞", "平反"]


def test_game_text_has_no_spoilers():
    """遊戲中看得到的文字（起訴書、證據、證人設定）不能暗示後來的判決。"""
    for c in cases.load_all().values():
        pub = cases.public_view(c)
        text = json.dumps({k: pub[k] for k in ("intro", "indictment", "evidence", "card_teaser")}, ensure_ascii=False)
        text += json.dumps([w["stance"] for w in c["witnesses"]] + [c["prosecutor_stance"], c["defense_stance"]]
                           + [t["text"] for w in c["witnesses"] for t in w.get("testimony", [])]
                           + [i["title"] + i["desc"] + "".join(a["q"] for a in i["ask"]) for i in c.get("issues", [])],
                           ensure_ascii=False)
        for w in GAME_SPOILERS + c["spoiler_words"] + c["forbidden_names"]:
            assert w not in text, (c["id"], w)


def test_retrieve_short_questions():
    c = cases.get("ktv")
    assert cases.retrieve(c, "被告的腿受傷了嗎")[0]["id"] == "E6"
    assert cases.retrieve(c, "有驗到指紋嗎")[0]["id"] == "E10"
    x = cases.get("xizhi")
    assert cases.retrieve(x, "凶器找到了嗎")[0]["id"] == "E6"
    assert cases.retrieve(x, "現場有被告的鞋印嗎")[0]["id"] == "E1"
    s = cases.get("xinbei")
    assert cases.retrieve(s, "她為什麼不接受庇護")[0]["id"] == "E5"
    assert "E8" in [e["id"] for e in cases.retrieve(s, "子女的意見是什麼")][:2]


def test_cases_reload_when_file_changes(tmp_path, monkeypatch):
    """修改案件檔後不用重開伺服器（12/17 試玩時發現改了檔案畫面卻沒更新）。"""
    import os
    import shutil
    import time
    for f in config.CASES_DIR.glob("*.json"):
        shutil.copy(f, tmp_path / f.name)
    monkeypatch.setattr(config, "CASES_DIR", tmp_path)
    cases.load_all(force=True)
    assert cases.get("ktv")["card_charge"] == "殺人罪"
    p = tmp_path / "ktv.json"
    c = json.loads(p.read_text(encoding="utf-8"))
    c["card_charge"] = "測試用罪名"
    p.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    t = time.time() + 5
    os.utime(p, (t, t))
    assert cases.get("ktv")["card_charge"] == "測試用罪名"
    monkeypatch.undo()
    cases.load_all(force=True)
