# 用本地牌表做离线回归

在 DuelFrame 源码根目录运行。准备配对只需要本地 YDK 和已安装依赖的 Python。生成对局和重放影子需要自备受支持的游戏规则文件、Windows x64 Python 3.12，Linux 上还需 Wine。用 SDK 决策时另需本地策略文件、对应的 `cards.cdb` 和策略本身的依赖。服务只监听本机回环地址。程序不会读取游戏账号、操作客户端或上传记录。

## 一次生成 100 × 100 个配对

```sh
python -m duelframe.regression prepare out/wine100 --ydk decks
python -m duelframe.regression list out/wine100 --smoke
```

把 100 份 YDK 放在一个目录中。也可以用 `--size 2` 等选项准备更小的测试集。程序按文件名排序，保存原始 YDK、MD 牌表、校验值和 `matrix.json`。复现时使用这份目录，避免改名导致序号变化。主卡组和额外卡组保留次序，忽略备选区。配对固定由第一席先攻，覆盖同一副牌的镜像对局，忽略 YDK 的先后攻偏好。工具检查卡号和牌表长度，比赛禁限规则需另行校验。

默认从种子 6000000 开始。第 i 个种子让序号 i mod 100 的卡组先攻，对手序号是先攻序号加 50，再加 37 乘以 i 除以 100 的整数商，最后对 100 取模。i 从 0 开始。每 100 局覆盖全部先攻方和后攻方。全部 10000 局中每个有序配对恰好出现一次。

## 保留旧种子并追加牌表

把新增 YDK 单独放在一个目录。下面的示例把 50 副新牌追加到一份完整的 100 副配对表。

```sh
python -m duelframe.regression extend out/wine150 --from out/wine100 --ydk more-decks
python -m duelframe.regression list out/wine150 --added
```

旧目录保持原样。新目录只复制牌表和构筑信息，保留此前每个种子的双方顺序，不继承任何对局或通过记录。程序按文件名排序追加新牌，忽略次序和异画后重复的构筑会被拒绝。100 副扩到 150 副时，前 10,000 个种子不变，随后按 150 副的轮转顺序跳过两席都是旧牌的配对，依次分配 6,010,000 到 6,022,499。全部 22,500 局各有唯一的有序配对。

`--added` 可用于 list、generate 和 replay，选出涉及最近一批新增牌表的 12,500 局。`--smoke` 会从各阶段的首轮取样，让每副牌在两席都至少出现一次。再次追加时，用完整配对表作为 `--from` 的输入。

## 从 150 副扩到 200 副

```sh
python -m duelframe.regression extend out/wine200 --from out/wine150 --ydk more-decks-2
python -m duelframe.regression list out/wine200 --added
```

前 22,500 局保留原种子和座次。新增的 17,500 局覆盖至少一席使用新牌表的配对，合计 40,000 局。固定种子可复现起手，策略改变仍可能产生新的走法。验证修复时要保留原始录像，另建目录重打。

## 每份构筑配一个不同对手

如果有几千份牌表，可以用 `prepare-pairs` 生成局数等于牌表数的清单。以 6,400 份为例，使用 6,100,000 到 6,106,399 号种子，来源牌表在相邻局交替先后攻。每份牌表各当一次来源和一次对手，合计先后攻各一次。每一对文件只相遇一次。

```sh
python -m duelframe.regression prepare-pairs out/sample6400 --ydk collection
python -m duelframe.regression list out/sample6400
```

文件按文件名排序，首份编号为 `d0000`。清单每行依次给出种子、来源、对手和来源是否先攻。两组轮转分别使用偶数和奇数序号。每组至少三份，才能避免反向重赛。配对时会排除忽略顺序和异画后相同的构筑。

可以另外提供 `--metadata entries.json`。该文件为按相同顺序排列的 JSON 数组，每项带有唯一字符串 `sourceID` 和主题字符串 `label`，例如 `{"sourceID":"build-7","label":"theme-a"}`。提供主题时还会排除同主题内战。省略时用文件名去掉扩展名作为这两项。复现旧清单需保留原始文件名顺序和这两项。程序按来源标识确定固定的插入顺序。若有一份无法插入两份均可对战的构筑之间，会在创建输出目录前报错。

