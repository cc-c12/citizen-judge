"""檢查所有案件檔的格式與資料來源。新增或修改案件後執行：

    python -m scripts.check_cases

會列出每個案件：格式是否正確、證據數、各來源等級的比例，以及只有媒體來源的證據（建議補上判決書或官方文件）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cases  # noqa: E402

PRIMARY = ("判決書", "官方文件")


def main() -> int:
    cases.load_all(force=True)
    bad = cases.load_errors()
    for name, errs in bad.items():
        print(f"✗ {name}")
        for e in errs:
            print(f"    - {e}")
    for c in sorted(cases.load_all().values(), key=lambda c: c.get("order", 99)):
        lv = {s["id"]: s["level"] for s in c["sources"]}
        weak = [e["id"] for e in c["evidence"] if not any(lv[s].startswith(PRIMARY) for s in e["src"])]
        n = len(c["evidence"])
        print(f"✓ {c['id']}（{c['card_title']}）：{n} 項證據、{len(c['witnesses'])} 位證人、{len(c['rubric'])} 個評分重點")
        print(f"    有判決書或官方文件佐證的證據：{n - len(weak)}/{n}")
        if weak:
            print(f"    只有媒體或民間來源的證據：{', '.join(weak)}（建議補上一手資料，或在證據內容註明）")
    print(f"\n共 {len(cases.load_all())} 個案件可用，{len(bad)} 個有錯誤。")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
