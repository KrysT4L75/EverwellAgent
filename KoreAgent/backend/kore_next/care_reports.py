"""Render user-visible readings and visit summaries from local data, without model arithmetic."""
from __future__ import annotations

import re
from datetime import date, datetime

METRICS = {
    "blood_pressure": "血压", "systolic": "收缩压", "diastolic": "舒张压", "heart_rate": "心率",
    "glucose": "血糖", "hba1c": "糖化血红蛋白", "ldl": "低密度脂蛋白胆固醇 LDL-C",
    "hdl": "高密度脂蛋白胆固醇 HDL-C", "tc": "总胆固醇 TC", "tg": "甘油三酯 TG", "weight": "体重",
}
CONTEXTS = {
    "home": "家庭", "clinic": "诊室", "unspecified": "", "fasting": "空腹",
    "postprandial": "餐后", "random": "随机",
}
STATES = {"completed": "已完成", "skipped": "明确跳过", "pending": "待记录"}
VISIT = re.compile(
    r"(?:准备|带去|整理|生成|下次|要去|去医院|摘要|清单|小结).{0,10}(?:复诊|就诊|看医生)"
    r"|(?:复诊|就诊|给医生).{0,12}(?:摘要|小结|单|总结|准备|问题|记录|报告|带什么)"
)
FIGURES_ONLY = re.compile(r"(?:只看|只算|只列|只需要|不(?:用|要)?评[判价]|不要分析|不用建议|只要数据)")
REVIEW = re.compile(r"(?:复盘|执行情况|打卡情况|进度|完成情况)")


SUMMARY = re.compile(r"记录天数|均值|平均|趋势|统计|测量记录|有记录的天数|没有记录的日期")
_METRIC_NAMES = {
    "blood_pressure": "血压|收缩压|舒张压", "glucose": "血糖", "heart_rate": "心率|脉搏", "weight": "体重",
    "ldl": "低密度脂蛋白|ldl", "hdl": "高密度脂蛋白|hdl", "tc": "总胆固醇|总胆固醇tc", "tg": "甘油三酯|tg", "hba1c": "糖化|hba1c",
}


def requested_measures(prompt: str) -> dict[str, str | None]:
    """Restrict combined reports, e.g. home BP plus glucose and lipids, to the requested data."""
    if not (SUMMARY.search(prompt) or VISIT.search(prompt)):
        return {}
    selected = {k: None for k, name in _METRIC_NAMES.items() if re.search(name, prompt, re.I)}
    if "血脂" in prompt and not selected.keys() & {"ldl", "hdl", "tc", "tg"}:
        selected.update(dict.fromkeys(("ldl", "hdl", "tc", "tg")))
    if "glucose" in selected:
        contexts = [k for k in ("fasting", "postprandial", "random") if CONTEXTS[k] in prompt]
        selected["glucose"] = contexts[0] if len(contexts) == 1 else None
    for key in selected.keys() & {"blood_pressure", "heart_rate"}:
        home = "家庭" in prompt or "在家" in prompt
        clinic = "诊室" in prompt
        if home != clinic:
            selected[key] = "home" if home else "clinic"
    return selected


def summary_scope(prompt: str, args: dict) -> dict:
    """Keep the requested interval and filters even when the model issued several narrow queries."""
    scope = dict(args)
    if not (SUMMARY.search(prompt) or VISIT.search(prompt)):
        return scope
    relative = re.search(r"(?:最近|近|过去|这|过去的)(一周|七天|一星期|三十天|两周|十四天|[0-9]{1,3}天)", prompt)
    if relative and not re.search(r"\d{4}-\d{2}-\d{2}", prompt):
        term = relative[1]
        days = int(term[:-1]) if term[0].isdigit() else {"三十天": 30, "两周": 14, "十四天": 14}.get(term, 7)
        scope.pop("start_date", None)
        scope.pop("end_date", None)
        scope["days"] = days
    elif VISIT.search(prompt) and not any(k in scope for k in ("start_date", "days")):
        scope["days"] = 30
    wanted = requested_measures(prompt)
    if len(wanted) == 1:
        metric = next(iter(wanted))
        scope["metric"] = metric
        scope.pop("context", None)
        if wanted[metric]:
            scope["context"] = wanted[metric]
        if scope.get("unit", "").lower() not in prompt.lower():
            scope.pop("unit", None)
    elif wanted or VISIT.search(prompt) or "测量记录" in prompt:
        for key in ("metric", "context", "unit"):
            scope.pop(key, None)
    return scope


def _number(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".")


def label(row: dict) -> str:
    return CONTEXTS.get(row.get("context"), "") + METRICS[row["metric"]]


