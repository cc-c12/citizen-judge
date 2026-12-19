"""把朋友試玩的紀錄打包進遊戲，讓助教打開時也看得到「大家怎麼判」。

用法（在專案資料夾）：
    python -m scripts.make_seed 下載的檔案.json   # 從遊戲「大家怎麼判」頁下載的 JSON
    python -m scripts.make_seed verdicts.db        # 或直接用雲端硬碟 citizen-judge-data 裡的資料庫

會寫出 app/seed/verdicts.json。伺服器啟動時，如果資料庫是空的（例如 Render 每次喚醒），就會自動匯入。
"""
import json
import sqlite3
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "seed" / "verdicts.json"


def from_db(path: Path) -> dict:
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row

    def rows(table):
        try:
            return [dict(r) for r in c.execute(f"SELECT * FROM {table}")]
        except sqlite3.OperationalError:
            return []
    v = rows("verdicts")
    for r in v:
        for k in ("evidence", "covered", "found"):
            r[k] = json.loads(r.get(k) or "[]")
    return {"verdicts": v, "asks": rows("asks"), "flags": rows("flags"), "topic_cache": rows("topic_cache")}


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    src = Path(sys.argv[1])
    data = from_db(src) if src.suffix == ".db" else json.loads(src.read_text(encoding="utf-8"))
    data.pop("exported", None)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"已寫入 {OUT}：{len(data.get('verdicts', []))} 份判決、{len(data.get('asks', []))} 次提問、"
          f"{len(data.get('topic_cache', []))} 個話題回答")


if __name__ == "__main__":
    main()
