"""Scope, date and evidence checks shared by both long-term memory consumers."""
from __future__ import annotations

import re
from datetime import date, timedelta

from .wiki import scan_knowledge

_TEMPORARY = re.compile(
    r"出差|临时|暂时|这几天|这段|近期|最近|本月|下个月|这次|本次|周末|工作日|后天|下星期|星期[一二三四五六日]|周[一二三四五六日]|[0-9]+月|[0-9]{4}-"
)


def _window(text: str, today: date) -> tuple[str, str] | None:
    # Inclusive local calendar dates. An ambiguous deadline never becomes a permanent rule.
    if re.search(r"(?:下周|本周|这周)[一二三四五六日天末]|星期[一二三四五六日天]|直到|截至|到下周", text):
        return None
    if len(re.findall(r"明天|今天|下周|本周|这周|(?:这|未来|接下来|出差)(?:[一二两三四五六七八九十]|\d{1,2})天", text)) > 1:
        return None
    start = today
    n = re.search(r"(?:这|未来|接下来|出差)([一二两三四五六七八九十]|\d{1,2})天", text)
    if n:
        raw = n[1].replace("两", "二")
        count = int(raw) if raw.isdigit() else "零一二三四五六七八九十".index(raw)
        if not 1 <= count <= 31:
            return None
        end = start + timedelta(days=count - 1)
    elif "下周" in text:
        start += timedelta(days=7 - today.weekday())
        end = start + timedelta(days=6)
    elif re.search("这周|本周|这个星期", text):
        end = today + timedelta(days=6 - today.weekday())
    elif "明天" in text:
        start += timedelta(days=1)
        end = start
    elif "今天" in text:
        end = start
    elif _TEMPORARY.search(text) or re.search(r".{1,3}天(?:内|出差)|期间|这星期|这几周", text):
        return None
    else:
        return "", ""
    return start.isoformat(), end.isoformat()


# A single slot cannot encode a condition. Let the shared note path retain
# these words rather than applying a night-shift preference on every date.
_CONDITIONAL = re.compile(
    r"如果|假如|除非|要是|碰到|碰上|遇到|遇上|当我|的时候|的日子|才会|仅限|夜班|白班|轮班|值班|加班"
    r"|(?:复诊|就诊|看病|看医生|开会|值勤|下雨|休息|聚餐|出门|上班|下班)(?:前|时|后|那天)|仅在|仅当|每当|只要|只在.{0,12}(?:才|就|需要|喜欢|习惯)"
    r"|在家时|在外时|出差时|出差的日子|每次出差|每逢出差|放假|假期|休息日|工作日|周末|每周|每逢|星期|周[一二三四五六日天]"
    r"|\b(?:if|unless|whenever|except|on weekends|only when|when)\b|限定|例外|其余|其他时候|仅当|只有.{1,30}(?:时|才|能|可)"
    r"|只在.{1,15}(?:日子|时候)|(?:孩子|宝宝|娃).{0,8}睡", re.I,
)


def declines_memory(text: str) -> bool:
    return bool(re.search(
        r"(?:别|请勿|不要|不用|不必|无需|不想|不希望|不允许|不需要).{0,5}(?:记住|记下|记忆|保存|留存|记到|写进记忆)"
        r"|别记|不要记|不用记|只读不写|忘掉|不要推断|仅本次|只限本次|forget this|do not remember|don['’]t remember",
        text, re.I,
    ))


def conditional(text: str) -> bool:
    return bool(_CONDITIONAL.search(text))


def note_window(text: str, today: date) -> tuple[str, str] | None:
    """Specific finite windows are shared with structured preferences.
    A repeated weekday is a condition in a note, not a calendar expiry.
    """
    if re.search(r"这次|本次|仅今天|下星期|下个星期|下周[一二三四五六日天末]|(?:本周|这周)[一二三四五六日天末]", text):
        return None
    if conditional(text):
        text = re.sub(r"(?:每次|每逢)出差|出差(?:时|的日子)", "", text)
        text = re.sub(r"(?:每)?(?:周末|工作日|星期[一二三四五六日天]|周[一二三四五六日天])", "", text)
    return _window(text, today)


def in_window(meta: dict, day: str) -> bool:
    return ((not meta.get("starts_on") or meta["starts_on"] <= day)
            and (not meta.get("through") or day <= meta["through"]))


def source_text(text: str, quote: object) -> str:
    """Keep the original context of a selected span, including qualifiers before or after it."""
    if not isinstance(quote, str) or len(quote.strip()) < 4 or quote not in text:
        return ""
    if len(text) > 600:
        # Avoid arbitrarily cutting a longer statement or importing entire chat transcripts.
        sentences = re.split(r"(?<=[。！？\n])", text)
        matches = [s for s in sentences if quote in s]
        if len(matches) != 1 or conditional(text):
            return ""
        text = matches[0].strip()
    if not text or len(text) > 600 or any(scan_knowledge(text).values()):
        return ""
    return text


def note_text(text: str) -> str:
    return re.sub(r"^(?:请|帮我|麻烦你)?记住[，,：: ]*", "", text.strip()).strip().rstrip("。")


def normalized(text: str) -> str:
    return re.sub(r"[\s，。！？、,;；!]+", "", note_text(text).casefold())
