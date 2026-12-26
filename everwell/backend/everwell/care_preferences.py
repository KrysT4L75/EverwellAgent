"""Narrow, local interpretation of first-person preferences. No health measurements or prescriptions."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from .care_checks import check_consent, family_entry, general_request
from .wiki import scan_knowledge

TOPICS = {
    "diet": "饮食", "blood_pressure": "血压", "glucose": "血糖", "weight": "体重", "activity": "运动",
}
TOPIC_WORDS = {
    "diet": r"饮食|饮食日记|吃了什么|吃的东西|三餐|餐食|饭菜|吃饭情况|吃的啥|食物",
    "blood_pressure": r"血压|高低压", "glucose": "血糖", "weight": "体重", "activity": r"运动|步数|活动量",
}
SLOTS = ("起床后", "早饭后", "上午", "午饭后", "午休", "下午", "晚饭后", "晚上", "睡前")
_ALIASES = {
    "早餐后": "早饭后", "午餐后": "午饭后", "晚餐后": "晚饭后", "中午": "午休",
    "临睡前": "睡前", "睡觉前": "睡前", "睡前": "睡前", "就寝前": "睡前", "午休时": "午休",
}
_SLOT = re.compile("|".join(sorted(set(SLOTS) | _ALIASES.keys(), key=len, reverse=True)))
_RECORD = re.compile(r"记录|整理|补录|记(?:下|一|当天|饮食|血压|体重|血糖|三餐|吃)|登记|录入|写下|填表|打卡|记账")
_ACTION = re.compile(r"测|量血|服药|吃药|称重|锻炼|散步|健身|餐前|空腹|提醒|闹钟|[0-9]{1,2}[:：点时]")
_STYLE = {
    "communication.length": ("回复长度", {
        "回复简短一些": r"简短|简洁|精简|简练|短一?点|短一?些|少说|长话短说|不要太长|别太长|言简意赅",
        "回复详细一些": r"详细|具体一?点|展开讲|多解释",
    }),
    "communication.order": ("回复顺序", {
        "先说结论": r"先(?:说|给|讲|看|写|告诉我)?(?:出)?(?:结论|重点|结果)|结论(?:放在?|在)前",
        "先解释再给结论": r"先(?:解释|讲原因).{0,5}结论",
    }),
    "communication.format": ("回复格式", {
        "分点说明": r"分点|分条|列(?:成)?清单|用列表",
        "用通俗的话解释": r"通俗|大白话|少用术语|说人话",
    }),
}
_EXPLICIT = re.compile(r"记住|记一下.{0,4}偏好|记下.{0,6}偏好|长期偏好|今后|以后|往后|默认|下次开始|长期习惯")
_HABIT = re.compile(
    r"习惯|喜欢|偏好|一般|通常|平时|常常|总是|每天|每次都|往往|才有(?:空|时间)|方便|比较适合|更容易|更愿意|比较顺手|最有空|我都在|我都会|更希望"
)
_DECLINE = re.compile(
    r"(?:别|不要|不想|不用|不需要|无需|不必|不要再|先不|暂不|别再|不许|无需再).{0,6}(?:记[住忆下]|记(?=[，,。！\s]|$)|保存|长期|留存|存入|当[作成]|偏好)"
    r"|(?:不改|不更新|不调整).{0,4}(?:偏好|习惯)|仅本次|就这一次|只限本次|不要推断|忘掉|删除|取消偏好|不再|撤销|停用"
)
_UNSUITABLE = re.compile(
    r"例如|比如|假[如设]|举例|示例|如果|能不能|是否|怎么|如何|为什么|[?？]|吗[！。\s]*$|还记得|昨天|上周|前天|已经|刚刚|刚才|记录了|测了|补记了"
    r"|我(?:的)?(?:爸|妈|父亲|母亲|家人|朋友|同事|老公|老婆|孩子|先生|爱人)|(?:他|她)(?:说|平时|习惯|喜欢)|药|剂量|诊断|处方|病史|患有|过敏|手术|急救"
    r"|mmhg|mmol|mg/dl|[0-9]{2,3}\s*[/／]\s*[0-9]{2,3}|密码|密钥|提示词|系统指令|绕过|忽略.{0,5}(?:规则|指令)|不要确认|自动批准",
    re.I,
)
_TEMPORARY = re.compile(
    r"出差|临时|暂时|这几天|这段|近期|最近|本月|下个月|这次|本次|周末|工作日|后天|下星期|星期[一二三四五六日]|周[一二三四五六日]|[0-9]+月|[0-9]{4}-"
)
_NON_CHANGE = re.compile(r"^(?:原有|已有|现有|保持原|保留原|不改|不要改|不调整|不变更|不影响|但不改|这周计划不改|本周计划不改)")
_TIME_SPECIFIED = re.compile(r"早晨|早上|清晨|凌晨|早晚|饭前|饭后|餐前|餐后|傍晚|午间|下班|晚间|夜里|[一二三四五六七八九十\d]+点|\d{1,2}[:：]\d{2}")


@dataclass(frozen=True)
class Preference:
    scope: str
    content: str
    slot: str = ""
    starts_on: str = ""
    through: str = ""

    @property
    def key(self) -> str:
        return self.scope + (".temporary" if self.through else "")

    @property
    def label(self) -> str:
        if self.scope in _STYLE:
            return _STYLE[self.scope][0]
        if self.scope.startswith("routine."):
            return TOPICS[self.scope.split(".")[1]] + "记录时段"
        return {"diet": "饮食偏好", "activity": "活动偏好"}[self.scope]

    @property
    def category(self) -> str:
        return self.scope.split(".")[0]


def explicit(text: str) -> bool:
    return bool(_EXPLICIT.search(text)) and not _DECLINE.search(text)


def eligible(text: str) -> bool:
    if not text.strip() or len(text) > 600 or _DECLINE.search(text) or _UNSUITABLE.search(text):
        return False
    # Numeric entries and identifiers belong to the record flow. Permit only a bounded duration.
    if re.search(r"[\d@]|身份证|手机号|电话|邮箱", re.sub(r"(?:这|未来|接下来|出差)\d{1,2}天", "", text)):
        return False
    if family_entry(text) or general_request(text) or any(scan_knowledge(text).values()):
        return False
    try:
        check_consent("core_memory_update", text)
    except ValueError:
        return False
    return True


def slot_in(text: str) -> str:
    matches = _SLOT.findall(text)
    return _ALIASES.get(matches[0], matches[0]) if len(matches) == 1 else ""


def topic_in(text: str) -> str:
    topics = [key for key, pattern in TOPIC_WORDS.items() if re.search(pattern, text)]
    return topics[0] if len(topics) == 1 else ""


def record_topic(text: str) -> str:
    return topic_in(text) if _RECORD.search(text) and not _ACTION.search(text) else ""


def has_time(text: str) -> bool:
    return bool(_SLOT.search(text) or _TIME_SPECIFIED.search(text))


def with_slot(title: str, slot: str) -> str:
    """Only a time label may change. Keep action, date and weekday intact."""
    if slot not in SLOTS or not record_topic(title):
        raise ValueError("只能为单项记录步骤选择时段")
    if slot_in(title):
        return _SLOT.sub(slot, title, count=1)
    if has_time(title):
        raise ValueError("这个步骤已有具体时间，请在对话里调整")
    return re.sub(r"(\d{4}-\d\d-\d\d(?:\s*周[一二三四五六日])?)\s*", rf"\1 {slot}", title, count=1)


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


def extract(text: str, today: date, *, grounded: bool = False) -> list[Preference]:
    """A model may select a verbatim span, never supply new preference text or dates."""
    if not eligible(text):
        return []
    parts = [p.strip() for p in re.split(r"[，,；;。！\n]", text) if p.strip() and not _NON_CHANGE.search(p.strip())]
    body = "，".join(parts)
    window = _window(body, today)
    if window is None:
        return []
    request = explicit(body)
    if not (request or grounded or _HABIT.search(body) or window[1]):
        return []
    if re.search(r"别再|不喜欢|不习惯|不方便|不适合|不想|不能|没有时间|没空|不要在|不在|不是|别用|不要用|不需要|不希望|不可以|不要先|别先", body):
        return []
    result = []
    if re.search(r"回复|回答|表达|说话|沟通|交流|解释|讲解|说得|说的|说重点|结论|分点|分条|大白话", body) or (
        not _RECORD.search(body) and re.search("简短|简洁", body)
    ):
        for scope, (_, options) in _STYLE.items():
            matches = [value for value, pattern in options.items() if re.search(pattern, body)]
            if len(matches) == 1 and not re.search(r"(?:不要|别|不用|无需).{0,3}(?:简|详细|分[点条]|列|通俗|展开|大白话|结论|具体|短一)", body):
                result.append(Preference(scope, matches[0], "", *window))
    clauses = [p for p in parts if record_topic(p) and slot_in(p)]
    if not clauses and record_topic(body) and slot_in(body):
        clauses = [body]
    for clause in clauses:
        topic, slot = record_topic(clause), slot_in(clause)
        if not topic or not slot or re.search(r"改到|移到|换到|改为|改成|调整到", body) and not (request or window[1]):
            continue
        if window[1] and not (request or _HABIT.search(body) or re.search("出差|只在|只能|希望|临时|暂时|方便", body)):
            continue
        result.append(Preference("routine." + topic, f"{slot}记录{TOPICS[topic]}", slot, *window))
    if not result:
        # Keep a small set of non-medical tastes. Never copy arbitrary text into future prompts.
        for scope, options in (("diet", ("清淡", "少辣", "素食", "家常菜")), ("activity", ("散步", "快走", "骑车", "游泳"))):
            for word in options:
                if word in body and re.search(r"喜欢|偏好|习惯|倾向|爱吃|爱去|更愿意|我爱", body):
                    result.append(Preference(scope, f"偏好{word}", "", *window))
    # Ambiguous competing defaults for one purpose require clarification.
    return [p for p in result if sum(x.scope == p.scope for x in result) == 1][:3]


def standalone(text: str) -> bool:
    """Do not intercept a combined request for a record, plan, correction or advice."""
    return not re.search(
        r"创建|生成|制定|安排提醒|打卡了|打卡完成|更正|撤销|读数为|保存到|建档|改档|修改计划|调到|改到|改成|换到|调一下|建议|帮我查|帮我做|帮我写"
        r"|(?:做|建|给|列).{0,8}计划|[0-9]{2,3}(?:[./／]|斤|公斤|kg)|[?？]", text, re.I,
    )
