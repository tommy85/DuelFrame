# DuelFrame

[Windows 安装包](https://github.com/tommy85/DuelFrame/releases/latest) · [Windows 使用说明](md-steam/desktop/README.md) · [English guide](docs/guide.en.md) · [Agent Ladder SDK 1.9.2](https://github.com/tommy85/ygoagent-ladder/releases/tag/sdk-v1.9.2)

DuelFrame 把 Master Duel 中本方可见的对局转换为 YGOPro 的单席消息。用同一个 Python 模型入口，可以回放训练样本、接入 Agent Ladder，也可以在获得授权的环境中测试 Master Duel。Windows App 负责观察游戏和执行动作，推理服务可以在本机或另一台受信任的机器上。

**使用范围**　请先在自有测试环境或双方同意的私人房间验证。排位测试需要事先取得 Konami 授权，并严格遵守授权范围。软件不会授予或核验授权。请始终保留人工接管能力。项目与 Konami 没有隶属关系。

[架构与私人服务](docs/architecture.md) · [给模型作者和 AI 的接入指南](docs/ai-integration.md) · [可运行的推理示例](examples/sdk_policy.py)

## Windows 快速安装

1. 在 [Releases](https://github.com/tommy85/DuelFrame/releases/latest) 下载 `DuelFrame-x64.msi`，双击安装后从桌面或开始菜单打开 DuelFrame。`DuelFrame-Server.zip` 是部署推理服务用的源码包。
2. 打开「连接设置」，填写推理服务地址，选择自己已有的离线规则引擎目录。该目录应包含 `masterduel_Data/Plugins/x86_64/duel.dll` 和配套的 `sim/Data/CardData`。程序会检查兼容版本。详情见[配置与构建](docs/windows.md)。
3. 游戏中选好卡组。在 App 选择模式、先后攻和输出方式，检查连接，开始监听。确认就绪后手动进入第一局。鼠标模式在游戏退到后台时暂停，回到前台时自动接续。**按 F8 停止操作与后续匹配**，本局请手动接管。

使用 Windows 远程桌面时，请保持连接到对局结束。断开连接可能使游戏停止响应，即使选择引擎直出，也可能因长时间无操作判负。交接远程桌面前请等双方都看到结算页。

Windows x64 安装包自带 Python 3.12、只读组件、鼠标控制和 YDK 导入。安装可以离线完成，无需另装 Python、Master Duel Extra Hand 或 MCP 服务。随程序启动的 `DuelFrame.Reader.exe` 以只读权限连接本机游戏，通过本机管道提供游戏界面与事件。客户端会在每局开始时传送本方实际主卡组和额外卡组。模型端无需手动匹配 YDK。

Windows 是客户端，推理服务可以另行部署。Room 和授权排位的鼠标模式可直接使用。引擎直出需要桌面插件及 MelonLoader .NET 6。点击「引擎直出」可检查现有游戏目录。经你确认，App 才会在已授权的环境中安装或修复插件。MSI 本身不会修改游戏目录。游戏、规则数据、模型和账号由用户自行准备。导出的原始日志含本方牌表与局面，分享前请检查隐私。

## 接入一个已有模型

在源码根目录准备 Python 3.10 或更新版本，建议使用独立虚拟环境。将 `cards.cdb` 换成本地 YGOPro 卡库路径，将示例路径换成模型文件或可导入的模块名。

```sh
python -m pip install .
python -m duelframe.room --cards cards.cdb --agent examples/first_action.py --record records
```

默认监听 `127.0.0.1:19441`。示例只返回第一个合法动作，用于检查连通性。推理服务调用 [标准 SDK](https://github.com/tommy85/ygoagent-ladder/blob/sdk-v1.9.2/ladder_sdk/README.md) 的 `choose(state)` 或 `open_seat(info).answer(messages)`。前者返回 `state.actions` 的下标，后者返回 YGOPro 的响应字节。无需第二种菜单或专用的模型接口。

Agent Ladder 和 DuelFrame 共用同一份 [SDK 1.9.2 发布包](https://github.com/tommy85/ygoagent-ladder/releases/tag/sdk-v1.9.2)。SDK 源码由 Agent Ladder 维护，DuelFrame 的推理服务直接依赖其 [Agent-Ladder-SDK-1.9.2.zip](https://github.com/tommy85/ygoagent-ladder/releases/download/sdk-v1.9.2/Agent-Ladder-SDK-1.9.2.zip)，校验值固定在 [pyproject.toml](pyproject.toml)。

离线安装推理服务时，请在 Python 3.10 或更新版本的环境中预装 `setuptools>=61`、`wheel` 和 `numpy>=1.23`。旧版 setuptools 可能把两个包都识别成 `UNKNOWN 0.0.0`。核对 [SDK 校验文件](https://github.com/tommy85/ygoagent-ladder/releases/download/sdk-v1.9.2/Agent-Ladder-SDK-1.9.2.zip.sha256)后，将 SDK ZIP 放在 DuelFrame 源码根目录，在该目录执行以下命令。

```sh
python -m pip install --no-index --no-build-isolation --no-deps Agent-Ladder-SDK-1.9.2.zip
python -m pip install --no-index --no-build-isolation --no-deps .
python -c "import ladder_sdk, duelframe; print(ladder_sdk.__version__, duelframe.__version__)"
```

其中 `ladder_sdk.__version__` 是推理接口版本，`duelframe.__version__` 是内部公共视图的格式版本。桌面端及 Python 发行包另有自己的软件版本。

跨机器部署请配置独立的 Room 密钥。服务端使用 `--key-file`，客户端在「连接设置」中填写同一密钥。请使用 HTTPS 或加密隧道。具体命令见[私人推理服务](docs/architecture.md#私人推理服务)。[Windows 构建说明](docs/windows.md)涵盖使用源码构建、打包及验证。客户端、跟随器、只读组件及插件源码均在本仓库。

## 单席输入与训练

跟随器在本地独立进程中重建对局。它使用本方实际牌表、公开事件、合法选项和回执，未知对手手牌或卡组保留为未定对象。影子引擎可以依照后来公开的证据校正先前的对象对应关系。影子引擎的工作内存及候选分支不会发送给模型。

SDK 1.9 系列保留卡号和原始效果描述编号。`MSG_MOVE` 固定长度的原因字置零，卡片查询移除 `QUERY_REASON` 和 `QUERY_REASON_CARD`。自行处理 YGOPro 训练录像时，先取得单席可见的消息，再用与推理端同一版本的 SDK 生成输入。1.9 使用 `public_message`。1.9.2 使用 `public_messages` 或每席独立的 `SeatHistory`，按输出重新计算标签位置。已经交给在线模型的消息无需再处理。

「投影 5」指 SDK 将单席消息整理成模型输入的第 5 版规则。SDK 1.9.2 默认使用这套规则，接入模型无需另开选项。它按手牌格整理同批公开的手牌，保留每张卡的格号与重复次数。触发效果的 127 标志保留，普通连锁窗口的提示计数不影响响应行号。

首次接入时，用 [SDK 字段手册](https://github.com/tommy85/ygoagent-ladder/blob/sdk-v1.9.2/ladder_sdk/API.md) 核对输入、合法动作和返回格式。用 `python -m ladder_sdk check --offline --agent examples/sdk_policy.py` 验证单席录像，再按[接入指南](docs/ai-integration.md)检查各类决策。

```sh
python -m duelframe.room.record records/GAME.jsonl.gz
python -m duelframe.room.verify client/GAME.jsonl.gz records/GAME.jsonl.gz
python -m duelframe.room.samples records/GAME.jsonl.gz --out input.json.gz --labels labels.json.gz
```

`room.record` 重算服务记录，`room.verify` 对照同一席的客户端和服务端文件，`room.samples` 分开写出 SDK 单席输入与回答标签。训练读取器应在每个问题处截断输入，只取已发生的消息，后续动作和终局属于未来信息。新版记录要求校验最后一次提问到终局的公开事件，即使这段时间没有可选操作。旧版记录可能缺少这段证据，核验结果中的 `sdk_through_end` 会标明是否核到终局。

双人对局使用 Room 格式。若 Windows 端同时导出了详细记录，可以把同一席的三份文件一起核对。

```sh
python -m duelframe.room.verify client/GAME.jsonl.gz records/GAME.jsonl.gz --steps client/GAME.steps.jsonl
```

保证服务、模型、逐帧复验与导出采用同一 SDK 包。SDK 1.9.1 可复验第 3、4 版投影，SDK 1.9.2 还支持第 5 版。`room.samples` 按本机 SDK 重新生成输入。

查看 `through_end` 和 `sdk_through_end`，分别确认影子和 SDK 都核到了终局。`steps` 汇总逐帧输入、输出、SDK 消息及回答。`matched` 表示观察到匹配的本地回执，`advanced` 表示游戏已经推进，客户端没有捕获到该次回执。一个模型回答可能需要多步界面操作。旧版记录若缺少回执参数，即使有匹配的操作，`payloads_checked` 也可能为零。

## 验证与边界

```sh
python -m unittest discover -s duelframe/tests
```

这里的单元测试可独立运行，无需游戏、模型或私人录像。跨引擎测试还需要匹配版本的本地规则文件。不同游戏可能把一次选择拆成不同数量的界面步骤。未公开的牌序、无法消歧的效果与版本差异仍会影响跟随。请以实际收到的菜单、响应和终局核验结果评估每局，不能从已通过的样本推出任意对局都能完成。

代码使用 [MIT 许可](LICENSE)。组件来源与运行依赖见[第三方说明](THIRD_PARTY_NOTICES.md)。
