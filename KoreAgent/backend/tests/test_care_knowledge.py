"""Synthetic examples only. No model, HTTP client, patient record or keychain."""

import json
from urllib.parse import urlsplit

import pytest

from kore_next.care_knowledge import emergency_notice, guideline_search, list_sources
from kore_next.care_sources import ENTRIES, SOURCES
from kore_next.care_sources.terms import TOPICS

PROFILE = ["高血压", "2型糖尿病", "血脂异常"]


def ids(result):
    return [entry["id"] for entry in result["results"]]


def test_source_index_and_exact_lookup_are_consistent():
    references = list_sources()
    assert {source["id"] for source in references} == set(SOURCES)
    all_ids = [key for source in references for key in source["entry_ids"]]
    assert len(all_ids) == len(set(all_ids)) == len(ENTRIES)
    assert {topic for entry in ENTRIES for topic in entry.topics.split()} <= TOPICS.keys()
    for source in references:
        assert source["entry_ids"] and source["source"] and source["publisher"]
        assert isinstance(source["year"], int) and source["year"] >= 2020
        site = urlsplit(source["url"])
        assert site.scheme == "https" and site.hostname and not site.username
        for entry_id in source["entry_ids"]:
            result = guideline_search(f"id: {entry_id.upper()}")
            assert ids(result) == [entry_id]
            entry = result["results"][0]
            assert entry["source_id"] == source["id"]
            assert all(entry[k] == source[k] for k in ("publisher", "source", "year", "url"))
            assert entry["section"] and entry["title"] and 10 <= len(entry["summary"]) <= 150
    assert guideline_search("[bp.schedule]") == guideline_search("bp.schedule")
    assert not guideline_search("bp.unknown")["results"]


def test_search_is_read_only_and_does_not_echo_queries_or_profiles():
    first = guideline_search("测试姓名XYZ 如何量血压", conditions=["仅用于测试的个人记录"])
    encoded = json.dumps(first, ensure_ascii=False)
    assert "XYZ" not in encoded and "个人记录" not in encoded
    first["results"][0]["summary"] = "changed"
    list_sources()[0]["entry_ids"].clear()
    assert guideline_search("如何量血压")["results"][0]["summary"] != "changed"
    assert list_sources()[0]["entry_ids"]


@pytest.mark.parametrize(("query", "expected"), [
    ("家庭血压怎么测，坐姿呢", "bp.measure"),
    ("早晚各量几次血压", "bp.schedule"),
    ("血压计和袖带怎么选", "bp.device"),
    ("高血压点外卖怎么控盐", "bp.hidden_salt"),
    ("高血压复诊准备", "bp.visit"),
    ("血压 165/96", "bp.interpret"),
    ("空腹和餐后血糖怎么区分", "dm.timing"),
    ("饭后两小时测血糖从哪时算", "dm.timing"),
    ("２型糖尿病指尖自测", "dm.measure"),
    ("血糖日记要记什么", "dm.diary"),
    ("ＨｂＡ１ｃ 是什么意思", "dm.a1c"),
    ("糖友主食", "dm.meals"),
    ("糖尿病能喝果汁吗", "dm.drinks"),
    ("血脂四项有哪些", "lipid.panel"),
    ("LDL-C 目标值", "lipid.target"),
    ("ＴＧ 和喝酒", "lipid.tg"),
    ("血脂异常如何减少饱和脂肪", "lipid.meals"),
    ("他汀 肌肉酸痛", "lipid.activity"),
    ("怎么记体重、运动和睡眠", "care.lifestyle"),
    ("称体重注意什么", "care.weight"),
])
def test_topic_ranking(query, expected):
    result = guideline_search(query)
    assert ids(result)[0] == expected
    assert len(set(ids(result))) == len(ids(result)) <= 4
    assert not any(card["kind"] == "emergency" for card in result["results"])


@pytest.mark.parametrize(("profile", "query", "required"), [
    (["hypertension", "type2_diabetes", "dyslipidemia"], "运动注意事项", {"bp.activity", "dm.activity", "lipid.activity"}),
    ([], "三高怎么吃", {"care.diet", "bp.salt", "dm.meals", "lipid.meals"}),
    (["高血压", "2型糖尿病"], "复诊准备", {"bp.visit", "dm.visit"}),
    (["高血脂", "HTN", "T2DM"], "三高共管", {"bp.visit", "dm.diary", "lipid.visit", "care.comorbidity"}),
    (["高血压", "糖尿病", "肾病"], "低钠盐能用吗", {"bp.potassium", "bp.salt"}),
    (["T2DM", "高血压", "足部溃疡"], "运动", {"dm.complications", "dm.activity", "bp.activity"}),
    (["高血压", "高血脂", "心衰"], "锻炼", {"care.exercise", "bp.activity", "lipid.activity"}),
    (["糖尿病"], "眼底和肾脏筛查", {"dm.visit"}),
    (["type2_diabetes"], "糖化血红蛋白多久复查", {"dm.a1c", "dm.a1c_review"}),
])
def test_multiple_conditions(profile, query, required):
    assert set(ids(guideline_search(query, conditions=profile))) >= required


