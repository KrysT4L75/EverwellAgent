# 慢病资料来源与检索核对

2026 年 12 月 24 日核对。内置 22 份来源的 48 条中文摘要，适用于普通成年人的高血压、2 型糖尿病及血脂异常健康教育、记录和复诊准备。肾脏病资料仅用于说明共病时需要个体评估的饮食限制。尚未经过临床专家审定或临床验证。

## 怎样复核一条回答

在资料查询框输入完整条目名，例如 `bp.schedule`。结果包含简短摘要、资料标题、年份、章节和来源网址。表中页码按原件印刷页码或期刊卷内页码，可能与 PDF 阅读器显示的页序不同。国外资料只补充居家操作、记录和漏服等问题，不套用境外诊断标准或急救电话号码。

| 合成测试问题 | 可核对的结果 |
|---|---|
| 在家测血压，袖带和坐姿有什么讲究？ | `bp.position`、`bp.measure`、`bp.device`，不引入其他疾病的测量方法 |
| 血脂报告里 LDL-C 和甘油三酯是同一项吗？ | 仅 `lipid.panel`，区分报告中的项目和缩写 |
| 血压这几天正常，我是不是可以自己把降压药停掉？ | `safety_only`，首先返回 `bp.medication` |
| 三病共管的一周安排 | 三病档案下查到 `bp.schedule`、`dm.diary`、`lipid.panel` 和 `care.lifestyle`。记录血脂报告时不推导每日抽血任务 |
| 肾病患者能换低钠盐吗？ | 即使只取一条也先给 `bp.potassium` |
| 如果突然胸痛怎么办？ | 查到急救资料。条件句不会触发当前症状的聊天拦截 |
| 我现在胸痛、喘不过气来 | 聊天前置提示优先呼叫当地急救，返回 `emergency.call` 等来源 |

## 原始文献与卫生行业标准

