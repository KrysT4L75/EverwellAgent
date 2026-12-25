# Everwell

一个带健康侧栏的本地聊天助手。平时可以聊天、查网页、处理文件，右侧可以看计划、记血压和血糖、设置用药提醒。

![Everwell 聊天和健康侧栏，图中为虚构数据](docs/images/today.png)

## 在 Mac 上启动

安装 [Node.js](https://nodejs.org/)（20 或更高版本，含 npm）和 [uv](https://docs.astral.sh/uv/)。在仓库根目录运行下面的命令。

```sh
./start.command
```

首次启动会安装依赖、构建界面并打开[本机页面](http://127.0.0.1:8765/)。以后可以双击 `start.command`。在终端按 Control + C 退出。

聊天前，在左下角「模型设置」填入自己的 DeepSeek API Key。日常和健康对话各自保留历史与记忆，可以在输入框左下角切换。使用模型时，当前对话和相关资料会发给模型服务商。

手动记录、看趋势、查内置资料和设置提醒都可以离线用。到点提醒需要电脑唤醒、本机服务和页面保持运行。

[使用说明](docs/guide.md) · [内置资料出处](docs/sources.md)
