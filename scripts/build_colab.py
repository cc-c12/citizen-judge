"""產生 Colab 筆記本：把整個專案的程式碼放進筆記本，在 Colab 上執行就能開出一個公開的遊戲網址。

    python -m scripts.build_colab

產出 `國民法官模擬器_Colab.ipynb`。改了程式或案件之後重新執行一次，再上傳到 Google 雲端硬碟。
筆記本不含任何金鑰：執行時從 Colab 的 Secrets 讀取，沒有的話會請使用者輸入，或使用假 AI 模式。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "國民法官模擬器_Colab.ipynb"

FILES = [
    "requirements.txt",
    "app/__init__.py", "app/config.py", "app/llm.py", "app/fake.py", "app/cases.py", "app/court.py",
    "app/db.py", "app/stats.py", "app/main.py",
    "static/index.html", "static/style.css", "static/app.js",
]
FILES += sorted(str(p.relative_to(ROOT)).replace("\\", "/") for p in (ROOT / "app" / "cases").glob("*.json"))
SEED = ROOT / "app" / "seed" / "verdicts.json"
if SEED.exists():
    FILES.append("app/seed/verdicts.json")


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str, hidden: bool = False) -> dict:
    meta = {"cellView": "form"} if hidden else {}
    return {"cell_type": "code", "metadata": meta, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


def build() -> dict:
    cells = [md("""
# ⚖️ 國民法官模擬器：如果是你，你會怎麼判？

你被抽中擔任國民法官。閱讀起訴要旨和證據，向 AI 扮演的證人、被告提問，聽檢察官與辯護人的說明，做出判決。
宣判後揭曉台灣真實案件的判決結果、後續發展，以及你的理由涵蓋了哪些重點。

## 怎麼開始

1. 上方選單 **執行階段 → 全部執行**（Runtime → Run all）
2. 第一格會讀取 Groq 金鑰：
   - 在左側 🔑「Secrets」存有名為 `GROQ_API_KEY` 或 `Groq` 的金鑰，就會自動使用（第一次會詢問是否允許存取）
   - 沒有的話會跳出輸入框，貼上金鑰；**沒有金鑰直接按 Enter**，會用「假 AI 模式」執行（流程完整，但 AI 的回答是固定內容）
3. 等最後出現 **遊戲網址**（約 1 分鐘），點開就能玩，也可以把網址傳給朋友
4. 這個筆記本保持執行時網址都有效；關閉或中斷連線後網址就會失效，下次重新執行會得到新網址

