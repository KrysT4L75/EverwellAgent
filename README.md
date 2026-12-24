# EverwellAgent

在自己的电脑上记录指标、安排一周的生活计划、准备复诊。第一版面向同时关注高血压、2 型糖尿病或血脂异常的成年人，按一人一份档案设计。

**[下载 Apple 芯片 Mac 本机版](https://github.com/KrysT4L75/EverwellAgent/releases/download/v0.1.0/EverwellAgent-v0.1.0-macos-arm64.zip)**　·　[使用说明](慢病管理使用说明.md)　·　[资料与章节](验证/医学资料来源.md)　·　[验收记录](验证/慢病管理联调验收.md)

![今日概览中的监测记录、饮食计划和常用入口，数据为虚构示例](docs/images/today.png)

## 开始使用

解压后双击 **启动慢病管理.command**，保留终端窗口。界面在本机浏览器打开。无需创建账号，也可以先不填健康档案。退出时回到终端按 Control + C。本机包未经 Apple 公证，若设备限制运行，可按下方说明从源码启动。

| 你想做的事 | 入口 | 需要模型吗 |
| --- | --- | --- |
| 手工录入、更正、撤销或补记 | 今日概览 → 记录指标 | 不需要 |
| 比较近 7 天、近 30 天，查看某一天或生成复诊单 | 指标记录 | 不需要 |
| 查测量方法、饮食限制和原始出处 | 指南查询 | 不需要，打开外部原文需联网 |
| 制定计划、讨论调整、用自然语言记账 | 健康对话 | 需要 |
| 接受计划、逐日打卡、主动跳过 | 我的计划 | 不需要 |
| 对话复盘和一次性定时复盘 | 我的计划 → 现在复盘或安排一次复盘 | 需要，定时复盘还需服务运行 |

在「模型设置」填入 DeepSeek API Key 后，可以直接说“我这周很忙，每天睡前只想整理已经测过的家庭血压，帮我做一个七天计划，不设置提醒”。核对日期、动作和完成标准后再接受。临时改两天的时段只改这两天。想让新计划长期采用另一个时段，明确提出并到「档案与偏好」确认即可。

慢病区使用 [DeepSeek V4.1 Flash 1214](https://api-docs.deepseek.com/zh-cn/) 对应的官方模型名 `deepseek-flash`，关闭思考模式。别名随服务商升级，无法固定永久快照。健康对话、自动复盘会把相关对话、档案、偏好和工具结果发往 DeepSeek 并产生 API 费用。已有密钥不会随本机包分发。

## 管理和记录如何分开

- **计划**只记录是否执行。已完成、明确跳过、到期未记录和未来步骤分别显示。接受计划不自动安排提醒，定时复盘另行确认。
- **健康记录**保留原始日期、单位和场景。血压可附带同次心率。血糖区分空腹、餐后和随机。血脂区分 LDL-C、HDL-C、TC、TG。更正与撤销追加新版本，统计只看有效版本。同日多次先求日均，再按有记录的日期等权平均。
- **长期偏好**只接收明确要求记住的内容。待确认时仍使用原有偏好。打卡、测量和临时安排不会自动变成长期记忆。
- **资料**来自 22 份来源的 48 条中文摘要。内置检索按同义词、主题、病种和共病限制匹配，返回出处和章节。资料不足时说明限制，药物调整问题保留安全提示。手动查询在本地完成。
- **通用工作**经侧栏切换。两个工作区有各自的会话、任务、记忆、事件通道和数据库。它们共享本机进程与 DeepSeek 凭据。慢病工具中没有终端、通用文件浏览、网页搜索或电脑控制。旧版通用区的数据保留原位。

| 每天跟踪进度 | 在家查资料 |
| --- | --- |
| ![计划](docs/images/plan.png) | ![指南查询](docs/images/guides.png) |

[查看复诊单示例](docs/images/visit.png)。截图均为虚构档案。

## 从源码启动

本项目沿用 [KoreAgent](KoreAgent/README.md) 的 Host、SQLite、任务、审批、记忆和桌面框架。源码保持在 `KoreAgent/`，便于独立检查慢病适配。建议使用 Python 3.12 和 Node.js 20 以上版本。以下命令适用于 macOS 或 Linux。从仓库根目录执行。

```sh
cd KoreAgent
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
cd desktop
npm ci --ignore-scripts
npm run build
cd ..
backend/.venv/bin/python -IB scripts/start_local.py
```

源码版可以通过 `KORENEXT_DEEPSEEK_API_KEY` 环境变量提供密钥。请使用系统凭据库或进程环境，避免把密钥写进文件和命令历史。默认慢病目录为 `~/.koreagent-next/care/`。自定义 `KORENEXT_DATA_DIR` 时，慢病数据在其 `care/` 子目录。保留原桌面端及通用助手的配置方式。

### 开发入口

| 位置 | 作用 |
| --- | --- |
| [care.py](KoreAgent/backend/kore_next/care.py) 和 [server.py](KoreAgent/backend/kore_next/server.py) | 健康工作区、偏好和模型配置，独立的 `/rpc/care` 与 `/rpc` |
| [care_tools.py](KoreAgent/backend/kore_next/care_tools.py)、[care_checks.py](KoreAgent/backend/kore_next/care_checks.py) | 工具范围、操作确认、回执核对和有上限的重试 |
| [日常管理技能](KoreAgent/backend/kore_next/skills/chronic-care/SKILL.md) 与 [复诊技能](KoreAgent/backend/kore_next/skills/visit-review/SKILL.md) | 何时提问、记录、计划、复盘和检索 |
| [care_plans.py](KoreAgent/backend/kore_next/care_plans.py)、[health.py](KoreAgent/backend/kore_next/health.py) 与 [care_reports.py](KoreAgent/backend/kore_next/care_reports.py) | 计划状态、日志版本、统计和复诊单 |
| [care_knowledge.py](KoreAgent/backend/kore_next/care_knowledge.py) 和 [care_sources](KoreAgent/backend/kore_next/care_sources) | 本地检索、来源元数据与急症提示 |
| [桌面界面](KoreAgent/desktop/src/care) 与 [启动器](KoreAgent/scripts/start_local.py) | 患者首页、表单、趋势、打印、对话与本机回环服务 |

测试和打包方式见[验收记录](验证/慢病管理联调验收.md)。请只提交代码和虚构样例，避免把个人健康数据、密钥或运行日志上传到仓库。

## 使用边界

这是个人健康记录和健康教育工具。内置资料未做临床审定，中文规则可能漏掉或误解症状。不能依靠软件进行分诊、持续监测、诊断、开药或调整剂量。遇紧急情况应直接寻求当地急救，不要等待模型回复。
