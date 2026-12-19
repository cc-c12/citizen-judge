"""案件資料：讀取、格式檢查、公開版本、證據檢索（RAG 的 R）。

新增案件只要在 app/cases/ 放一個 JSON 檔，格式見 docs/如何新增案件.md。
程式啟動時會自動讀取並檢查格式，有錯誤的案件會被略過並印出原因。
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from pathlib import Path

from . import config

log = logging.getLogger("cases")

MODES = {"guilt", "sentence"}
SOURCE_LEVELS_HINT = ("判決書", "官方文件", "主流媒體", "民間團體")
REQUIRED = ["id", "mode", "card_title", "card_year", "card_charge", "card_teaser", "title_full",
            "defendant", "intro", "indictment", "sources", "evidence", "witnesses",
            "prosecutor_stance", "defense_stance", "rubric", "real"]
EVIDENCE_REQUIRED = ["id", "kind", "title", "content", "prosecution", "defense", "src"]


def validate(case: dict) -> list[str]:
    """回傳格式問題清單；空清單代表通過。"""
    errs: list[str] = []
    for k in REQUIRED:
        if k not in case:
            errs.append(f"缺少欄位 {k}")
    if errs:
        return errs
    if not re.fullmatch(r"[a-z0-9_-]+", case["id"]):
        errs.append("id 只能用小寫英文、數字、底線或減號")
    if case["mode"] not in MODES:
        errs.append(f"mode 必須是 {sorted(MODES)} 之一")

    src_ids = set()
    for s in case["sources"]:
        for k in ("id", "level", "title", "url"):
            if not s.get(k):
                errs.append(f"來源 {s.get('id', '?')} 缺少 {k}")
        if s.get("url") and not str(s["url"]).startswith(("http://", "https://")):
            errs.append(f"來源 {s.get('id')} 的網址格式不對")
        src_ids.add(s.get("id"))
    if not case["sources"]:
        errs.append("至少要有一個來源")

    ev_ids = []
    for e in case["evidence"]:
        for k in EVIDENCE_REQUIRED:
            if k not in e or e[k] in ("", None):
                errs.append(f"證據 {e.get('id', '?')} 缺少 {k}")
        ev_ids.append(e.get("id"))
        for s in e.get("src", []):
            if s not in src_ids:
                errs.append(f"證據 {e.get('id')} 引用了不存在的來源 {s}")
        if not e.get("src"):
            errs.append(f"證據 {e.get('id')} 沒有標出處（每項證據都要有來源）")
    if len(ev_ids) != len(set(ev_ids)):
        errs.append("證據編號重複")
    ev_set = set(ev_ids)
    if len(ev_set) < 3:
        errs.append("證據至少要 3 項")

    for w in case["witnesses"]:
        for k in ("id", "name", "about", "evidence", "stance"):
            if k not in w:
                errs.append(f"證人 {w.get('id', '?')} 缺少 {k}")
        for x in w.get("evidence", []):
            if x not in ev_set:
                errs.append(f"證人 {w.get('id')} 引用了不存在的證據 {x}")

    wit_ids = {w.get("id") for w in case["witnesses"]}
    for w in case["witnesses"]:
        for i, t in enumerate(w.get("testimony", []), 1):
            if t.get("ev") not in ev_set:
                errs.append(f"證人 {w.get('id')} 第 {i} 條證詞連到不存在的證據 {t.get('ev')}")
            if t.get("src") not in src_ids:
                errs.append(f"證人 {w.get('id')} 第 {i} 條證詞引用了不存在的來源 {t.get('src')}")
            if not t.get("text"):
                errs.append(f"證人 {w.get('id')} 第 {i} 條證詞是空的")
            if t.get("key") and not t.get("why"):
                errs.append(f"證人 {w.get('id')} 第 {i} 條證詞標成關鍵（key），但沒寫為什麼重要（why）")
            if t.get("type", "paraphrase") not in ("quote", "paraphrase"):
                errs.append(f"證人 {w.get('id')} 第 {i} 條證詞的 type 只能是 quote（原話）或 paraphrase（依記載改寫）")
    for i, part in enumerate(case.get("real", {}).get("story", []), 1):
        if not part.get("title") or not part.get("text"):
            errs.append(f"案件始末第 {i} 段缺少 title 或 text")
        for x in part.get("src", []):
            if x not in src_ids:
                errs.append(f"案件始末第 {i} 段引用了不存在的來源 {x}")
        if not part.get("src"):
            errs.append(f"案件始末第 {i} 段沒有標出來源（src）")
    targets = {"prosecutor", "defense"} | wit_ids
    for iss in case.get("issues", []):
        for k in ("id", "title", "desc", "ask"):
            if not iss.get(k):
                errs.append(f"爭點 {iss.get('id', '?')} 缺少 {k}")
        for x in iss.get("evidence", []):
            if x not in ev_set:
                errs.append(f"爭點 {iss.get('id')} 引用了不存在的證據 {x}")
        for a in iss.get("ask", []):
            if a.get("target") not in targets:
                errs.append(f"爭點 {iss.get('id')} 的建議問題指定了不存在的對象 {a.get('target')}")
            if not a.get("q"):
                errs.append(f"爭點 {iss.get('id')} 有空白的建議問題")

    rub_ids = []
    for r in case["rubric"]:
        rub_ids.append(r.get("id"))
        for x in r.get("evidence", []):
            if x not in ev_set:
                errs.append(f"評分重點 {r.get('id')} 引用了不存在的證據 {x}")
        if not r.get("point"):
            errs.append(f"評分重點 {r.get('id')} 缺少 point")
    if len(rub_ids) != len(set(rub_ids)):
        errs.append("評分重點編號重複")

    real = case["real"]
    for k in ("verdict", "headline", "summary", "timeline", "lessons", "perspectives"):
        if k not in real:
            errs.append(f"real 缺少 {k}")
    if case["mode"] == "guilt" and real.get("verdict") not in ("convict", "acquit"):
        errs.append("有罪無罪案件的 real.verdict 必須是 convict 或 acquit")
    if case["mode"] == "sentence":
        s = case.get("sentence")
        if not s:
            errs.append("量刑案件需要 sentence 欄位")
        else:
            for k in ("base_min_months", "jishou_min_months", "art59_min_months", "max_months", "real"):
                if k not in s:
                    errs.append(f"sentence 缺少 {k}")
    for p in real.get("perspectives", []):
        if p.get("src") and p["src"] not in src_ids:
            errs.append(f"觀點「{p.get('who')}」引用了不存在的來源 {p['src']}")
    return errs


_CASES: dict[str, dict] = {}
_ERRORS: dict[str, list[str]] = {}
_SIGNATURE: tuple = ()
_LAW: list[dict] | None = None


def _signature() -> tuple:
    """案件資料夾裡每個 JSON 檔的名稱與修改時間。檔案有變動時，簽章就會不同。"""
    try:
        return tuple(sorted((f.name, f.stat().st_mtime_ns) for f in Path(config.CASES_DIR).glob("*.json")))
    except OSError:
        return ()


def load_all(force: bool = False) -> dict[str, dict]:
    """讀取所有案件。案件檔案被修改、新增或刪除時會自動重新讀取，不需要重開伺服器。"""
    global _SIGNATURE, _LAW
    sig = _signature()
    if _CASES and not force and sig == _SIGNATURE:
        return _CASES
    _SIGNATURE = sig
    _LAW = None          # 法律說明也一起重新讀取
    _CASES.clear()
    _ERRORS.clear()
    for f in sorted(Path(config.CASES_DIR).glob("*.json")):
        if f.name.startswith("_"):   # _template.json 等範本不載入
            continue
        try:
            case = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            _ERRORS[f.name] = [f"JSON 格式錯誤：{e}"]
            continue
        errs = validate(case)
        if errs:
            _ERRORS[f.name] = errs
            log.warning("略過案件 %s：%s", f.name, "；".join(errs))
            continue
        _CASES[case["id"]] = case
    return _CASES


def load_errors() -> dict[str, list[str]]:
    load_all()
    return dict(_ERRORS)


def get(case_id: str) -> dict | None:
    return load_all().get(case_id)


def list_cards() -> list[dict]:
    out = []
    for c in sorted(load_all().values(), key=lambda c: (c.get("order", 99), c["id"])):
        card = {k: c[k] for k in ("id", "mode", "card_title", "card_year", "card_charge", "card_teaser")}
        # 預估遊玩時間：案件檔可以自己填 minutes，沒填就依證據與爭點數量估算
        card["minutes"] = c.get("minutes") or 5 * round((6 + len(c["evidence"]) * 0.6 + len(c.get("issues", [])) * 1.5) / 5)
        out.append(card)
    return out


def public_view(case: dict) -> dict:
    """遊戲進行中給前端的資料：拿掉真實判決、評分重點、真實姓名清單。"""
    hidden = {"real", "rubric", "forbidden_names", "spoiler_words", "title_full",
              "prosecutor_stance", "defense_stance"}
    out = {k: v for k, v in case.items() if k not in hidden}
    # 證人：只公開「他知道哪些話題」（不含證詞內容），讓玩家知道可以往哪裡問
    out["witnesses"] = [{**{k: w[k] for k in ("id", "name", "about")},
                         "topics": list(dict.fromkeys(t["topic"] for t in w.get("testimony", []) if t.get("topic")))}
                        for w in case["witnesses"]]
    # 來源只露出等級，標題（常含真實姓名）宣判後才公開
    out["sources"] = [{"id": s["id"], "level": s["level"]} for s in case["sources"]]
    if case["mode"] == "sentence":
        s = dict(case["sentence"])
        s.pop("real", None)
        out["sentence"] = s
    out["law"] = law()
    return out


def reveal_view(case: dict) -> dict:
    return {"title_full": case["title_full"], "real": case["real"], "rubric": case["rubric"],
            "sources": case["sources"], "sentence": case.get("sentence")}


# ---------------------------------------------------------------- 證據檢索
# 太常見、沒有鑑別力的單字
_STOP = set("的了是在有和與也就都而及或被他她它們我你這那個一不人嗎呢吧啊請說明什麼怎為會要可以")


def _bigrams(text: str) -> list[str]:
    """中文字元雙字組＋單字（單字對短問題很重要，例如「腿」）。"""
    t = re.sub(r"[^\w]", "", text.lower())
    grams = [t[i:i + 2] for i in range(len(t) - 1)]
    grams += [ch for ch in t if ch not in _STOP and not ch.isdigit()]
    return grams or ([t] if t else [])


def _doc(e: dict) -> str:
    return " ".join(str(e.get(k, "")) for k in ("title", "title", "kind", "content", "prosecution", "defense"))


def retrieve(case: dict, query: str, k: int = config.RETRIEVE_K, only: list[str] | None = None,
             pool: list[dict] | None = None) -> list[dict]:
    """用中文字元雙字組（bigram）做 TF-IDF 檢索，找出和問題最相關的證據。

    案卷不大，所以不需要向量資料庫；這樣做也讓檢索結果可以解釋（看得出是哪些詞對上了）。
    問題裡直接提到證據編號（例如 E3）時，那項證據一定會被選進來。
    """
    pool = [e for e in (pool if pool is not None else case["evidence"]) if not only or e["id"] in only]
    if not pool:
        return []
    docs = [Counter(_bigrams(_doc(e))) for e in pool]
    df = Counter()
    for d in docs:
        df.update(d.keys())
    n = len(docs)
    q = Counter(_bigrams(query))
    mentioned = set(re.findall(r"[EL]\d+", query.upper()))
    scored = []
    for e, d in zip(pool, docs):
        s = sum(qc * d[g] * math.log(1 + n / df[g]) for g, qc in q.items() if g in d)
        s = s / math.sqrt(1 + sum(d.values()))
        if e["id"] in mentioned:
            s += 100
        scored.append((s, e))
    scored.sort(key=lambda x: -x[0])
    top = [e for s, e in scored[:k] if s > 0]
    return top or [e for _, e in scored[: min(k, 3)]]


def split_question(q: str) -> list[str]:
    """把一個問題拆成幾個子問題（玩家常常一次問好幾件事）。"""
    parts = re.split(r"[？?。！!；;\n]+|(?<=嗎)\s*|(?<=呢)\s*|\s{1,}", q)
    return [p for p in (x.strip() for x in parts) if len(p) >= 4]


def retrieve_multi(case: dict, question: str, k: int = 6, only: list[str] | None = None,
                   pool: list[dict] | None = None, per_part: int = 2) -> list[dict]:
    """整題檢索＋每個子問題各取前幾名，合併去重，最多 k 項。"""
    picked: list[dict] = []
    seen = set()

    def add(items):
        for e in items:
            if e["id"] not in seen and len(picked) < k:
                seen.add(e["id"])
                picked.append(e)

    parts = split_question(question)
    add(retrieve(case, question, k=3, only=only, pool=pool))
    for p in parts:
        add(retrieve(case, p, k=per_part, only=only, pool=pool))
    add(retrieve(case, question, k=k, only=only, pool=pool))
    return picked


# ---------------------------------------------------------------- 共用法律說明
def law() -> list[dict]:
    """app/cases/_law.json：所有案件共用的法條白話說明（L 編號）。"""
    global _LAW
    load_all()
    if _LAW is None:
        f = Path(config.CASES_DIR) / "_law.json"
        try:
            _LAW = json.loads(f.read_text(encoding="utf-8"))["law"]
        except Exception as e:  # noqa: BLE001
            log.warning("讀不到法律說明 %s：%s", f, e)
            _LAW = []
    return _LAW


_GENERIC2 = {"可以", "什麼", "為什", "麼不", "不能", "是不", "不是", "這個", "那個", "因為", "所以", "如果", "還能",
             "的話", "一下", "請問", "被告", "法官", "應該", "就是", "沒有", "有沒"}


def retrieve_law(question: str, k: int = 2) -> list[dict]:
    """找出和問題有關的法律說明。至少要對上一個有意義的詞，避免硬塞不相關的法條。"""
    items = law()
    if not items:
        return []
    two = lambda t: {g for g in _bigrams(t) if len(g) == 2} - _GENERIC2  # noqa: E731
    q = two(question)
    scored = retrieve({"evidence": items}, question, k=len(items), pool=items)
    return [e for e in scored if q & two(_doc(e))][:k]
