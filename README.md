# 國民法官模擬器：如果是你，你會怎麼判？

你被抽中擔任國民法官。閱讀起訴要旨和證據，向 AI 扮演的證人、被告提問，聽檢察官與辯護人的說明，做出判決。宣判後揭曉台灣真實案件的判決結果、案件始末，以及你錯過的關鍵證詞。

- 線上遊戲：https://citizen-judge.onrender.com （第一次開啟約需 1 分鐘喚醒）
- Colab：[在 Colab 開啟](https://colab.research.google.com/github/cc-c12/citizen-judge/blob/main/%E5%9C%8B%E6%B0%91%E6%B3%95%E5%AE%98%E6%A8%A1%E6%93%AC%E5%99%A8_Colab.ipynb)，「執行階段 → 全部執行」

## 收錄案件

| 案件 | 玩家要判斷 | 主要來源 |
|---|---|---|
| 長期受暴的妻子殺夫案（2022） | 量刑 | 新北地院 112 年度國審重訴字第 2 號判決 |
| KTV 槍戰員警殉職案（2002） | 有罪或無罪 | 臺中高分檢再審聲請書、監察院調查報告 |
| 汐止夫婦命案（1991） | 有罪或無罪 | 最高法院 100 年度台上字第 1837 號判決 |
| 失蹤男友廠房命案（2019） | 有罪或無罪 | 臺中高分院 113 年度國審上訴字第 4 號判決 |
| 八旬妹妹殺害臥床胞姊案（2026） | 量刑 | 臺南地院新聞稿、聯合報等 |

新增案件不用改程式碼，見 [docs/如何新增案件.md](docs/如何新增案件.md)。

## 怎麼防止 AI 亂講

1. 證人只拿到自己的證詞清單；檢察官、辯護人用 TF-IDF 找出相關卷證
2. AI 用第一人稱回答，輸出 JSON 與引用的證據編號
3. 程式檢查：編號是否存在、有沒有真實姓名或洩漏結果的詞
4. 另一個模型（gpt-oss-20b）查核：有沒有證詞清單以外的事實、否認紀錄、順著錯誤前提
5. 不通過就重答（最多 2 次），仍失敗就改成直接指出卷證；玩家也可以按「回報」

## 使用的模型與技術

- 法庭角色：Groq 上的 `openai/gpt-oss-120b`；事實查核與備用：`openai/gpt-oss-20b`
- AISuite、FastAPI、SQLite、原生 JavaScript
- 開發時使用 Claude（Anthropic）協作，過程見 [docs/AI協作紀錄.md](docs/AI協作紀錄.md)、[docs/修改紀錄.md](docs/修改紀錄.md)、[docs/討論與反思.md](docs/討論與反思.md)

## 專案結構

| 檔案 | 內容 |
|---|---|
| `app/cases/*.json` | 案件資料（每項證據、每句證詞都標註來源） |
| `app/cases.py` | 讀取與檢查案件、隱藏答案的公開版本、證據檢索（TF-IDF） |
| `app/court.py` | AI 角色、規則檢查、事實查核、審判長反問、宣判後回饋 |
| `app/llm.py` | 呼叫 Groq；速率限制重試、備用模型、每場與每日上限 |
| `app/main.py` | FastAPI 後端 |
| `app/stats.py`、`app/db.py` | 判決統計、話題回答快取、玩家回報（SQLite） |
| `static/` | 前端（單頁） |
| `scripts/` | 案件檢查、壓力測試、打包試玩紀錄、產生 Colab 筆記本 |
| `tests/` | 自動測試（假 AI） |

## 本機執行

Windows：雙擊 `開始.cmd`。第一次會打開記事本請你填 Groq 金鑰。

其他系統：

```bash
pip install -r requirements.txt
cp .env.example .env        # 填入 GROQ_API_KEY
uvicorn app.main:app --port 7860
```

`FAKE_LLM=1` 可以不呼叫 Groq，用假回覆跑完整流程。

## 測試

```bash
python -m pytest -q              # 自動測試
python -m scripts.check_cases    # 檢查案件格式與來源
python -m scripts.stress_test    # 用真的 AI 跑壓力測試（會用掉額度）
```

## 部署到 Render

1. 把專案放上 GitHub（`.env` 不要上傳）
2. Render → New → Blueprint → 選這個專案，會依 `render.yaml` 建立網站
3. 在 Render 填入 `GROQ_API_KEY`

免費方案閒置 15 分鐘會休眠，資料也會清空；`app/seed/verdicts.json` 會在每次啟動時載回試玩紀錄。打包方式：`python -m scripts.make_seed 下載的檔案.json`。

## 聲明

本作品為教育用途，案件內容整理自公開判決書、官方文件與新聞報導，並經簡化，不構成法律意見。
