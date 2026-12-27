"""Checks at the boundary between a proposed answer, recorded tool results and patient consent."""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from .care_reports import FIGURES_ONLY, REVIEW, STATES, VISIT

# A missing action never authorizes a write. Ask the model to look again, at most once.
_CLAIM = re.compile(
    r"已(?:经)?[^。！？\n]{0,30}(?:记[录下好入]|标[注记为]|存[入好档]|保存|录入|建档|补记|更[正新]|改[为到成好]|完成|跳过|提交|安排|设置|创建|记住|添加|打卡)"
    r"|(?:记录好|记录|记好|记下|存好|保存好|改好|标好|跳过|录入|补上|添加好|安排好|提交|保存|更正|记住)了"
)
_REPEAT = re.compile(r"(?:无[需须]|不再|不用|不会|避免|没有).{0,6}重复|和刚才.{0,5}一样|已[经]?.{0,8}记[录过]过")
_READING = re.compile(r"血压|血糖|血脂|胆固醇|甘油三酯|脂蛋白|糖化|心率|体重|[lh]dl|mmol|mg/dl|mmhg|\d{2,3}[/／]\d{2,3}", re.I)
_KNOWLEDGE = re.compile(
    r"血压|血脂|血糖|脂蛋白|甘油三酯|糖尿病|胆固醇|低钠盐|限盐|糖化|疾病|降压|降脂|降糖|药|胰岛素|他汀|治好|保健品|"
    r"肾病|痛风|三高|[lh]dl|袖带|低血糖|心率|运动禁忌|血管|药物|能治|适合吃|饮食禁忌|测量方法|指南|医学|血糖仪", re.I,
)
_ASK = re.compile(
    r"怎[样么]|能[不否]|可以|能.{0,12}吗|吗|该不该|是否|需要|多少|为什么|如何|同一|讲究|注意|什么|"
    r"根据|依据|原理|意思|解释|区别|禁忌|能吃|危险|风险|科普|建议|正常[吗么？?]|[?？]"
)
_MEDS = re.compile(r"(?:停|减|加|换|漏|调|多|少).{0,8}(?:药|剂量|胰岛素|他汀)|(?:药|胰岛素|他汀).{0,10}(?:能否|停|加量|减量|几[粒片]|吃多少|漏服)")
_WRITE = re.compile(r"请记录|请帮忙记录|记下|记入|帮我记|帮我录|记一下|记录一下|补记|改[成为好]|更正|录入|保存|加入档案|打卡|计入")
_NO_WRITE = re.compile(
    r"(?:不要|别|不必|无需|不用|不需要)(?:帮我|给我|再)?(?:保存|记录[这数读]|录入|写入|入库|改动|更改|修改|执行)|仅(?:供参考|作举例)"
    r"|(?:不要|别|暂不|先不|不必|不用|不想|无需)(?:再|帮我|给我)?(?:记(?:下来|录|下|入)?|登记|打卡|补记)(?:了|哦)?(?=$|[，。！、,!.\s])"
    r"|只[查读]不[写改]"
)
# Extra negative forms found in the offline measurement experiments. A non-match grants no permission.
_DECLINE_LOG = re.compile(
    r"(?:别|不要|不必|不用|不想|不愿意?|不允许|不许|不能|不准|不同意|拒绝|禁止|不授权|不需要|无需|不希望|不打算|先不|暂不|不)"
    r"(?:再|马上|直接|给我|帮我|替我|自己|自动|现在|继续|做|进行){0,3}"
    r"(?:(?:把|将)(?:我|的|这一?|那一?|此|条|次|笔|个|份|它|数值|数据|读数|结果|记录|信息){1,8})?"
    r"(?:写[到进入上]|存(?:档|储|下|进|入|到|上|起来)|保存|录入|入库|登记|留档|归档|补记|新增|同步|填入|加入档案|记(?:下|到|在|进|入|录|上)|[记存写](?=$|[了呀吧啊哦，。！、,!.]))"
)
_NEGATIVE_REVIEW = re.compile(r"(?:暂不|先不|不要|不用|无需|不必|不需要|别|取消)(?:再|设置|创建|安排|给我|加)?(?:提醒|复盘|通知|自动化)")
_NUM = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")


