"""LLM 呼叫層：所有對 Groq 的呼叫都經過這裡。

- 用課堂教的 AISuite 呼叫 Groq
- 自動處理速率限制（429）：等待後重試
- 每場遊戲有呼叫次數上限（講義 10：loop 也要剎車）
- FAKE_LLM=1 時改用 fake.py 的假回覆，讓整個遊戲不花額度也能測試
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field

from . import config

log = logging.getLogger("llm")

_client = None


def _get_client():
    global _client
    if _client is None:
        import aisuite as ai  # 延後載入，測試時不需要

        _client = ai.Client()
    return _client


class BudgetExceeded(RuntimeError):
    pass


# 出錯的模型（下架、改名、撞到速率上限）暫時停用，改用備用模型
_BAD_MODELS: dict[str, float] = {}
BAD_MODEL_COOLDOWN = 600  # 秒


def _candidates(model: str) -> list[str]:
    """這次呼叫依序要試的模型：指定的模型，再來是備用清單；暫停中的排到最後。"""
    chain = list(dict.fromkeys([model] + config.FALLBACK_CHAIN))
    now = time.time()
    ok = [m for m in chain if _BAD_MODELS.get(m, 0) <= now]
    return ok + [m for m in chain if m not in ok]


def _pick_model(model: str) -> str:
    return _candidates(model)[0]


# 全站每天的呼叫上限：遊戲放上網路後，避免額度被用光（台灣時間每天 0 點歸零）
_DAILY = {"day": "", "calls": 0}


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 8 * 3600))


def daily_usage() -> dict:
    if _DAILY["day"] != _today():
        _DAILY.update(day=_today(), calls=0)
    return {"day": _DAILY["day"], "calls": _DAILY["calls"], "limit": config.DAILY_LLM_LIMIT}


def _take_daily():
    daily_usage()
    if config.DAILY_LLM_LIMIT and _DAILY["calls"] >= config.DAILY_LLM_LIMIT:
        raise BudgetExceeded("今天的 AI 使用量已達上限，請明天再來")
    _DAILY["calls"] += 1


@dataclass
class Budget:
    """一場遊戲的呼叫額度與統計。"""

    limit: int = config.MAX_LLM_CALLS_PER_GAME
    calls: int = 0
    by_task: dict = field(default_factory=dict)
    tokens: int = 0
    errors: int = 0

    def take(self, task: str):
        if self.calls >= self.limit:
            raise BudgetExceeded(f"本場 LLM 呼叫已達上限 {self.limit} 次")
        self.calls += 1
        self.by_task[task] = self.by_task.get(task, 0) + 1


def _model_extras(model: str) -> dict:
    """不同模型需要的額外參數：讓推理模型少想一點、不要輸出思考過程。"""
    if "gpt-oss" in model:
        return {"reasoning_effort": "low"}
    if "qwen3" in model:
        return {"reasoning_effort": "none"}
    return {}


_RETRY_RE = re.compile(r"try again in ([\d.]+)(ms|s)", re.I)


def _wait_seconds(err: Exception, attempt: int) -> float:
    m = _RETRY_RE.search(str(err))
    if m:
        v = float(m.group(1))
        return min(30.0, (v / 1000 if m.group(2).lower() == "ms" else v) + 0.5)
    return min(30.0, 2 ** attempt)


def _is_rate_limit(err: Exception) -> bool:
    s = str(err).lower()
    return "429" in s or "rate limit" in s or "rate_limit" in s


def _quota_gone(err: Exception) -> bool:
    """每日額度用完（或要等很久）：不要原地等，直接換下一個模型。"""
    s = str(err).lower()
    if "per day" in s or "tokens per day" in s or "requests per day" in s or "(tpd)" in s or "(rpd)" in s:
        return True
    if re.search(r"try again in \d+h|try again in \d+m\d", s):   # 要等幾分鐘以上
        return True
    m = _RETRY_RE.search(str(err))
    if m:
        v = float(m.group(1)) / (1000 if m.group(2).lower() == "ms" else 1)
        return v > 20
    return False


def _call_sync(model, messages, temperature, json_mode, max_tokens):
    client = _get_client()
    kwargs = dict(model=model, messages=messages, temperature=temperature,
                  max_tokens=max_tokens, **_model_extras(model))
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    for attempt in range(6):
        try:
            resp = client.chat.completions.create(**kwargs)
            return resp.choices[0].message.content or "", getattr(resp, "usage", None)
        except Exception as e:  # noqa: BLE001 — 供應商的例外類型不一，統一處理
            if _is_rate_limit(e) and attempt < 5 and not _quota_gone(e):
                w = _wait_seconds(e, attempt)
                log.warning("rate limited on %s, waiting %.1fs", model, w)
                time.sleep(w)
                continue
            msg = str(e).lower()
            # 有些模型不支援 JSON mode 或推理參數：拿掉再試一次
            if "response_format" in kwargs and ("json" in msg or "response_format" in msg):
                kwargs.pop("response_format")
                continue
            if "reasoning" in msg and "reasoning_effort" in kwargs:
                kwargs.pop("reasoning_effort")
                continue
            raise


def parse_json(text: str) -> dict:
    """從模型輸出裡挖出 JSON 物件（模型偶爾會多寫字或包在 ```json 裡）。"""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:  # noqa: BLE001
            pass
    raise ValueError(f"模型沒有回傳合法的 JSON：{text[:200]}")


async def chat(
    messages: list[dict],
    *,
    model: str,
    task: str,
    budget: Budget | None = None,
    temperature: float = 0.8,
    json_mode: bool = True,
    max_tokens: int = 700,
    fake_ctx: dict | None = None,
) -> dict | str:
    """呼叫一次 LLM。json_mode=True 時回傳 dict（解析失敗會重問一次）。"""
    if budget:
        budget.take(task)
    if config.FAKE_LLM:
        from . import fake

        await asyncio.sleep(0)
        out = fake.respond(task, messages, fake_ctx or {})
        return out if json_mode else str(out)
    _take_daily()

    candidates = _candidates(model)
    for attempt in range(2):
        text = usage = None
        last = None
        for m in candidates:
            try:
                text, usage = await asyncio.to_thread(
                    _call_sync, m, messages, temperature, json_mode, max_tokens)
                candidates = [m] + [x for x in candidates if x != m]   # 解析失敗重問時先用成功的模型
                break
            except Exception as e:  # noqa: BLE001
                last = e
                cool = 3600 if _quota_gone(e) else BAD_MODEL_COOLDOWN
                log.warning("model %s failed (%s: %s); pausing it for %ds",
                            m, type(e).__name__, str(e)[:200], cool)
                _BAD_MODELS[m] = time.time() + cool
        if text is None:
            raise last
        if budget and usage is not None:
            budget.tokens += getattr(usage, "total_tokens", 0) or 0
        if not json_mode:
            return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        try:
            return parse_json(text)
        except ValueError:
            if budget:
                budget.errors += 1
            if attempt == 0:
                messages = messages + [
                    {"role": "assistant", "content": text[:500]},
                    {"role": "user", "content": "請只輸出一個合法的 JSON 物件，不要有其他文字。"},
                ]
                continue
            raise
    raise RuntimeError("unreachable")
