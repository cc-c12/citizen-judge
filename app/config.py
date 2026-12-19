"""全域設定：模型、遊戲參數、檔案位置。調整數字或換模型時只要改這裡（或 .env）。"""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # 測試環境沒有 python-dotenv 也能跑
    def load_dotenv(*_a, **_k):
        return False

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "verdicts.db"
CASES_DIR = Path(os.getenv("CASES_DIR", ROOT / "app" / "cases"))

# FAKE_LLM=1：不呼叫 Groq，用假回覆跑完整流程（測試用）
FAKE_LLM = os.getenv("FAKE_LLM", "0") == "1"

# ---- 模型 ----------------------------------------------------------------
# 法庭角色（檢察官、辯護人、證人、審判長）：中文穩定、JSON 可靠的模型
ROLE_MODEL = os.getenv("ROLE_MODEL", "groq:openai/gpt-oss-120b")
# 評議分析：同上
JUDGE_MODEL = os.getenv("JUDGE_MODEL", ROLE_MODEL)
# 主要模型出錯（下架、改名、撞到速率上限）時改用這個
FALLBACK_MODEL = os.getenv("FALLBACK_MODEL", "groq:openai/gpt-oss-20b")
# 第三順位：前兩個模型的免費額度都用完時才會用到（Groq 每個模型的額度分開計算）
FALLBACK_MODEL2 = os.getenv("FALLBACK_MODEL2", "groq:qwen/qwen3.8-27b")
FALLBACK_CHAIN = [m for m in (FALLBACK_MODEL, FALLBACK_MODEL2) if m]

# 證人回答的事實查核：額度和主模型分開，用較小、較快的模型
VERIFY_MODEL = os.getenv("VERIFY_MODEL", "groq:openai/gpt-oss-20b")
VERIFY_WITNESS = os.getenv("VERIFY_WITNESS", "1") == "1"

# ---- 遊戲參數 --------------------------------------------------------------
MAX_QUESTIONS = int(os.getenv("MAX_QUESTIONS", "6"))         # 每場最多提問幾題
MAX_LLM_CALLS_PER_GAME = int(os.getenv("MAX_LLM_CALLS", "60"))  # 每場 LLM 呼叫上限（剎車）
DAILY_LLM_LIMIT = int(os.getenv("DAILY_LLM_LIMIT", "1500"))     # 全站每天上限，0 = 不限制
MAX_RETRIES = 2              # AI 回答沒通過檢查時最多重答幾次
RETRIEVE_K = 6               # 每次提問交給 AI 全文的證據數（另外會給全部證據的目錄）
QUESTION_MAX_CHARS = 200
REASON_MIN_CHARS = 10
REASON_MAX_CHARS = 600
