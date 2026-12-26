# Everwell 0.2.0

一个带健康侧栏的本地聊天助手。平时可以聊天、查网页、处理文件，右侧可以看计划、记血压和血糖、设置用药提醒。

![Everwell 聊天和健康侧栏，图中为虚构数据](docs/images/today.png)

## 在 Windows 上启动

首次从源码安装需要 Python 3.12（含 py 启动器）、Node.js 20 或更高版本和 npm。双击根目录的 `start-web.cmd`，或在仓库根目录运行

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\everwell\scripts\start.ps1 -Web
```

本机页面使用 [127.0.0.1:8766](http://127.0.0.1:8766/)。保留服务窗口，按 Ctrl + C 退出。已有虚拟环境和最新构建时，浏览器版可直接启动。不加 `-Web` 保留原有 Electron 开发启动方式。

## 试用双模型健康对话

在「健康对话」输入框下方可选「DeepSeek API」「本机 Qwen 4B」或「按任务分配」。本机模型只负责简单的体重、血压和血糖记录。使用 API、偏好、快速计划和手动录入无需安装 Qwen。

Windows 上双击 `start-model-demo.cmd`，用临时档案体验两种模型。请只填模拟数据。演示用的 Qwen 权重和独立推理环境需另行准备，仓库不含模型、训练数据和密钥。详见[双模型演示与接入说明](docs/model-demo.md)。

## 先试试个人偏好

在输入框左下角选「健康对话」，发送“请记住，以后回答简短一点，先说结论”。再试“我一般午休记录饮食”。前者会给出可撤销的回执，后者可以在聊天里选择是否采用。「我的计划」可离线创建三天记录计划，试用基于两次调时段的建议。

[三分钟演示、验证命令与面试说明](docs/personal-memory.md)

## 在 Mac 上启动

安装 [Node.js](https://nodejs.org/)（20 或更高版本，含 npm）和 [uv](https://docs.astral.sh/uv/)。在仓库根目录运行下面的命令。

```sh
./start.command
```

首次启动会安装依赖、构建界面并打开[本机页面](http://127.0.0.1:8766/)。以后可以双击 `start.command`。在终端按 Control + C 退出。

需要自由对话时，在左下角「模型设置」填入自己的 DeepSeek API Key。日常和健康对话各自保留历史与记忆，可以在输入框左下角切换。使用模型时，当前对话和相关资料会发给模型服务商。

手动记录、看趋势、查内置资料和设置提醒都可以离线用。到点提醒需要电脑唤醒、本机服务和页面保持运行。

[使用说明](docs/guide.md) · [内置资料出处](docs/sources.md)