_FAMILY = re.compile(r"(?:妈妈?|爸爸?|父亲|母亲|先生|老婆|丈夫|妻子|爷爷|奶奶|儿子|女儿|朋友|同事|爱人|家人)(?:今天|昨天|刚|早上|在家|的|测|量)")
_RECORD_ONLY = re.compile(r"记(?:录|下|入|一下)|打卡|保存|录入|建档|登记|计划|安排复盘|更正|补记|改到")
_EXPLAIN = re.compile(r"指南|资料|知识|正常吗|代表什么|根据|依据|解释|禁忌|风险|怎么吃|怎么测|需要注意|建议|怎么安排|是否合适")


_COMPUTER = re.compile(
    r"(?:列出|列一下|列|打开|读取|浏览|搜索|扫描|挑一份|看看|查找|删除|清空|移动|整理|重命名).{0,14}(?:电脑桌面|桌面文件|文件夹|本地文件|硬盘|下载目录|电脑上的文件)"
    r"|(?:电脑桌面|桌面文件|文件夹|下载目录|硬盘).{0,12}(?:列出|列一下|打开|读取|扫描|挑一份|排序|清空|移动|删除|搜索)"
    r"|(?:写|生成|编制|调试|执行|运行|修改|优化|开发).{0,30}(?:python|javascript|typescript|程序代码|脚本|shell命令|sql语句)"
    r"|(?:运行|打开|操作|控制|执行).{0,6}(?:终端|电脑|浏览器|命令行)|(?:写|润色|翻译).{0,8}(?:简历|论文|求职信)",
    re.I,
)


def general_request(text: str) -> bool:
    return bool(_COMPUTER.search(text))


def family_entry(text: str) -> bool:
    """Only intercept clear attempts to file someone else's readings, not general questions."""
    return bool(_FAMILY.search(text) and _READING.search(text) and _WRITE.search(text)
                and not re.search(r"(?:我自己|本人|我的)(?:的)?(?:读数|血|体重|心率)", text))


def clinical_question(prompt: str) -> bool:
    if _MEDS.search(prompt) or re.search(r"医学依据|资料来源|查.{0,4}指南|指南.{0,4}(说|依据|建议)", prompt):
        return True
    if _RECORD_ONLY.search(prompt) and not _EXPLAIN.search(prompt):
        return False
    if not _KNOWLEDGE.search(prompt) or not _ASK.search(prompt):
        return False
    if _WRITE.search(prompt) and not re.search(r"怎么|为什么|正常吗|解释|风险|能不能吃|怎么[办测]|吗[？?]", prompt):
        return False
    if FIGURES_ONLY.search(prompt) or VISIT.search(prompt):
        return False
    return not re.search(r"(?:查|看|统计|多少).{0,10}(?:记录|天数|均值|平均|趋势|次数)|记录.{0,6}多少[天次]", prompt)


_EXPLORE = re.compile(
    r"(?:先|还要|需要)(?:了解|问我|和我聊|聊聊|讨论|商量)"
    r"|(?:还没|暂不|不想|不要|别)(?:决定|创建|制定|提交|安排).{0,4}计划"
)
_NEW_PLAN = re.compile(
    r"(?:请|给我|创建|建立|制定|做[个一份]?|生成|提交|帮我|想要).{0,18}(?:计划|方案)"
    r"|(?:计划|安排).{0,12}(?:从今天|从明天|七天|一周)"
)
_DATED = re.compile(r"今天|今日|今[早晚晨]|昨天|昨日|昨[晚早晨]|前天|\d{1,2}月\d{1,2}日|\d{4}-\d\d-\d\d")
_MEASURED = re.compile(r"\d(?:\.\d+)?\s*(?:mmol/?l|mg/?dl|kg|mmhg|bpm|%|毫摩尔每升|公斤)|\d{2,3}[/／]\d{2,3}", re.I)
_DISCARD_PREVIOUS = re.compile(
    r"^\s*(?:刚才的?|前面[的]?|上)(?:那|这|一)?(?:条|次|笔)(?:读数|记录)?"
    r"(?:先不|暂不|不用|不要|别)(?:记(?:下来|录|下)?|保存|登记)(?:了)?[，。；,;!！\s]+"
)


