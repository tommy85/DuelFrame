# 固定起手回归

此工具仅用于本地规则引擎与自建测试房间。它不会修改 Steam 安装、在线卡组或真实服务器的发牌。

## 准备

在 DuelFrame 源码目录执行。两个 YDK 分别表示 A、B 的测试构筑。把下例的环境变量设为各自主卡组中已有的 YGOPro 卡号。按发牌顺序列出五张，可以指定重复卡。第五张之后的数字依次固定牌堆顶部，直到抽取、检索或洗切改变牌序。未指定部分用测试种子生成一次，写入服务器文件。

```sh
python -m duelframe.opening prepare case-01 \
  --deck-a a.ydk --deck-b b.ydk --seed 303 --first a \
  --hand-a "$A1" "$A2" "$A3" "$A4" "$A5" \
  --hand-b "$B1" "$B2" "$B3" "$B4" "$B5"
```

只固定一边时省略另一边的 `--hand-*`。选卡必须符合原构筑的主卡组与张数，不能从额外或副卡组借牌。测试目录必须是新目录。

也可以分别使用两个账号自己记录的单席日志。每份日志只取本席开局五张可见手牌，按手牌位置恢复，保留已看到的异画。第一帧已错过起手或牌表不符就报错。

```sh
python -m duelframe.opening prepare case-02 \
  --deck-a a.ydk --deck-b b.ydk --first b --seed 304 \
  --journal-a a.jsonl.gz --journal-b b.jsonl.gz
```

对于已有的双席 Wine 对局，把两项 `--journal-*` 改成单项 `--recording game.jsonl.gz`，A、B 依次对应席位 0、1。此方式只重建起手，原局未公开的后续牌序不会从录像中补全。复查原记录中已经发生的动作，请用[原始录像回放](wine_matrix.md)。

## 用 Wine 运行

需要与项目版本相匹配的本地引擎、Windows Python、DuelFrame 源码及所用 SDK。运行目录需要能通过 Wine 的 Z 盘访问。Windows 原生运行可省略 `--wine`，使用当前 Python 时也可以省略 `--python`。

```sh
python -m duelframe.opening run case-02 --out run-01 \
  --game "$GAME" --wine "$WINE" --python "$WIN_PYTHON" \
  --agent agent.py --cards cards.cdb
```

默认用不同进程运行两份相同的模型。也可用 `--agent-b other.py` 指定 B 的模型。每个进程只注册自己的一份普通牌表，连接自己的本地房间。只验证引擎和两个跟随器时，用 `--random` 代替模型和卡库参数。

每次运行都会先验证参考引擎实际发出的两手和剩余主卡组顺序。程序检查双席终局和应答，在使用模型时还会重读两份 SDK 记录。成功结果在 `result.json`，`turn` 保留引擎从零开始的回合序号。重复运行时使用相同的用例目录和新的输出目录。是否走出完全相同的分支也取决于模型、动作采样、卡表和引擎版本。

## 信息边界

- `server/deal.json` 含完整预设顺序，只交给测试服务器。`server/settings-fragment.json` 是 YgoMaster 的局域网测试配置片段，包含关闭开局洗牌、种子和硬币选择方。仅设置片段不能自动导入牌序或代替玩家选择先后手。
- `library/` 和 `ydk/` 分别是跟随器和 SDK 的普通牌表。两边独立使用，均不包含测试指定的发牌次序。跟随器沿用正常的开局逻辑。
- 两份牌表、双席录像、单席日志和运行结果均留在本地。不要将用例目录加入版本库，也不要把服务器文件打包到 Windows 客户端。测试入口只适合可信本地程序，不能作为运行不可信代码的沙箱。

## 2027 年 1 月新卡回归

同一工具还包含一局房间操作回归。指定 `--case target-and-tribute`，先在第 1 格和第 4 格各召唤一张「青眼白龙」，选择第 4 格作为装备对象并核对装备位置。下一回合「道化一座 白脸小丑」先拒绝解放一只，再确认解放两只，核对连续问句、回答和召唤结果。离线测试只检查规则和席位记录。验证 Windows 的悬停命中和窗口关闭还要在测试客户端使用此例生成的 `case` 目录开局。

在源码根目录使用更新后的本地规则数据、卡表和 SDK。下列命令用临时测试构筑跑 13 个固定起手，包括 12 个新卡场景和 1 个房间操作场景。所有输出写入新的本地目录。

```sh
python -m tools.new_card_cases --out new-cards-01 --cards cards.cdb \
  --game "$GAME" --wine "$WINE" --python "$WIN_PYTHON"
```

可重复使用 `--case` 只选部分场景。例如 `--case five-face-up --case four-face-up` 验证对方有五张或四张表侧卡时，盖放当回合能否发动神圣心灵防护罩。`banish-zero`、`banish-one`、`banish-many` 分别覆盖对方牌组有零张、一张和多张怪兽被里侧除外。

卡号和预设操作只放在测试数据中。每个测试席位只读取自己的操作计划。先验证双方跟随和 SDK 记录直到终局，再核对关键连锁层、破坏数量和里侧除外的可见范围。通过这些用例不代表已验证所有效果分支或线上房间。
