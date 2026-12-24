# EverwellAgent

一个带健康侧栏的本地聊天助手，基于 [KoreAgent](KoreAgent/README.md) 修改。

平时照常聊天、查网页、处理文件。右边可以看今天的计划、记录血压和血糖、给自己设用药提醒。不想看时，点右上角收起。

![聊天窗口和右侧的个人健康记录，图中为虚构数据](docs/images/today.png)

## 在 Mac 上运行

[下载 Apple 芯片版](https://github.com/KrysT4L75/EverwellAgent/releases/download/v0.1.1/EverwellAgent-v0.1.1-macos-arm64.zip)，解压后双击 `启动慢病管理.command`。浏览器会打开本机页面。退出时在终端按 Control + C。运行包未经 Apple 公证。

聊天需要在左下角的「模型设置」里填自己的 DeepSeek API Key。手动记录、查内置资料、看趋势和设置用药提醒都能离线用。

在输入框写“每天晚上八点提醒我吃药”，核对时间后点「保存提醒」。提醒需要电脑唤醒、本机服务和页面保持运行。

## 从源码运行

```sh
cd KoreAgent
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
(cd desktop && npm ci --ignore-scripts && npm run build)
backend/.venv/bin/python -IB scripts/start_local.py
```

日常和健康对话各自保留历史与记忆。健康数据默认在 `~/.koreagent-next/care/`。使用模型时，当前对话及相关资料会发送给模型服务商。用药安排请按医嘱填写。

[使用说明](慢病管理使用说明.md) · [内置资料出处](验证/医学资料来源.md) · [开发与测试](验证/本机版测试.md)