def reading(row: dict) -> str:
    value = f"{_number(row['systolic'])}/{_number(row['diastolic'])}" if "systolic" in row else _number(row["value"])
    pulse = f"，心率 {_number(row['heart_rate'])} bpm" if row.get("heart_rate") else ""
    when = row["measured_at"]
    if "T" in when:
        when = datetime.fromisoformat(when).strftime("%Y-%m-%d %H:%M")
    return f"{when} · {label(row)} {value} {row['unit']}{pulse}"


def _questions(data: dict) -> list[str]:
    if not data["groups"]:
        return ["我接下来最需要记录哪些指标，怎么测、什么时候测？", "复诊时应该带哪些化验单、用药清单和症状记录？"]
    measures = {g["metric"] for g in data["groups"]}
    questions = []
    if measures & {"systolic", "diastolic"}:
        questions.append("我的血压测量方法和时段合适吗，还需要补哪些记录？")
    if measures & {"glucose", "hba1c"}:
        questions.append("我的血糖应该在哪些时段监测，个人目标和复查时间怎么定？")
    if measures & {"ldl", "hdl", "tg", "tc"}:
        questions.append("结合我的其他健康情况，血脂里要重点跟踪哪一项，何时复查？")
    if len(questions) > 2:
        return ["这几项指标里，现阶段我最需要优先关注哪一项，个人目标如何确定？",
                "血压、血糖的监测时段和血脂复查时间该怎样安排？"]
    questions.extend(["下次复诊前最需要补齐哪些记录？", "什么情况下需要提前联系您？"])
    return questions[:2]


def figures(data: dict, *, show_missing: bool = False) -> str:
    lines = [f"{data['start_date']} 至 {data['end_date']}（{data['timezone']}，共 {data['days']} 天）"]
    if not data["groups"]:
        return "\n".join([*lines, "所选范围内没有有效测量记录。"])
    lines.append(f"有效记录 {data['record_count']} 条。按有记录的日期等权计算日均值的平均，空缺不补零。")
    for group in data["groups"]:
        n, days = group["count"], group["days_recorded"]
        first = f"{group['first_date']} 日均 {_number(group['first'])}"
        last = f" → {group['last_date']} 日均 {_number(group['last'])}" if days > 1 else "，仅一天，无法判断趋势"
        prior = group["previous_mean"]
        previous = f"，上期均值 {_number(prior)}（{group['previous_days_recorded']} 天）" if prior is not None else ""
        lines.append(f"- {label(group)} · 均值 {_number(group['mean'])} {group['unit']}，"
                     f"{days}/{data['days']} 天有记录（{n} 次），缺 {data['days'] - days} 天。{first}{last}{previous}。")
    if show_missing and data["missing_days"]:
        lines.append("没有任何记录的日期　" + "、".join(data["missing_days"]))
    if any(g["previous_mean"] is not None for g in data["groups"]):
        lines.append(f"上期指 {data['previous_start_date']} 至 {data['previous_end_date']}。")
    return "\n".join(lines)


def visit_sheet(data: dict, profile: dict) -> str:
    """No chart interpretation, free-form profile notes, user identifiers, or made-up treatment."""
    concerns = "、".join(profile.get("conditions", [])) or "未填写"
    goals = "、".join(profile.get("goals", [])) or "请在就诊时补充最想解决的问题"
    qs = _questions(data)
    return (
        f"复诊记录单\n本人填写的健康情况　{concerns}\n这次想解决的问题　{goals}\n\n"
        f"监测记录\n{figures(data)}\n\n"
        "就诊前补充\n请带上近期化验单、实际用药清单和不适发生的时间。未记录不代表未测量。\n\n"
        f"想问医生\n1. {qs[0]}\n2. {qs[1]}"
    )


def progress(task: dict, today: date, *, suggestion: bool) -> str:
    lines = [f"{task['title']} · 截至 {today.isoformat()}"]
    counts = dict.fromkeys(["已完成", "明确跳过", "到期未记录", "今天待记录", "未到期"], 0)
    for step in sorted(task["steps"], key=lambda s: re.search(r"\d{4}-\d{2}-\d{2}", s["title"])[0]):
        day = date.fromisoformat(re.search(r"\d{4}-\d{2}-\d{2}", step["title"])[0])
        status = STATES.get(step["status"])
        if status not in ("已完成", "明确跳过"):
            status = "到期未记录" if day < today else "今天待记录" if day == today else "未到期"
        counts[status] += 1
        detail = step.get("result")
        suffix = f"（{detail}）" if detail and detail not in ("用户明确跳过", status) else ""
        lines.append(f"- {step['title']} · {status}{suffix}")
    lines.insert(1, "，".join(f"{k} {n} 次" for k, n in counts.items() if n))
    if suggestion:
        if counts["到期未记录"]:
            lines.append("下次可以只记一条最容易坚持的内容，再看看这个时段是否合适。是否调整由你决定。")
        else:
            lines.append("下次复盘时，可以一起确认目前的时段是否方便，再决定要不要继续。")
    return "\n".join(lines)