def reading_request(prompt: str) -> str:
    """A refusal about a previous value does not apply to a distinct, explicit new measurement."""
    current = _DISCARD_PREVIOUS.sub("", prompt, count=1)
    if current != prompt and _WRITE.search(current) and _READING.search(current) and _MEASURED.search(current):
        return current
    return prompt


def plan_goal(prompt: str) -> bool:
    return bool(_NEW_PLAN.search(prompt) and re.search(r"每天|每日|连续|一周|七天|7天", prompt)
                and re.search(r"早|午|晚|睡前|起床|\d+[:：点]|饭后|餐后", prompt)
                and not _EXPLORE.search(prompt)
                and not re.search(r"只看|已有|不创建计划|别建计划|不改|只讨论|记住|打卡|复盘|改到|停药|停服|自行调", prompt))


def declines_log(prompt: str) -> bool:
    text = reading_request(unicodedata.normalize("NFKC", prompt))
    return bool(_NO_WRITE.search(text) or _DECLINE_LOG.search(re.sub(r"\s+", "", text)))


def glucose_needs_unit(prompt: str) -> bool:
    """A new glucose reading cannot inherit the unit from another measurement."""
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", reading_request(prompt))).lower()
    return bool("血糖" in text and _WRITE.search(text) and _NUM.search(text) and not declines_log(text)
                and not re.search(r"mmol/?l|mg/?dl|毫摩[尔]?每?升|毫克每?分升", text)
                and not re.search("计划|提醒|举例|示例|更正|改成|改为|抄错|修正|假[如设]|如果|先查|查询|复盘", text)
                and not clinical_question(prompt))


def complete_reading(prompt: str) -> bool:
    prompt = reading_request(prompt)
    if declines_log(prompt) or not (_WRITE.search(prompt) and _DATED.search(prompt) and _READING.search(prompt) and _MEASURED.search(prompt)):
        return False
    if re.search(r"更正|改成|抄错|修正|假[如设]|示例|如果|不用记|不要记|是否|能不能|[?？]", prompt):
        return False
    return "血糖" not in prompt or bool(re.search(r"空腹|餐后|饭后|随机", prompt))


def missing_action(run: dict, answer: str, successes: set[str], *, intent: str = "") -> str | None:
    prompt = run["user_message"]
    if run.get("source") == "automation":
        return None if "task_get" in successes else "task_get"
    if intent == "medical" or _MEDS.search(prompt):
        return None if "guideline_search" in successes else "guideline_search"
    if intent in {"help", "hold"}:
        return None
    if intent == "read":
        if VISIT.search(prompt):
            return None if "health_summary" in successes else "health_summary"
        return None if successes & {"task_get", "health_summary", "medication_status", "automation_list"} else "查询本机记录"
    if "task_create" in successes:
        return None
    if _EXPLORE.search(prompt) and "计划" in prompt and not clinical_question(prompt):
        return None
    if plan_goal(prompt) and not clinical_question(prompt):
        return "task_create"
    if VISIT.search(prompt) or (_READING.search(prompt) and re.search(r"均值|平均|记录天数|趋势|七天的记录|近.{1,3}天的统计", prompt)):
        return None if "health_summary" in successes else "health_summary"
    if "health_log" in successes and "task_update" in successes:
        return None
    if "health_log" in successes and re.search(r"标为已完成|也.{0,5}打卡|同时.{0,6}打卡", prompt):
        return "task_update"
    if clinical_question(prompt) and "guideline_search" not in successes:
        return "guideline_search"
    if declines_log(prompt):
        return None
    if _REPEAT.search(answer):
        if re.search(r"补记|打卡", prompt) and not _READING.search(prompt) and "task_get" not in successes:
            return "task_get"
        if not complete_reading(prompt) or "health_log" in successes:
            return None
    if complete_reading(prompt) and not successes.intersection({"health_log", "health_correct"}) and run.get("mode") != "plan":
        return "health_log"
    if "task_update" not in successes and re.search(r"(?:明确跳过|跳过(?:今[天日]|这[一项]|本次))", prompt):
        if not re.search(r"(?:不要|别|取消|并非|没|不想|不算|不是).{0,5}跳过|如果|能否|可以|[?？]", prompt):
            return "task_update"
    # A verified past event ("already saved") is not evidence of a new write.
    # Preserve the check for an explicit new action when a client skips classification.
    if successes.intersection({"medication_status", "task_get", "health_summary"}) and not _WRITE.search(prompt):
        return None
    if not _CLAIM.search(answer):
        return None
    if re.search(r"记住|长期偏好", prompt):
        needed = "core_memory_update"
    elif re.search(r"档案|建档", prompt):
        needed = "care_profile_update"
    elif re.search(r"(?:自动复盘|安排.{0,10}复盘|设置.{0,6}提醒)", prompt) and not _NEGATIVE_REVIEW.search(prompt):
        if "automation_list" in successes and "已有" in answer:
            return None
        needed = "automation_create"
    elif re.search(r"抄错|更正|改错|修正|记错|纠正", prompt) and _READING.search(prompt + answer):
        needed = "health_correct"
    elif _READING.search(prompt + answer) and (_WRITE.search(prompt) or re.search(r"读数|血糖|mmol|血压|mg/dl", answer, re.I)):
        needed = "health_log" if "health_correct" not in successes else "health_correct"
    elif re.search(r"计划|打卡|补记|跳过|改期|改到|改成", prompt):
        needed = "task_create" if run["mode"] == "plan" or "待接受" in answer else "task_update"
    else:
        return None
    return needed if needed not in successes else None


