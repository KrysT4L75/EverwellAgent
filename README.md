# EverwellAgent

一个带健康侧栏的本地聊天助手，基于 [KoreAgent](KoreAgent/README.md) 修改。

平时照常聊天、查网页、处理文件。想看今天的计划、记血压和血糖，或者设个用药提醒，打开右侧的「我的健康」就行。

问一句“这周哪天还没记”，助手会查本机的计划和记录。日常和健康对话各自保留历史与记忆。默认自动分流，也可以在输入框左下角手动选择。

![聊天窗口和右侧的个人健康记录，图中为虚构数据](docs/images/today.png)

## 在 Mac 上运行

[下载 Apple 芯片版 v0.1.2](https://github.com/KrysT4L75/EverwellAgent/releases/download/v0.1.2/EverwellAgent-v0.1.2-macos-arm64.zip)，解压后双击 `启动慢病管理.command`。浏览器会打开本机页面。退出时在终端按 Control + C。运行包未经 Apple 公证。

聊天需要在左下角的「模型设置」里填自己的 DeepSeek API Key。手动记录、查内置资料、看趋势和设置用药提醒都能离线用。

输入“每天晚上八点提醒我吃药”，核对时间后点「保存提醒」。到点后自己点「已服」或「跳过」，以后可以在聊天里查登记情况。提醒需要电脑唤醒、本机服务和页面保持运行。

## 从源码运行

```sh
cd KoreAgent
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
(cd desktop && npm ci --ignore-scripts && npm run build)
backend/.venv/bin/python -IB scripts/start_local.py
```

健康数据默认保存在 `~/.koreagent-next/care/`。自动分流通常会多调用一次 DeepSeek。聊天时，当前对话及相关资料会发送给模型服务商。用药安排请按医嘱填写。

[使用说明](慢病管理使用说明.md) · [内置资料出处](验证/医学资料来源.md) · [开发与测试](验证/本机版测试.md)
