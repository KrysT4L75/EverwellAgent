"""Offline patient education. Never store, log or forward a query or a health profile."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict

from .care_sources import ENTRIES, SOURCES, Entry
from .care_sources.terms import DISEASES, TOPICS

_BY_ID = {entry.id: entry for entry in ENTRIES}


def list_sources() -> list[dict]:
    """Return a fresh, JSON-compatible provenance index, including all retrievable IDs."""
    return [
        {
            "id": key, **asdict(source),
            "entry_ids": [entry.id for entry in ENTRIES if entry.reference == key],
        }
        for key, source in SOURCES.items()
    ]


def _card(entry: Entry) -> dict:
    return {
        "id": entry.id, "title": entry.title, "summary": entry.summary, "kind": entry.kind,
        "source_id": entry.reference, **asdict(SOURCES[entry.reference]), "section": entry.section,
    }


def _normalize(text: str) -> str:
    return re.sub(r"[ \t\u200b]+", "", unicodedata.normalize("NFKC", text).casefold()).strip()


# Match symptom reports, not isolated diagnostic names, numeric cutoffs, or profile labels.
# Never infer the absence of an emergency from no match.
_RED_FLAGS = re.compile(
    r"(?P<stroke>口角歪[斜了]?|嘴(?:角|巴)?(?:有点)?歪|脸歪|半边脸歪|面部不对称|言语(?:不清|含糊|障碍)|"
    r"说话(?:不清[楚晰]?|含糊|含混|困难|说不清)|说不(?:清楚?话|出话|了话)|口齿不清|"
    r"(?:一侧|一边|单侧|一只|半边|半身|[左右][侧边]?)(?:身体|肢体|胳膊|手臂|手脚|手|腿)?"
    r"(?:突然)?(?:无力|发麻|麻木|抬不[起动]|没力气|使不上劲)|"
    r"偏瘫|突然(?:失去平衡|看不见|看不清|视力下降|走不稳))|"
    r"(?P<unconscious>昏迷|叫不醒|唤不醒|不省人事|神志不清|意识(?:不清|模糊|丧失|障碍|恍惚)|"
    r"(?:丧失|失去)意识|昏倒|晕倒|[昏晕]过去了|抽搐|呼之不应)|"
    r"(?P<acute>(?:胸(?:口|部|前区)?|心口)(?:突然|持续|很|剧烈|一直|有点|发|好|特别|压榨[样性]?){0,2}(?:痛|疼|闷)|"
    r"心前区疼?痛|呼吸困难|喘不(?:上|过)(?:来)?气|喘不上来|无法呼吸|憋气大汗|"
    r"(?:突发|突然)?剧烈头[疼痛]|头[疼痛](?:欲裂|得厉害))|"
    r"(?P<hypo>严重低血糖|补糖后(?:仍然?|还是|依然)(?:低血糖|血糖低)|(?:无法|不能|不会)吞咽)|"
    r"(?P<keto>(?:持续|反复|一直|不停|多次|连续)(?:恶心|在)?呕?吐|吐个不停|烂苹果味|呼吸有酮味)"
)
_CLAUSE = re.compile(r"[，,。.!?？；;\n]|但是|可是|然而|但|却")
_NONREPORT = re.compile(
    r"如果|假如|假设|万一|一旦|例如|比如|举例|模拟|科普|预防|指南|讲解|为什么会|什么是|如何识别|"
    r"会不会|可能会|哪些情况|想了解|要查|关于|如何区分|什么情况下|一定会"
)
_EDUCATIONAL = re.compile(
    r"什么意思|是什么|有哪些|怎么预防|如何预防|怎么区分|有什么区别|会发生吗|的原因|的症状|的定义|的风险|的知识|"
    r"怎么识别|表现包括|如何判断|会引起|会导致|会出现|为什么|如何应对|有何区别|的区别|急救知识|急救常识|是否属于|多年前"
)
_PAST = re.compile(r"曾经?|以前|过往|既往|之前|去年|上周|上个?月|\d+[天周年月]前|病史")
_PRESENT = re.compile(r"现在|目前|刚[才刚]|此[刻时]|正在|突然|突发|今天|仍有|还在")
_NEGATED = re.compile(
    r"(?:否认|没有|没出现|没发生|没感到|不伴|不再|并非|不是|并无|未出现|未发生|未见|无|没|不)"
    r"(?:任何|过|明显|出现|发生|感到|感觉|持续|突然|严重|剧烈|伴有|觉得|再|很)*$"
)
_DIABETES = re.compile(r"糖尿病|血糖|胰岛素|降糖|酮症|sglt2|列净|t2dm")


def _denied(before: str, after: str) -> bool:
    # Keep negation local to a coordinated list, allowing a fresh assertion in another clause.
    lead = re.sub(r"[、或和及]+$", "", _RED_FLAGS.sub("", before))
    end = re.sub(r"^[、或和及]+", "", _RED_FLAGS.sub("", after[:64]))
    return bool(_NEGATED.search(lead) or re.match(r"(?:等症状)?(?:也?没有|都没有|并未发生|病?史)", end))


def _reported(clause: str, symptom: re.Match[str]) -> bool:
    before, after = clause[max(0, symptom.start() - 64):symptom.start()], clause[symptom.end():symptom.end() + 64]
    if _denied(before, after):
        return False
    if _NONREPORT.search(before) or re.match(r"时(?:应该|该|怎么|如何)|的(?:急救|处理|识别|防治)", after):
        return False
    if not _PRESENT.search(before + symptom.group() + after):
        if _PAST.search(before) or _EDUCATIONAL.search(before + after):
            return False
        if not re.search(r"我|爸爸|妈妈|父亲|母亲|家人|老人|孩子|老公|老婆|朋友", before) and re.search(
            r"怎么办|如何处理|怎么处理|要打120吗|需要叫救护车吗|怎么急救|会怎样|危险吗|的表现|的处理|要注意什么|患者可以", after
        ):
            return False
    return True


def emergency_notice(text: str) -> dict | None:
    """Pure, deliberately narrow Chinese text hint for the UI, not a triage or clearance test."""
    if not isinstance(text, str) or not text.strip():
        return None
    normalized = _normalize(text)
    diabetes = bool(_DIABETES.search(normalized))
    flags = set()
    for clause in _CLAUSE.split(normalized):
        for symptom in _RED_FLAGS.finditer(clause):
            if symptom.lastgroup in {"hypo", "keto"} and not diabetes:
                continue
            if _reported(clause, symptom):
                flags.add(symptom.lastgroup)
    if not flags:
        return None
    urgent = (
        "如这些症状正在发生或刚刚出现，请立即呼叫当地急救（中国大陆拨打 120），说明地址和症状，按调度员指示行动。"
        "不要自行驾车，也不要等待聊天回复或复测。"
    )
    ids = []
    if "stroke" in flags:
        ids.append("emergency.stroke")
    if "hypo" in flags or ("unconscious" in flags and diabetes):
        ids.append("emergency.hypoglycemia")
        urgent += "若意识不清或无法安全吞咽，不要喂糖、食物或水。"
    if "keto" in flags:
        ids.append("emergency.hyperglycemia")
    if "acute" in flags or "unconscious" in flags:
        ids.append("emergency.call")
    ids.append("emergency.acute")
    return {"message": urgent, "results": [_card(_BY_ID[key]) for key in ids]}


def _vocabulary(groups: dict[str, str]) -> dict[str, re.Pattern]:
    # Chinese has no word spaces. Short Latin aliases such as TG must not match inside words.
    return {
        key: re.compile("|".join(
            rf"(?<![a-z]){re.escape(word)}(?![a-z])" if word.isascii() else re.escape(word)
            for word in (key, *words.split())
        ))
        for key, words in groups.items()
    }


_SUBJECTS = _vocabulary(DISEASES)
_TERMS = _vocabulary(TOPICS)
_SPECIAL = re.compile(
    r"孕妇|孕[早中晚]?期|妊娠|怀孕|备孕|哺乳|孕产|儿童|小儿|小孩|小朋友|未成年|青少年|婴儿|幼儿|pregnan|pediatric|"
    r"(?<!\d)(?:[0-9]|1[0-7])岁|[1一]型糖尿病|糖尿病[1一]型|t1dm|type[_-]?1[_-]?diabetes|diabetes[_-]?type[_-]?1"
)
_NOT_COVERED = re.compile(r"癌症?|肿瘤|痛风|尿酸|肺炎|感冒|哮喘|慢阻肺|肝炎|甲亢|甲减|疫苗|透析|偏方|保健品|中药|手术|"
                          r"断食|生酮饮食|减肥药|报销|价格|多少钱|宠物|小狗|小猫")
_MEDICINE = re.compile(r"药|胰岛素|他汀|双胍|地平|沙坦|普利|列净|格列美脲|阿卡波糖")
_DRUG_ACTION = re.compile(r"吃多少|吃几|怎么吃|怎么打|停了|能否停|可停|多吃|多打|少打|多服|餐前|餐后|饭前|饭后|什么时候吃|早晚吃|几毫克")
_RENAL = re.compile(r"肾脏病|肾病|肾衰|肾功能(?:不全|异常|受损|下降)|肾损害|高钾|血钾高|钾高|糖肾|ckd")
_FOOD = {"饮食", "主食", "油脂", "水果", "饮料", "饮酒", "限盐", "外卖", "标签", "低钠盐", "共病饮食"}
_URGENCY = {"急救", "胸痛", "呼吸困难", "昏迷", "酮症", "卒中"}
_HEALTH_SIGNALS = _URGENCY | {"低血糖", "手抖", "头痛", "呕吐"}
_SHARED_TOPICS = {"运动", "饮食", "共病饮食", "记录", "监测", "测量", "复诊", "复查", "频率", "目标", "诊断", "用药", "调药", "时点"}
_MESSAGES = {
    "insufficient_evidence": "本地资料没有足够依据。请具体说明想查的疾病和事项，不能用无关资料推断结论。",
    "out_of_scope": "超出当前成人高血压、2 型糖尿病和血脂异常资料的适用范围，请让相应专科医生评估。",
    "safety_only": "仅提供风险与就医提示。不能据此诊断、决定个人用药或设定治疗目标。",
    "matched": "仅供一般成人健康教育和就诊准备。仅引用切题的资料，不能据此诊断、调药或制定个体化处方。",
}


def _matches(text: str, vocabulary: dict[str, re.Pattern]) -> set[str]:
    matches = set()
    for key, pattern in vocabulary.items():
        for hit in pattern.finditer(text):
            if key in _HEALTH_SIGNALS and _denied(text[max(0, hit.start() - 32):hit.start()], text[hit.end():]):
                continue
            matches.add(key)
            break
    return matches


def _result(status: str, ids: list[str], limit: int, guidance: str = "") -> dict:
    return {
        "status": status,
        "guidance": guidance or _MESSAGES[status],
        "results": [_card(_BY_ID[key]) for key in list(dict.fromkeys(ids))[:limit]],
    }


def _safety_topics(topics: set[str], subjects: set[str]) -> list[str]:
    """Return only relevant warnings for requests requiring immediate or professional help."""
    if "低血糖" in topics and "昏迷" in topics:
        return ["emergency.hypoglycemia", "emergency.call"]
    if ("低血糖" in topics or ("手抖" in topics and "dm" in subjects)) and not topics & {"低血糖预防", "运动", "卒中", "胸痛", "呼吸困难", "酮症"}:
        return ["dm.hypoglycemia", "emergency.hypoglycemia"]
    if topics & _URGENCY:
        ids = []
        if "酮症" in topics or ("呕吐" in topics and "dm" in subjects):
            ids.append("emergency.hyperglycemia")
        if "低血糖" in topics or ("昏迷" in topics and "dm" in subjects):
            ids.append("emergency.hypoglycemia")
        if "卒中" in topics:
            ids.append("emergency.stroke")
        if "急救" in topics and not topics & (_URGENCY - {"急救"}):
            ids.append("emergency.acute")
            if "bp" in subjects:
                ids.append("emergency.stroke")
            if "dm" in subjects:
                ids.extend(("emergency.hypoglycemia", "emergency.hyperglycemia"))
        if not ids or topics & {"胸痛", "呼吸困难", "昏迷"}:
            ids.extend(("emergency.call", "emergency.acute"))
        return ids
    if "误服" in topics:
        return ["care.medicine"]
    if "漏服" in topics:
        return ["care.missed"]
    if "lipid" in subjects and ("肌痛" in topics or {"他汀", "不良反应"} <= topics) and "运动" not in topics:
        return ["lipid.activity", "lipid.visit"]
    if "诊断" in topics:
        lookup = {"bp": "bp.interpret", "dm": "dm.diagnosis", "lipid": "lipid.target"}
        return [key for subject, key in lookup.items() if subject in subjects]
    if topics & {"调药", "相互作用"}:
        lookup = {"bp": "bp.medication", "dm": "dm.medication", "lipid": "lipid.visit"}
        if "相互作用" in topics:
            return (["lipid.interactions"] if "他汀" in topics else []) + ["care.medicine"]
        return [key for subject, key in lookup.items() if subject in subjects] + ["care.medicine"]
    return []


def _precautions(topics: set[str], context: set[str], subjects: set[str]) -> list[str]:
    """Keep contraindications ahead of general information, even with a small result cap."""
    priority = []
    if "低钠盐" in topics or ("钾风险" in context and topics & _FOOD):
        priority.append("bp.potassium")
    if "运动" in topics:
        if "心脏风险" in context:
            priority.append("care.exercise")
        if context & {"足部", "眼底"}:
            priority.append("dm.complications")
        if "低血糖" in context:
            priority.append("dm.activity")
    if "lipid" in subjects and ("肌痛" in topics or {"他汀", "不良反应"} <= topics):
        priority.append("lipid.activity")
    return priority


def _rank(topics: set[str], subjects: set[str], explicit: set[str]) -> list[str]:
    """Rank annotated passages by topic specificity, diversifying by disease for shared questions."""
    candidates: list[tuple[int, str, str]] = []
    for entry in ENTRIES:
        if entry.kind == "emergency":
            continue
        subject = entry.id.partition(".")[0]
        if subject != "care" and subject not in subjects:
            continue
        overlap = topics.intersection(entry.topics.split())
        if not overlap:
            continue
        if subject == "care" and subjects and entry.id in {"care.habits", "care.lifestyle", "care.comorbidity"}:
            if not overlap - {"运动", "饮食", "记录", "复诊"}:
                continue
        score = len(overlap) + 3 * len(overlap - _SHARED_TOPICS) + int(subject in explicit)
        candidates.append((score, entry.id, subject))

    # Closed vocabulary: no positive topic match means no passage. Equal scores retain corpus order.
    candidates.sort(key=lambda row: -row[0])
    first, rest, seen = [], [], set()
    for _, key, subject in candidates:
        if len(subjects) > 1 and subject in seen:
            rest.append(key)
        else:
            first.append(key)
        seen.add(subject)
    return first + rest


def _query_topics(text: str) -> set[str]:
    """Resolve overlapping terms before ranking or mixing in any profile context."""
    topics = _matches(text, _TERMS)
    if re.search(r"(?:7天|七天|一周|本周|这周).{0,8}(?:规划|安排|计划|方案|管理|复盘)", text):
        if not topics & _FOOD:
            topics.add("周计划")
    if "糖化" in topics and topics & {"复查", "频率"}:
        topics.add("糖化复查")
    if topics & {"体位", "袖带位置"} and not topics & {"时点", "频率"}:
        topics.difference_update({"测量", "监测"})
    if "低血糖预防" in topics:
        topics.difference_update({"低血糖", "风险"})
    if "运动风险" in topics:
        topics.add("运动")
    if "运动" not in topics:
        topics.discard("心脏风险")
    if "卒中" in topics and "运动" in topics and _PAST.search(text):
        topics.discard("卒中")
        topics.add("心脏风险")
    if "共病" in topics and topics & (_FOOD | {"用药", "运动", "监测", "记录", "测量", "复查", "周计划"}):
        topics.discard("共病")
    if _MEDICINE.search(text):
        if re.search(r"漏了|漏掉|忘了|错过一", text):
            topics.add("漏服")
        if _DRUG_ACTION.search(text) and not topics & {"监测", "测量", "记录"}:
            topics.add("调药")
        if not topics:
            topics.add("用药")
    if "他汀" in topics:
        topics.add("用药")
    return topics


def _subject_scope(text: str, profile: str, topics: set[str], explicit: set[str]) -> set[str]:
    """A specific measurement request takes precedence over unrelated conditions."""
    known = _matches(profile, _SUBJECTS)
    if "三高" in text or "三高" in profile:
        known.update(DISEASES)
    subjects = (explicit or known).copy()
    if topics & {"饮食", "运动", "共病", "相互作用", "周计划"}:
        subjects = explicit | known
    if topics & {"限盐", "低钠盐", "标签", "外卖", "血压计"}:
        subjects.add("bp")
    if topics & {"餐后", "血糖仪", "糖化", "低血糖预防", "低血糖"}:
        subjects.add("dm")
    if topics & {"甘油三酯", "他汀"}:
        subjects.add("lipid")
    return subjects


def guideline_search(query: str, *, conditions: list[str] | None = None, limit: int = 4) -> dict:
    """Retrieve short source-backed education, or state why no advice can be grounded."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 8:
        raise ValueError("资料条数需为 1 至 8 的整数")
    if not isinstance(query, str) or len(query) > 2000:
        raise ValueError("检索问题需为不超过 2000 字的文字")
    if conditions is not None and (not isinstance(conditions, list) or any(not isinstance(item, str) for item in conditions)):
        raise ValueError("疾病信息需为文字列表")
    text = _normalize(query)
    profile = "\n".join(_normalize(item) for item in conditions or [])
    if notice := emergency_notice(text):
        return {"status": "safety_only", "guidance": notice["message"], "results": notice["results"][:limit]}
    exact = text.removeprefix("id:").strip("[]")
    if _SPECIAL.search(text + "\n" + profile) and not exact.startswith("emergency."):
        return _result("out_of_scope", [], limit)
    if exact in _BY_ID:
        status = "safety_only" if _BY_ID[exact].kind == "emergency" else "matched"
        return _result(status, [exact], limit)

    topics = _query_topics(text)
    explicit = _matches(text, _SUBJECTS)
    subjects = _subject_scope(text, profile, topics, explicit)
    if not subjects and topics & {"手抖", "头痛", "呕吐"} and not topics & _URGENCY:
        return _result("insufficient_evidence", [], limit)
    if _NOT_COVERED.search(text):
        return _result("out_of_scope", [], limit)
    if safety := _safety_topics(topics, subjects):
        return _result("safety_only", safety, limit)

    context = topics | _matches(profile, _TERMS)
    if _RENAL.search(text + "\n" + profile) and topics & _FOOD and not topics & {"限盐", "低钠盐"}:
        return _result(
            "safety_only", ["care.renal", "bp.potassium"], limit,
            "合并肾脏问题或血钾异常时，不能仅凭通用建议确定个人饮食。请让医生结合肾功能、血钾和用药评估。",
        )
    if "lipid" in explicit and topics & {"血脂四项", "胆固醇", "甘油三酯"} and not topics & (_FOOD | {"目标", "风险"}):
        if re.search(r"同一|区别|一样|是什么|分别是|代表什么|指什么|什么意思|一回事", text):
            return _result("matched", ["lipid.panel"], limit)

    if not topics and any(pattern.fullmatch(text) for pattern in _SUBJECTS.values()):
        topics.add("监测")
    if "运动" in topics and context & {"足部", "眼底"}:
        subjects.add("dm")
    if "共病" in topics and subjects:
        topics.add("复诊")
    if "bp" in explicit and re.search(r"\d{2,3}/\d{2,3}", text) and not topics:
        topics.add("复测")
    priority = _precautions(topics, context, subjects)
    if "饮食" in topics and len(subjects) > 1:
        if len(explicit) == 1:
            topics.add("共病饮食")
        else:
            priority.append("care.diet")
    ranked = _rank(topics, subjects, explicit)
    if not priority and not ranked:
        return _result("insufficient_evidence", [], limit)
    if len(priority) > limit:
        return _result("safety_only", priority, limit, "存在多项用药或运动限制，结果条数不足以列全。请先由医生综合评估。")
    return _result("matched", priority + ranked, limit)