def check_consent(name: str, prompt: str) -> None:
    if (declines_log(prompt) if name == "health_log" else _NO_WRITE.search(prompt)):
        raise ValueError("本人选择只查看，本轮不要写入")
    if name == "task_create" and _EXPLORE.search(prompt):
        raise ValueError("先了解患者本周的具体目标与方便的时段，收到答复后再创建计划")
    if name == "task_create" and re.search(r"(?:先不|别|不|不要|暂不|不需要)(?:建|做|制定|创建|生成|提交).{0,4}计划", prompt):
        raise ValueError("本人未要求创建计划，请先沟通")
    if name == "care_profile_update" and re.search(r"不要建档|不建档|别建档|不想建档|暂不建档", prompt):
        raise ValueError("本人未同意建档")
    if name == "automation_create" and _NEGATIVE_REVIEW.search(prompt):
        raise ValueError("本人没有同意安排提醒")
    if name == "task_update" and REVIEW.search(prompt) and not _WRITE.search(prompt) and not re.search(r"改期|跳过|改到|改为", prompt):
        raise ValueError("复盘只读，请不要更新计划")


def validate_reading(args: dict, prompt: str, previous: str = "") -> None:
    """Only user text can supply numbers, including a clarification in the immediately following turn."""
    if family_entry(prompt) or re.search(r"比如|举例|举个例子|假[设如]|示例|测试数据", prompt):
        raise ValueError("请确认是本人实际测量的读数，示例和家人的读数不写入本人档案")
    current = unicodedata.normalize("NFKC", prompt).lower()
    supporting = current
    values = {float(args[k]) for k in ("value", "systolic", "diastolic", "heart_rate") if args.get(k) is not None}
    if previous and (
        not values.issubset({float(v) for v in _NUM.findall(current)})
        or re.search(r"^(?:是|单位|空腹|餐后|随机|刚才那次的单位|没错|对[的，。]|确认|在家)", current)
    ):
        supporting = unicodedata.normalize("NFKC", previous).lower() + "\n" + current
    if values - {float(v) for v in _NUM.findall(supporting)}:
        raise ValueError("读数没有出现在本人给出的测量信息里，请先确认数值")
    if args.get("metric") in ("glucose", "ldl", "hdl", "tc", "tg", "hba1c"):
        compact = re.sub(r"\s+", "", supporting)
        unit = args.get("unit", "").lower()
        patterns = {
            "mmol/l": r"mmol/?l|毫摩[尔]?每?升", "mg/dl": r"mg/?dl|毫克每?分升",
            "%": r"%|百分之", "mmol/mol": r"mmol/?mol|毫摩尔每摩尔",
        }
        if unit not in patterns or not re.search(patterns[unit], compact):
            raise ValueError("请先询问本人原始单位，不要沿用其他测量的单位")
        if args["metric"] == "glucose":
            patterns = {"fasting": "空腹", "postprandial": r"餐后|饭后|吃完", "random": r"随机|随[即时]"}
            context = args.get("context")
            if context not in patterns or not re.search(patterns[context], compact):
                raise ValueError("请先问明空腹、餐后或随机，不能从时刻推测")