> 本作品為教育用途，案件內容整理自公開判決書、官方文件與新聞報導，並經簡化，不構成法律意見。
"""),
             md("## 1. 設定"),
             code('''
#@title 讀取金鑰與設定 { display-mode: "form" }
#@markdown 勾選後，遊戲紀錄會存到你的 Google 雲端硬碟（`citizen-judge-data` 資料夾），下次執行還在。
SAVE_TO_DRIVE = False  #@param {type:"boolean"}

import os, getpass

key = ""
try:
    from google.colab import userdata
    for name in ("GROQ_API_KEY", "Groq", "GROQ"):
        try:
            key = (userdata.get(name) or "").strip()
        except Exception:
            key = ""
        if key:
            print(f"已從 Colab Secrets 讀取金鑰（{name}）")
            break
except ImportError:
    pass
if not key:
    key = getpass.getpass("請貼上 Groq API 金鑰（沒有的話直接按 Enter，使用假 AI 模式）：").strip()

os.environ["GROQ_API_KEY"] = key
os.environ["FAKE_LLM"] = "0" if key else "1"
print("使用真的 AI（Groq）" if key else "使用假 AI 模式")
''', hidden=True),
             md("## 2. 寫入程式碼\n\n以下每一格各寫入專案的一個檔案，可以展開閱讀。"),
             code('''
import os
os.makedirs("/content/citizen-judge/app/cases", exist_ok=True)
os.makedirs("/content/citizen-judge/app/seed", exist_ok=True)
os.makedirs("/content/citizen-judge/static", exist_ok=True)
%cd /content/citizen-judge
''')]
    for f in FILES:
        text = (ROOT / f).read_text(encoding="utf-8")
        cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                      "source": f"%%writefile {f}\n{text}".splitlines(keepends=True)})
    cells += [
        md("## 3. 安裝套件"),
        code("!pip install -q fastapi uvicorn python-dotenv \"aisuite[groq]\""),
        md("## 4. 啟動遊戲伺服器"),
        code('''
import os, sys, subprocess, time, urllib.request

DATA_DIR = "/content/citizen-judge/data"
if SAVE_TO_DRIVE:
    try:
        from google.colab import drive
        drive.mount("/content/drive")
        DATA_DIR = "/content/drive/MyDrive/citizen-judge-data"
    except Exception as e:
        print("無法連接 Google 雲端硬碟，紀錄改存在這次的執行環境：", e)
os.makedirs(DATA_DIR, exist_ok=True)
os.environ["DATA_DIR"] = DATA_DIR
print("遊戲紀錄存放位置：", DATA_DIR)

try:
    server.terminate()
except NameError:
    pass
server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "7860"],
                          cwd="/content/citizen-judge", env=os.environ.copy(),
                          stdout=open("/content/server.log", "w"), stderr=subprocess.STDOUT)
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:7860/api/cases", timeout=2)
        print("伺服器啟動完成")
        break
    except Exception:
        time.sleep(1)
else:
    print("伺服器啟動失敗，以下是紀錄：")
    print(open("/content/server.log", encoding="utf-8").read()[-3000:])
'''),
        md("## 5. 產生公開網址\n\n使用 Cloudflare 免費的 Quick Tunnel，不需要帳號。"),
        code('''
import os, re, subprocess, time
from IPython.display import HTML, display

if not os.path.exists("/content/cloudflared"):
    subprocess.run(["wget", "-q", "-O", "/content/cloudflared",
                    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"], check=True)
    os.chmod("/content/cloudflared", 0o755)

try:
    tunnel.terminate()
except NameError:
    pass
tunnel = subprocess.Popen(["/content/cloudflared", "tunnel", "--url", "http://127.0.0.1:7860", "--no-autoupdate"],
                          stdout=open("/content/tunnel.log", "w"), stderr=subprocess.STDOUT)
url = None
for _ in range(60):
    m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", open("/content/tunnel.log").read())
    if m:
        url = m.group(0)
        break
    time.sleep(1)

if url:
    time.sleep(3)  # 網址剛建立時需要幾秒才連得上
    display(HTML(f\'\'\'<div style="font-size:20px;padding:16px;border:2px solid #1c2b4a;border-radius:12px">
      ⚖️ 遊戲網址：<a href="{url}" target="_blank">{url}</a><br>
      <span style="font-size:14px">點開就能玩，也可以把網址傳給朋友。這個筆記本保持執行時網址都有效。</span></div>\'\'\'))
else:
    print("產生網址失敗，以下是紀錄：")
    print(open("/content/tunnel.log").read()[-3000:])
'''),
        md("## 6. （選用）查看使用情況、下載紀錄\n\n執行下面這格可以看到目前的判決數與 AI 使用量；下一格可以下載全部紀錄（JSON）。"),
        code('''
import json, urllib.request
s = json.load(urllib.request.urlopen("http://127.0.0.1:7860/api/stats"))
print(f"判決總數：{s['total']}　今天 AI 呼叫：{s['usage']['calls']} / {s['usage']['limit']}")
for c in s["cases"]:
    print(f"- {c['title']}：{c['n']} 份判決")
'''),
        code('''
import urllib.request
from google.colab import files
urllib.request.urlretrieve("http://127.0.0.1:7860/api/export", "/content/citizen-judge-export.json")
files.download("/content/citizen-judge-export.json")
'''),
    ]
    return {"cells": cells, "metadata": {"colab": {"provenance": [], "name": "國民法官模擬器"},
                                         "kernelspec": {"name": "python3", "display_name": "Python 3"},
                                         "language_info": {"name": "python"}},
            "nbformat": 4, "nbformat_minor": 0}


if __name__ == "__main__":
    nb = build()
    OUT.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已產生 {OUT.name}（{len(nb['cells'])} 格，{OUT.stat().st_size // 1024} KB）")