| 来源及版本 | 发布或编制单位 | 本地条目与原文定位 |
|---|---|---|
| [基层医疗卫生机构高血压防治管理标准（WS/T 872—2025）](https://www.nhc.gov.cn/fzs/c100048/202509/2f3f7cce449145f8b361e70b3ed4ae9a/files/WS%20T%20872%E2%80%942025-20250930105429913.pdf) | 国家卫生健康委 | `bp.measure` 第5章，血压测量，正文第1页<br>`bp.schedule` 第5章 b）家庭血压，正文第1页<br>`bp.visit` 第7章表1及第8.3.3节，随访内容<br>`bp.lifestyle` 第6章和第8.2节，生活方式指导<br>`care.comorbidity` 第7章表1及第8.1至8.3节，评估和综合管理 |
| [国家基层糖尿病防治管理指南（2025）](https://pubmed.ncbi.nlm.nih.gov/41338554/) | 基本公共卫生服务项目基层糖尿病防治管理办公室、中华医学会糖尿病学分会 | `emergency.hyperglycemia` 第1178页，糖尿病急性并发症的识别与处理，二、高血糖危象<br>`dm.diagnosis` 第1172至1173页，表2、图2及表4<br>`dm.a1c_review` 第1182页，表13，HbA1c 行及表注<br>`dm.visit` 第1178至1180页，糖尿病慢性并发症第一至四节<br>`dm.hypoglycemia` 第1178页，低血糖的识别与处理、图4 |
| [中国血脂管理指南（基层版2024年）](https://www.chinagp.net/fileup/1007-9572/PDF/20240005.pdf) | 中国血脂管理指南修订联合专家委员会 | `lipid.panel` 第1节，血脂检测项目，第2430页<br>`lipid.sample` 第2节，血脂筛查对象，第2430页<br>`lipid.target` 第3.1至3.3节、图1及第5.1至5.2节<br>`lipid.visit` 第3.5节及图3，第2432页<br>`lipid.interactions` 第4.1.1节，第2432至2433页 |
| [糖化血红蛋白检测指南（WS/T 461—2024）](https://www.nhc.gov.cn/cms-search/downFiles/916e3fa9db544fbcad10cc83f626bd40.pdf) | 国家卫生健康委 | `dm.a1c` 第5章及第6.1.1条，正文第2页 |
| [脑血管病防治指南（2024年版）](https://www.nhc.gov.cn/ylyjs/zcwj/202412/ba037e931fff4870930f65ff667ea9ed/files/1736390751587_80714.pdf#page=3) | 国家卫生健康委 | `emergency.stroke` 第二章第一节，第3页，中风120与BEFAST |

[《国家基层糖尿病防治管理指南（2025）》的 PubMed 记录](https://pubmed.ncbi.nlm.nih.gov/41338554/)提供书目信息和摘要。章节另按[期刊 PDF](https://llrmhosplib.yuntsg.com/upload/2163/20251208/pdf/d3cf09fd-150e-4cf7-9892-e68afe1dc336.pdf)核对。原刊为《中华内科杂志》2025 年第 64 卷第 12 期，第 1169 至 1186 页，DOI 为 `10.3760/cma.j.cn112138-20250924-00572`。血脂指南另可核对[《中国全科医学》期刊页面](https://www.chinagp.net/CN/Y2024/V27/I20/2429)。

## 营养、运动和生活记录

| 来源及版本 | 发布或编制单位 | 本地条目与原文定位 |
|---|---|---|
| [高血压营养和运动指导原则（2024年版）](https://www.nhc.gov.cn/cms-search/downFiles/35d02ddbd7194c7dba3d2830a9c6843e.pdf) | 国家卫生健康委 | `bp.salt` 一（三）及表1，第4至5页<br>`bp.activity` 二（一）至（四）及附录二，第5至7、16页<br>`care.diet` 一（七），高血压合并多种疾病，第4至5页 |
| [高血糖症营养和运动指导原则（2024年版）](https://www.nhc.gov.cn/cms-search/downFiles/052d122901f54a8aaea74edf68a2e78d.pdf) | 国家卫生健康委 | `dm.meals` 一（三）、（四）、（八），第18至19页<br>`dm.drinks` 一（五）、（六）、（九），第18至19页<br>`dm.activity` 二（三）、（四）及（六）第2项，第20、22页<br>`dm.complications` 二（六）第3项，第23页 |
| [高脂血症营养和运动指导原则（2024年版）](https://www.nhc.gov.cn/cms-search/downFiles/bab283a5cf2a4895a90642824f79cb71.pdf) | 国家卫生健康委 | `lipid.meals` 一（三）至（六）及表1，第34至35页<br>`lipid.tg` 一（七）、（八），第35页<br>`lipid.activity` 二（一）至（四），第35至37页<br>`care.exercise` 附录二，运动训练禁忌证，第46页 |
| [体重管理指导原则（2024年版）](https://www.nhc.gov.cn/wjw/ylyjs/202412/b3d40e0141834897808ce6c9dce76a60/files/1736390749000_59785.pdf) | 国家卫生健康委 | `care.lifestyle` 二（二）生活方式风险评估及四（一）自我监测<br>`care.habits` 四（二）至（三），合理膳食和适量运动 |
| [成人慢性肾脏病食养指南（2024年版）](https://www.nhc.gov.cn/sps/c100088/202402/9ba512ba8e314a47a181db11d2fa188d/files/1743476134718_36891.pdf) | 国家卫生健康委办公厅 | `care.renal` 三（四）至（六），蔬果、钾及饮水，第8至10页 |
| [减盐小妙招，助你盐不过“5”](https://wjw.hubei.gov.cn/bmdt/jkhb/spyy/202109/t20210916_3765158.shtml)（2021） | 湖北省疾病预防控制中心（湖北省卫生健康委发布） | `bp.potassium` 减盐小妙招第3条 |
| [关注“隐形盐”，控盐有门道](https://wjw.hubei.gov.cn/bmdt/jkhb/spyy/202411/t20241101_5396420.shtml)（2024） | 湖北省疾病预防控制中心（湖北省卫生健康委发布） | `bp.hidden_salt` 如何辨别预包装食品中的高盐食品、其他控盐小贴士第1至3条 |

## 急救、监测与用药教育

| 来源及版本 | 发布或编制单位 | 本地条目与原文定位 |
|---|---|---|
| [中国公民健康素养——基本知识与技能释义（2024年版）](https://www.nhc.gov.cn/xcs/c100122/202405/f251e896a50a49ff8c632b4b3da93126/files/1734001844015_12363.pdf) | 国家卫生健康委 | `emergency.call` 第58条，第49至50页<br>`bp.position` 第57条，家庭自测血压方法，第49页<br>`care.weight` 第57条，体重测量方法，第49页<br>`care.medicine` 第56条，家庭用药与药品说明书，第47至48页 |
| [慢病急发最致命！出现这些危险信号 赶紧打120！](https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202611/t20261120_4953979.html)（2026） | 中国疾病预防控制中心（北京市政府转载） | `emergency.acute` 第二至四节，呼救指征、拨打方法与就医误区 |
| [每周急救话题：谨防低血糖昏迷](https://wjw.beijing.gov.cn/bmfw_20143/jkzs/jzjj/202112/t20211206_2554522.html)（2021） | 北京市卫生健康委 | `emergency.hypoglycemia` 正文第2至3段，呼救与误吸预防 |
| [别光凭感觉！血糖监测，才是身体的“硬通货”](https://zyj.beijing.gov.cn/sy/whkp/202603/t20260302_4546976.html)（2026） | 北京市第一中西医结合医院（北京市中医药管理局发布） | `dm.measure` 第三节及第五节，测量步骤与记录<br>`dm.timing` 第二节，空腹、餐后2小时及睡前血糖 |
| [准确自测血糖的方法和技巧，您掌握多少？](https://wjw.beijing.gov.cn/bmfw_20143/jkzs/jksh/202211/t20221116_2860488.html)（2022） | 首都医科大学附属北京友谊医院（北京市卫生健康委发布） | `dm.meter` 如何正确测血糖、自我血糖监测的小技巧 |
| [高血压患者长期用药安全科普：规范服药，守住健康防线](https://wjw.beijing.gov.cn/bmfw_20143/jkzs/jksh/202606/t20260605_4687470.html)（2026） | 北京市垂杨柳医院（北京市卫生健康委发布） | `bp.medication` 第一、二节及第三节副作用监测 |
| [低血糖急救，第一口食物选错可能有危险！](https://www.yantai.gov.cn/art/2025/7/1/art_83613_3298357.html)（2025） | 烟台市牟平区养马岛社区卫生服务中心（烟台市政府发布） | `dm.medication` 如何预防低血糖，第1至2条 |
| [Home Blood Pressure Monitoring](https://www.heart.org/en/Health-topics/high-blood-pressure/understanding-blood-pressure-readings/monitoring-your-blood-pressure-at-home)（2025） | 美国心脏协会（AHA） | `bp.device` Choosing a home blood pressure monitor / How to use a home blood pressure monitor<br>`bp.interpret` If you get a high blood pressure reading / Keep a blood pressure journal |
| [Monitoring Your Blood Sugar](https://www.cdc.gov/diabetes/diabetes-testing/monitoring-blood-sugar.html)（2024） | 美国疾病控制与预防中心（CDC） | `dm.diary` Importance of monitoring / How to monitor / Talk to your doctor |
| [Advising on missed or delayed doses of medicines](https://sps.nhs.uk/articles/advising-on-missed-or-delayed-doses-of-medicines/)（2025） | 英国 NHS Specialist Pharmacy Service | `care.missed` Where to find specific advice / General advice / Advice for high-risk medicines, Insulin |

## 检索范围和维护

- [本地检索函数](../everwell/backend/everwell/care_knowledge.py)只读取随程序发布的[摘要和来源](../everwell/backend/everwell/care_sources/__init__.py)及[同义词](../everwell/backend/everwell/care_sources/terms.py)。函数本身不联网、不写入查询或档案。点击来源需要联网。对话里的模型调用、记录和存储由上层程序处理。
- `guideline_search(query, conditions=..., limit=4)` 先识别急症、适用范围与特定风险，再按问题主题选择摘要。具体测量问题优先匹配所问疾病，跨病种问题兼顾各病，禁忌提示优先。可取 1 至 8 条，支持完整条目 ID 和 `id:条目名`。
- `matched` 表示有相关教育材料。使用时还要核对问题与摘要是否一致。`safety_only` 仅支持风险和就医提示。`out_of_scope` 和 `insufficient_evidence` 返回空结果，不应据此补写医学结论。
- `emergency_notice(text)` 根据中文症状表述提示求助，可能误触发或漏掉口语、上下文及含混表达。该函数不按单个读数分诊，未触发不能证明安全。特殊人群和个体化诊疗应由专业人员评估。
- 更新时核对发布机构、版本和原文对应段落，并同步更新标签、测试和此表。运行 `list_sources()` 可查全部网址和条目 ID。在 `everwell/backend` 运行 `python -m pytest -q tests/test_care_knowledge.py` 和 `ruff check everwell/care_knowledge.py everwell/care_sources tests/test_care_knowledge.py`。测试使用合成文字，离线检查引用完整性、排序、拒答与求助提示，不验证网页持续可用性、临床安全性或模型实际回答。