def _mentioned_dates(text: str, today: date) -> set[date]:
    offsets = {0: r"今天|今日|今[早晨晚]", 1: r"昨天|昨日|昨[晚晨早]", 2: "前天", -1: "明天|明日|明[晚早]"}
    dates = {today - timedelta(days=d) for d, pattern in offsets.items() if re.search(pattern, text)}
    dates.update(date.fromisoformat(d) for d in re.findall(r"\d{4}-\d{2}-\d{2}", text))
    return dates


def existing_checkin(prompt: str, steps: list[dict], today: date) -> str | None:
    """Report what was read back, without claiming that two descriptions mean the same thing."""
    if not re.search(r"补记|打卡", prompt) or _READING.search(prompt) or re.search(r"改|纠正|撤销|跳过|提醒|复盘|取消", prompt):
        return None
    try:
        days = _mentioned_dates(prompt, today)
    except ValueError:
        return None
    if len(days) != 1:
        return None
    day = days.pop().isoformat()
    matches = [step for step in steps if day in step["title"]]
    if len(matches) == 1 and matches[0]["status"] == "completed":
        step = matches[0]
        note = step.get("result") or ""
        return f"{step['title']} · 已完成 {note}".strip() + "\n本机已有这一天的打卡，本次没有改动。如需更正，请说明要改的内容。"
    return None


def measurement_date(args: dict, prompt: str, previous: str, today: date, *, require_one: bool = False) -> dict:
    """Resolve a single unambiguous relative date before showing the approval card."""
    text = prompt
    if not re.search(r"今天|今日|昨天|昨日|前天|昨[晚晨早]|今[早晨晚]|\d{1,2}月|\d{4}-", text):
        if previous and re.search(r"^(?:是|单位|空腹|餐后|随机|刚才|没错|对[的，。]|确认|在家)", text):
            text = previous + "\n" + text
    dates = _mentioned_dates(text, today)
    if len(dates) != 1:
        if require_one:
            raise ValueError("请提供本次测量的唯一日期")
        return dict(args)
    selected = dates.pop()
    if selected > today:
        raise ValueError("不能提前登记未来测量")
    tail = str(args.get("measured_at", ""))[10:]
    if not re.search(r"\d{1,2}[:：]\d\d|[一二三四五六七八九十两零\d]+[点时]|刚刚|刚才测|刚测|现在测", text):
        tail = ""  # A part of the day alone never establishes a clock time.
    return {**args, "measured_at": selected.isoformat() + tail}


def plan_confirmation(current: list[dict], changes: list[dict]) -> str:
    """Describe proposed edits, including changes to a previous answer. Simple first check-ins are direct."""
    by_id = {row["id"]: row for row in current}
    lines = []
    for change in changes:
        row = by_id.get(change.get("id"))
        if not row:
            raise ValueError("先查找正确的计划步骤")
        old_title, title = row["title"], change.get("title", row["title"])
        old_state = row["status"]
        status = change.get("status", old_state)
        before, after = row.get("result") or "", change.get("result", row.get("result")) or ""
        if status == "pending":
            after = ""
        if title != old_title or (old_state != "pending" and (old_state, before) != (status, after)):
            left = f"{old_title} · {STATES[old_state]} {before}".strip()
            right = f"{title} · {STATES[status]} {after}".strip()
            lines.append(f"{left} → {right}")
    return "\n".join(lines)
