# 把推理模型接到 DuelFrame

本文供模型作者及替作者接入模型的编程助手使用。先在本机验证 agent，再连接授权的游戏客户端。接口由 Agent Ladder 的 `ladder_sdk` 提供。Windows 程序只需要知道推理服务的地址和密钥。

## 先选一个入口

| 已有模型接收的输入 | 实现的函数 | 模型的输出 |
| --- | --- | --- |
| 局面、可见信息和合法动作 | `choose(state)` | 本次 `state.actions` 的整数下标 |
| 已经有 YGOPro 消息解析器 | `open_seat(info)` 返回实现 `answer(messages)` 的对象 | 这次提问的 YGOPro 响应 `bytes` |

两个入口挑一个即可。模块同时提供两者时，SDK 优先打开独立的席位对象。把本局的状态放在该对象中，尤其是同一模型进程同时处理多局时。允许多个席位共用只读权重。

先阅读 [SDK 推理示例](../examples/sdk_policy.py)。它把每个候选编码成一行，给每行打分，检查维度和非有限分数，最后返回原列表中的下标。例子的手工权重只用于演示。接入真实模型时将 `Model.score` 换成一次前向，同时检查训练样本生成器使用相同的字段、单位、候选顺序和掩码。模型只接受固定长度输入时，按模型定义处理长列表，始终保存到原列表的索引映射。不要丢掉超长列表里可以宣言的合法卡名。

```python
def choose(state):
    features = encode(state)
    scores = model.score(features)
    if len(scores) != state.n or not state.n:
        raise ValueError("Expected one score per legal action")
    return max(range(state.n), key=lambda i: float(scores[i]))
```

这里的 `encode` 和 `model` 由模型作者提供。返回值必须是 Python `int`。如果使用 NumPy 或 PyTorch 的 `argmax`，先把结果转换为 `int`。有些动作没有卡号或文字。`desc` 是原始效果描述编号，`effect` 只是拆出的短编号。保留位置、所属玩家和候选索引，特别是同名墓地目标。选格、选卡和选项的含义都由当前问题决定。

## 训练和推理读同一份信息

- **可见范围**。训练时先按玩家分发消息。模型不接触另一席位的录像、对方牌表、未公开的牌、影子工作区或未来回复。环境卡池只用于解释规则和生成合法候选。
- **逐局处理**。在线接口已经按 SDK 版本处理消息。离线的 SDK 1.9 使用 `public_message`。1.9.2 的新样本用 `public_messages`，或为每局每席创建一个 `SeatHistory`，在结束时取出 `finish()` 的尾部。以处理后的提问重新索引标签。记录已经处理过时，先检查生成格式，避免重复处理。
- **历史中的展示**。1.9.2 的 `state.reveals` 给出上次调用以来的新展示，包含没有操作的只读面板。每条只写入历史一次。`state.public_code(i)` 在前向时查询当前候选，此函数不发网络请求。原始候选带有公开卡号时直接返回该卡号。候选被遮蔽且未展示、位置已经洗混或存在歧义时得到 0。展示 A、A、B 后盲选一张并不揭示是哪张入手。
- **多次选择**。一次选三张可能有多次 `choose`。每次重新读取 `state.actions`、`state.n` 和 `state.extra["round_index"]`。标记为 `finish` 的完成动作与取消、否定、放弃响应有不同语义。只按训练端相同的规则屏蔽动作，并保留每个选择所需的合法出口。
- **消息接口**。`info` 提供当前席位以及本方 `main`、`extra`。每次 `answer` 获取自上次回答以来的 `(msg, body)` 列表，最后一项是本次问题。返回一个非空的二进制响应。最后一问之后仍可能有公开事件，结算信息可由可选的模块级回调 `game_over(result)` 接收。

## 先离线检查

在仓库根目录激活部署使用的 Python 3.10 或更新版本的虚拟环境。联网时执行 `python -m pip install .`，固定版本和下载摘要见 [pyproject.toml](../pyproject.toml)。离线安装会使用当前环境的构建工具。先用 `python -m pip show setuptools wheel numpy` 确认已安装 `setuptools>=61`、`wheel` 和 `numpy>=1.23`。如果包名显示为 `UNKNOWN 0.0.0`，请检查当前环境的 setuptools 版本。将已核对摘要的 [SDK 1.9.2 发布包](https://github.com/tommy85/ygoagent-ladder/releases/tag/sdk-v1.9.2)放在当前目录后执行以下命令。

```sh
python -m pip install --no-index --no-build-isolation --no-deps Agent-Ladder-SDK-1.9.2.zip
python -m pip install --no-index --no-build-isolation --no-deps .
```

安装完成后检查版本和模型入口。

```sh
python -c "import ladder_sdk; print(ladder_sdk.__version__)"
python -m ladder_sdk check --server= --cards cards.cdb --agent examples/sdk_policy.py
```

这里的 `--server=` 显式清空天梯 URL，兼容 1.9 和 1.9.2。把 `cards.cdb` 换成本机卡库路径。SDK 1.9.2 使用内置录像时可以省略 `--cards`，也可以用 `--offline` 代替 `--server=`，还可以单独检查一个决策、列出所有独立场景，或连同宣言卡名所需的本机数据库运行全套。将文件名改为自己的 agent 和卡库路径。

```sh
python -m ladder_sdk check --list-cases
python -m ladder_sdk check --case options --case chain-order --case race --case rock-paper-scissors --agent examples/sdk_policy.py
python -m ladder_sdk check --scenarios --cards cards.cdb --agent examples/sdk_policy.py --json
```

收到错误时先按报告中的接口、消息类型、回调位置、预期和实际输出定位。专项检查验证当前问题的返回值，录像验证跨步骤状态能持续解析。它们不能说明策略一定能获胜。

## 部署和复验

同一 Python 环境可直接运行模型和服务。

```sh
python -m duelframe.room --cards cards.cdb --agent examples/sdk_policy.py --record records
```

如果模型依赖与 Room 的环境不同，用两个进程。终端一在 DuelFrame 环境启动服务。

```sh
python -m duelframe.room --cards cards.cdb --sdk-port 19442 --record records
```

终端二在同一台主机的模型环境运行 [SDK 工作进程](../examples/sdk_worker.py)。该进程只需要同一版本的 SDK 和模型自身依赖。确认输出中已有席位登记，再让 Windows 连接。工作进程不需要 Room 密钥。

```sh
python examples/sdk_worker.py --server http://127.0.0.1:19442 --agent examples/sdk_policy.py
```

默认 `pip install .` 固定使用 1.9.2 发布包。请让服务、独立模型进程、复验与导出环境使用同一份包。1.9 服务遇到 1.9.2 的新消息投影时会省略不支持的逐帧 SDK 诊断。SDK 1.9.1 可复验第 3、4 版投影，SDK 1.9.2 还支持第 5 版。`room.samples` 使用导出机安装的 SDK 重新生成样本。

Windows 端仍连接 `http://127.0.0.1:19441`。远程部署见[私人推理服务](architecture.md#私人推理服务)。服务按游戏里的本方牌表分配席位，无需在服务器上手动挑选同名 YDK。

在私人房间完成一局后，按照[录像复验步骤](../README.md#单席输入与训练)核对同一席位的客户端记录、服务端记录和逐帧日志。检查 `through_end`、`sdk_through_end`、终局原因及实际动作。即使影子跟到终局，因无操作超时的对局也不能证明输出正常。