两种清单都使用下面的 `generate` 和 `replay`。单对手模式的 `--smoke` 包含整份清单，`--pair` 按来源、对手筛选。只需抽查时可指定 `--seed 6100000 --seed 6100001`。此模式没有追加阶段，`extend` 和 `--added` 只用于完整矩阵。生成过程仅使用本地牌表，不下载或提交测试集。

## 在本机生成记录

先用示例策略验证环境。将路径换成自己的本地目录。Linux 示例假定 Wine 的 Z 盘映射到宿主机根目录。

```sh
python -m duelframe.regression generate out/wine100 \
  --game /path/to/game --wine /path/to/wine --python /path/to/python.exe \
  --agent examples/first_action.py --cards /path/to/cards.cdb \
  --seed 6000052 --out out/sample
```

Windows 上直接使用 Windows Python，省略 `--wine` 和 `--python`。游戏目录下应有 `masterduel_Data/Plugins/x86_64/duel.dll` 和对应的规则资源。策略可替换为本机支持的 SDK 策略。每局独立启动两席，记录目录内的 `games` 保存规则引擎输入、回答与终局，`sdk` 保存两席分别收到的消息和回答。每席影子只接受本方牌表和当前已收到的事件。

直接使用 `tools/mf_runtime_md_engine.py` 的 `room` 模式连接本机推理服务时，驱动会像 Windows App 一样分别检查每席的卡组。单端口运行需要 SDK 同时接待两席，启动 SDK 客户端时加 `--parallel 2`。服务允许从客户端接收卡组时，每席只提交自己无序的主卡组和额外卡组。第一个对局帧携带这份牌表，之后只带卡组摘要。固定注册卡组的服务仍按摘要匹配。固定起手和牌堆顺序留在发牌端。

只验证引擎时可用 `--random` 替代 `--agent` 和 `--cards`。该模式使用种子加 1753 初始化内置选项生成器，不产出 SDK 日志。策略不同、模型版本不同、牌表或游戏版本变化都可能改变对局走向。固定原局回放和按种子重打是两种独立测试。

## 回放与定位

```sh
python -m duelframe.regression replay out/sample --check files --out out/files.jsonl
python -m duelframe.regression replay out/sample --check sdk --out out/sdk.jsonl
python -m duelframe.regression replay out/sample --check both \
  --game /path/to/game --wine /path/to/wine --python /path/to/python.exe \
  --out out/replay.jsonl
```

- `files` 核对文件摘要、种子、配对、两席终局和已有 SDK 日志的归属。
- `shadow` 是默认检查，逐席复验每次询问、提前菜单和最后一段公开事件。旧版原局曾经跟丢也可以回放，报告保留本次结果。
- `sdk` 用当前转换器复算并与录制时的消息和操作逐条比对，不启动模型。协议或转换器变更可能导致旧记录不同，需要核对差异后用新版本另建基准。
- `both` 同时验证影子和 SDK。没有 SDK 日志时使用 `shadow`。

所有选择器都可用于 `list`、`generate` 和 `replay`。不指定时运行全部，`--jobs 4` 可并行跑 4 局。每次都使用新输出路径。生成命令写入新目录，回放命令写入 JSONL 文件。每局一行，失败返回非零退出码。

使用 `--check sdk` 或 `--check both` 时，多局并行会为每个工作进程加载一份卡表。按可用 CPU 核心数和内存设置 `--jobs`，默认值为 1。不同并发数下报告行的先后次序可能不同，用种子和配对比对结果。

| 选择器 | 范围 |
| --- | --- |
| `--smoke` | 各阶段的第一组，完整配对表中每副牌至少各先后攻一次 |
| `--added` | 最近一批新增牌表参与的所有配对 |
| `--seed 6000052` | 单局，可重复指定 |
| `--pair d052 d002` | 指定第一份和第二份牌表，矩阵里第一份先攻 |
| `--deck d052` | 该卡组参与的所有配对 |
| `--history` | 当前目录标记过的历史失败种子 |
| `--failed out/replay.jsonl` | 上一次报告中失败的种子 |

保存 `matrix.json` 和整个记录目录可在不同代码版本间回放。生成目录自带忽略规则，建议使用仓库外的私有目录或源码树的 `out/`。不应把策略、权重、录制文件或游戏资源提交到源码库。