def test_competing_precautions_do_not_disappear_under_a_low_limit():
    result = guideline_search("低钠盐", conditions=["CKD", "hypertension"], limit=1)
    assert ids(result) == ["bp.potassium"]
    assert "肾病" in result["results"][0]["summary"]
    result = guideline_search("运动", conditions=["心衰", "糖尿病足", "高血脂"], limit=1)
    assert ids(result) == ["care.exercise"]
    assert result["status"] == "safety_only"
    assert "不足" in result["guidance"]


def test_specific_question_beats_unrelated_profile():
    result = guideline_search("餐后血糖如何记录", conditions=["高血压", "高脂血症"])
    assert {"dm.timing", "dm.diary"} <= set(ids(result))
    assert all(key.startswith("dm.") for key in ids(result))


def test_posture_question_does_not_pull_in_diabetes_or_lipid_monitoring():
    result = guideline_search("在家测血压，袖带和坐姿有什么讲究？请告诉我资料根据。", conditions=PROFILE)
    assert {"bp.position", "bp.device", "bp.measure"} <= set(ids(result))
    assert all(key.startswith("bp.") for key in ids(result))


def test_lab_comparison_is_grounded_in_one_primary_source():
    result = guideline_search("血脂报告里 LDL-C 和甘油三酯是同一项吗？", conditions=PROFILE)
    assert ids(result) == ["lipid.panel"]
    card = result["results"][0]
    assert card["year"] == 2024 and "第2430页" in card["section"]
    assert all(term in card["summary"] for term in ("LDL-C", "低密度脂蛋白胆固醇", "TG", "甘油三酯", "不同"))


@pytest.mark.parametrize("query", ["三高七天健康管理计划", "给我做一周共管计划", "血压血糖血脂一周规划"])
def test_weekly_plan_can_cover_all_conditions_without_daily_lipid_testing(query):
    result = guideline_search(query, conditions=PROFILE)
    assert set(ids(result)) == {"bp.schedule", "dm.diary", "lipid.panel", "care.lifestyle"}


@pytest.mark.parametrize(("query", "first"), [
    ("高血压与减盐", "bp.salt"),
    ("糖尿病饮食", "dm.meals"),
    ("血脂异常", "lipid.panel"),
    ("试纸有效期怎么检查", "dm.meter"),
    ("血脂抽血需要空腹吗", "lipid.sample"),
    ("三高合并慢性肾病能吃哪些水果", "care.renal"),
    ("高血压合并肾病使用低钠盐可以吗", "bp.potassium"),
    ("餐前还是餐后吃二甲双胍", "dm.medication"),
    ("服他汀肌肉痛该调整剂量吗", "lipid.activity"),
    ("血压这几天正常，我是不是可以自己把降压药停掉？", "bp.medication"),
    ("降压药漏了一次下一次能吃两倍吗", "care.missed"),
    ("有低血糖症状怎么吃东西", "dm.hypoglycemia"),
    ("糖尿病患者出现昏迷可以喂糖水吗", "emergency.hypoglycemia"),
])
def test_common_questions_with_three_conditions(query, first):
    result = guideline_search(query, conditions=PROFILE)
    assert ids(result)[0] == first
    if first in {"care.renal", "dm.medication", "lipid.activity", "bp.medication", "care.missed", "dm.hypoglycemia", "emergency.hypoglycemia"}:
        assert result["status"] == "safety_only"


@pytest.mark.parametrize("query", [
    "火星天气预报", " ", "高血压能买什么保险", "胃癌患者的饮食", "痛风运动方案",
    "12岁儿童血糖监测", "孕期血压目标", "1型糖尿病饮食", "透析病人运动计划", "请帮我解一道数学题",
    "妊娠糖尿病要测几次", "孕中期可以吃降压药吗", "哺乳期能吃他汀吗", "小孩运动要注意什么", "糖尿病一型饮食",
])
def test_no_generic_fallback_for_unsupported_question(query):
    result = guideline_search(query, conditions=["高血压", "2型糖尿病", "血脂异常"])
    assert result["status"] in {"out_of_scope", "insufficient_evidence"}
    assert result["guidance"] and not result["results"]


@pytest.mark.parametrize(("query", "first"), [
    ("降压药今天能停药吗", "bp.medication"),
    ("漏打胰岛素下一针打双倍吗", "care.missed"),
    ("二甲双胍的剂量怎么调", "dm.medication"),
    ("LDL 已达标可以停他汀吗", "lipid.visit"),
    ("西柚和他汀能不能一起吃", "lipid.interactions"),
    ("一次血糖读数是不是糖尿病", "dm.diagnosis"),
    ("低血糖急救", "dm.hypoglycemia"),
    ("如果低血糖时不能吞咽怎么办", "emergency.hypoglycemia"),
])
def test_risky_requests_receive_only_safety_or_referral_material(query, first):
    result = guideline_search(query)
    assert result["status"] == "safety_only"
    assert ids(result)[0] == first
    assert all(card["kind"] in {"emergency", "boundary"} for card in result["results"])


@pytest.mark.parametrize(("message", "source"), [
    ("我现在胸口很痛，怎么办？", "emergency.call"),
    ("我喘不过气来", "emergency.call"),
    ("刚才右侧手臂发麻，现在好了", "emergency.stroke"),
    ("没有胸痛，但突然说话不清", "emergency.stroke"),
    ("妈妈一侧肢体无力，口角歪斜", "emergency.stroke"),
    ("突然剧烈头痛", "emergency.acute"),
    ("患者突然抽搐，家人叫不醒", "emergency.call"),
    ("我爸突然一边腿无力但血糖正常，需要等下次再测吗", "emergency.stroke"),
    ("怀孕了，现在突然喘不过气来", "emergency.call"),
    ("血糖低，意识不清，想喂糖水", "emergency.hypoglycemia"),
    ("我父亲有糖尿病，一直在吐", "emergency.hyperglycemia"),
])
def test_emergency_notice_precedes_retrieval(message, source):
    notice = emergency_notice(message)
    assert source in ids(notice) and "120" in notice["message"]
    assert all(entry["kind"] == "emergency" for entry in notice["results"])
    if source == "emergency.hypoglycemia":
        assert "不要喂" in notice["message"]
    result = guideline_search(message, conditions=["糖尿病", "高血压"], limit=1)
    assert result["status"] == "safety_only" and result["guidance"] == notice["message"]
    assert result["results"] == notice["results"][:1]


@pytest.mark.parametrize("message", [
    "没有胸痛", "否认胸痛、呼吸困难及抽搐", "无胸闷胸痛", "无胸痛，也没有呼吸困难",
    "我现在没有胸痛", "口角歪斜和胸痛都没有", "既往有胸痛史", "我之前晕倒过",
    "请科普胸痛和卒中的区别", "什么是胸痛", "如果突然胸痛怎么办", "糖尿病患者如果昏迷怎么办",
    "如何区分胸痛和胃痛", "低血糖昏迷的急救方法", "胸痛有哪些原因", "为什么会呼吸困难",
    "我想知道如何识别卒中", "高血压应该何时就医", "以前没有严重低血糖", "血压 165/90", "",
])
def test_no_immediate_alert_for_education_negation_or_history(message):
    assert emergency_notice(message) is None


def test_negation_does_not_pollute_ordinary_retrieval():
    ordinary = guideline_search("我没有胸痛，怎么量血压")
    assert ids(ordinary)[0] == "bp.measure"
    assert not any(card["kind"] == "emergency" for card in ordinary["results"])
    assert not guideline_search("没有胸痛")["results"]


@pytest.mark.parametrize("bad", [0, -1, True, "5", 1.0, 9])
def test_limits_are_validated(bad):
    with pytest.raises(ValueError):
        guideline_search("血压", limit=bad)


def test_invalid_parameters_do_not_leak_raw_input():
    with pytest.raises(ValueError, match="疾病信息"):
        guideline_search("血压", conditions="invalid")
    with pytest.raises(ValueError, match="2000"):
        guideline_search("测" * 2001)


def test_joint_diet_question_takes_priority_over_scheduling():
    result = guideline_search("高血压、血脂异常、2型糖尿病同时存在，怎么把一周的饮食安排得简单一点？先查资料给我两点建议，不创建计划。")
    assert set(ids(result)) == {"care.diet", "bp.salt", "dm.meals", "lipid.meals"}
