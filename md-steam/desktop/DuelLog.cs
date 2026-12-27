using System;
using System.Diagnostics;
using System.Drawing;
using System.Windows.Forms;
using Data = System.Collections.Generic.Dictionary<string, object>;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        readonly Stopwatch elapsed = new Stopwatch();
        Timer progressTimer;
        string situation = "", progress = "", frameTag = "";
        bool paused;

        void StopProgress()
        {
            if (progressTimer != null) { progressTimer.Dispose(); progressTimer = null; }
            elapsed.Reset();
            situation = progress = frameTag = "";
            paused = false;
        }

        void StatusLine()
        {
            string state = paused ? T("游戏在后台，切回后自动继续", "Game in background. Return to resume.") : progress;
            if (!paused && elapsed.Elapsed.TotalSeconds >= 1)
                state += String.Format(T("    已过 {0} 秒", "    {0} s elapsed"), (int)elapsed.Elapsed.TotalSeconds);
            note.ForeColor = paused ? Color.DarkGoldenrod : Ink;
            note.Text = situation + Environment.NewLine + state;
        }

        void Waiting(string state)
        {
            progress = state;
            elapsed.Reset();
            if (!paused) elapsed.Start();
            if (progressTimer == null)
            {
                progressTimer = new Timer { Interval = 1000 };
                progressTimer.Tick += delegate { StatusLine(); };
                progressTimer.Start();
            }
            StatusLine();
        }

        static int Number(Data row, string key, int fallback = -1)
        {
            object item;
            return row.TryGetValue(key, out item) && item != null ? Convert.ToInt32(item) : fallback;
        }

        string Phase(int n)
        {
            switch (n)
            {
                case 0: return T("抽卡阶段", "Draw");
                case 1: return T("准备阶段", "Standby");
                case 2: return T("主要阶段 1", "Main 1");
                case 3: return T("战斗阶段", "Battle");
                case 4: return T("主要阶段 2", "Main 2");
                case 5: return T("结束阶段", "End");
                default: return T("阶段 ", "Phase ") + n;
            }
        }

        string Prompt(Data d)
        {
            int kind = Number(d, "kind");
            string window = (string)d["window"];
            if (window == "RunList") return kind == 138 ? T("选隐蔽卡", "Blind choice") : T("选卡列表", "Card list");
            if (window == "RunDialog")
            {
                if (kind == 10) return T("选择表示形式", "Position");
                if (kind == 4) return T("确认响应时点", "Response timing");
                if (kind == 6) return T("选择效果", "Effect choice");
                return T("对话框", "Dialog");
            }
            switch (kind)
            {
                case 1: return T("抽卡", "Draw");
                case 2: return T("主要阶段操作", "Main action");
                case 3: return T("战斗操作", "Battle action");
                case 4: case 5: return T("是否发动", "Activation");
                case 7: return T("选择区域", "Select zone");
                case 8: return T("选卡", "Select card");
                case 9: return T("选择对象", "Select target");
                default: return T("选择操作", "Select action");
            }
        }

        string CardLabel(Data d)
        {
            int id = Number(d, "card");
            if (id <= 0) return "";
            string name = d.ContainsKey("name") ? Convert.ToString(d["name"]) : "";
            return name.Length == 0 ? "  MD #" + id : T("「" + name + "」", " “" + name + "”");
        }

        string Zone(Data d)
        {
            int z = Number(d, "zone");
            string side = (bool)d["mine"] ? T("我方", "your ") : T("对方", "opponent’s ");
            if (z >= 0 && z < 7) return side + T("怪兽区 ", "monster zone ") + (z + 1);
            if (z >= 7 && z < 12) return side + T("魔陷区 ", "spell/trap zone ") + (z - 6);
            switch (z)
            {
                case 12: return side + T("场地区", "field zone");
                case 13: return side + T("手牌 ", "hand ") + (Number(d, "slot") + 1);
                case 14: return side + T("额外卡组", "extra deck");
                case 15: return side + T("卡组", "deck");
                case 16: return side + T("墓地", "graveyard");
                case 17: return side + T("除外区", "banished cards");
                default: return "";
            }
        }

        string Command(int op)
        {
            switch (op)
            {
                case 0: return T("攻击", "Attack");
                case 2: return T("特殊召唤", "Special Summon");
                case 3: return T("发动", "Activate");
                case 4: return T("通常召唤", "Normal Summon");
                case 5: return T("反转召唤", "Flip Summon");
                case 6: return T("盖放怪兽", "Set monster");
                case 7: return T("盖放魔陷", "Set spell/trap");
                case 8: return T("放置到灵摆区", "Place in Pendulum Zone");
                case 9: return T("改为攻击表示", "Change to attack");
                case 10: return T("改为守备表示", "Change to defense");
                default: return T("操作 ", "Action ") + op;
            }
        }

        string Choice(Data d)
        {
            int value = Number(d, "value"), kind = Number(d, "kind");
            string card = CardLabel(d);
            switch ((string)d["api"])
            {
                case "command": return (Command(Number(d, "op")) + card + "  " + Zone(d)).Trim();
                case "target": return T("选择 ", "Select ") + Zone(d) + card;
                case "phase": return T("进入", "Enter ") + Phase(value);
                case "pass":
                    return ((string)d["window"] == "WaitInput" && (kind == 4 || kind == 5)
                        ? T("不发动", "Pass") : T("取消选择", "Cancel selection")) + card;
                case "finish": return T("完成选择", "Finish selection");
                case "draw": return T("抽卡", "Draw");
                case "pick": return T("选中", "Pick") + card;
                case "multi": return String.Format(T("提交 {0} 张", "Submit {0} cards"), d["picked"]);
                case "list": return T("选择", "Select") + card;
                case "blind": return T("选择隐蔽卡", "Blind choice");
                case "dialog":
                    if (kind == 10 && value >= 0 && value <= 2)
                        return value == 0 ? T("攻击表示", "Attack position") : T("守备表示", "Defense position");
                    if (kind >= 2 && kind <= 4) return (value == 1 ? T("是", "Yes") : T("否", "No")) + card;
                    if (kind == 13) return T("宣言数字 ", "Declare number ") + value;
                    if (kind == 6) return T("选项 ", "Option ") + (value + 1);
                    return T("回答 ", "Answer ") + value;
                default: return T("选择", "Choose") + card;
            }
        }

        string FrameTag(Data data)
        {
            return Number(data, "seq") > 0 ? "#" + data["seq"] + "  " : "";
        }

        string Timing(Data data)
        {
            return data.ContainsKey("ms") ? "    " + data["ms"] + T(" 毫秒", " ms") : "";
        }

        void Board(Data data)
        {
            situation = String.Format(T("第 {0} 回合    {1}    {2}    我方 LP {3}    对方 LP {4}",
                "Turn {0}    {1}    {2}    Your LP {3}    Opponent LP {4}"),
                data["turn"], (bool)data["mine"] ? T("我方", "Your turn") : T("对方", "Opponent’s turn"),
                Phase(Number(data, "phase")), data["own"], data["other"]);
            Write("#" + data["requests"] + "  " + situation);
            Waiting(T("跟随游戏进度", "Following the game"));
        }

        void PublicAction(Data d)
        {
            string who = (bool)d["mine"] ? T("我方", "You  ") : T("对方", "Opponent  ");
            string card = CardLabel(d);
            switch ((string)d["action"])
            {
                case "RunSummon": Write(who + Command(Number(d, "link") == 1 ? 5 : 4) + card); break;
                case "RunSpSummon": Write(who + Command(2) + card); break;
                case "ChainSet": Write(T("连锁 ", "Chain ") + d["link"] + "    " + who + Command(3) + card); break;
                case "ChainRun": Write(T("处理连锁 ", "Resolving chain ") + d["link"] + card, true); break;
                case "BattleAttack":
                    Write(who + T("怪兽区 ", "Zone ") + (Number(d, "zone") + 1) + (Number(d, "target") == 7 ?
                        T("  直接攻击", "  Direct attack") : T("  攻击怪兽区 ", "  Attacks zone ") + (Number(d, "target") + 1)));
                    break;
            }
            Waiting(T("跟随游戏进度", "Following the game"));
        }

        void Decided(Data d)
        {
            int n = Number(d, "answers");
            string origin = n < 0 ? T("服务返回", "Server") : n == 0 ? T("无需新回答", "No new SDK reply") :
                n == 1 ? T("SDK 回答", "SDK reply") : T("SDK 回答 × ", "SDK replies × ") + n;
            string choice = Choice(d);
            Write(FrameTag(d) + origin + "    " + Prompt(d) + "    " + choice + "    (" + d["row"] + "/" + d["count"] + ")" + Timing(d));
            if (n > 0 && d.ContainsKey("wait_ms"))
                Write(FrameTag(d) + T("等待 SDK 回答 ", "Waiting for SDK replies took ") + d["wait_ms"] + T(" 毫秒", " ms") +
                      String.Format(T("    本局已选择 {0} 次，SDK 回答 {1} 次", "    {0} choices, {1} SDK replies so far"), d["decisions"], d["sdk"]), true);
            Waiting(FrameTag(d) + T("等待游戏执行    ", "Waiting for game input    ") + choice);
        }

        string ReceiptStatus(string status)
        {
            string message;
            switch (status)
            {
                case "advanced": message = T("游戏已推进，未单独读到回执", "Game advanced without a separate receipt"); break;
                case "different": message = T("实际提交与选择不一致", "The submitted action differs from the choice"); break;
                case "automatic": message = T("已收到客户端自动操作回执", "Received the game’s automatic response"); break;
                case "picked": message = T("游戏已选中，等待完成选择", "Picked in game. Awaiting the rest of the selection"); break;
                case "submitted": message = T("游戏已提交选择", "Game submitted the choice"); break;
                default: message = T("游戏提交与选择一致", "Game submission matched the choice"); break;
            }
            return message;
        }

        void Receipt(Data d)
        {
            Write(FrameTag(d) + ReceiptStatus((string)d["status"]) + Timing(d), (string)d["status"] == "automatic");
            Waiting(T("等待下一条游戏事件", "Waiting for the next game event"));
        }

        void Completed(Data data)
        {
            StopProgress();
            var shadow = data.ContainsKey("shadow") ? data["shadow"] as Data : null;
            string status = shadow == null ? T("未启用影子引擎", "Shadow off") :
                (bool)shadow["through_end"] ? T("影子已核对终局", "Shadow verified the result") : T("已核对至最后一问", "Verified to final prompt");
            var result = data.ContainsKey("outcome") ? data["outcome"] as Data : null;
            string outcome = T("本局结束", "Duel complete");
            if (result != null)
            {
                switch (Convert.ToString(result["result"]))
                {
                    case "Win": outcome = T("胜利", "Win"); break;
                    case "Lose": outcome = T("失败", "Loss"); break;
                    case "Draw": outcome = T("平局", "Draw"); break;
                }
                switch (Number(result, "finish"))
                {
                    case 1: outcome += T(" · LP 归零", " · LP reached zero"); break;
                    case 2: outcome += T(" · 无法抽卡", " · Deck out"); break;
                    case 3: outcome += T(" · 超时", " · Time limit"); break;
                    case 4: outcome += (string)result["result"] == "Win" ? T(" · 对方投降", " · Opponent surrendered") :
                        T(" · 我方投降", " · You surrendered"); break;
                }
            }
            string counts = String.Format(T("共 {0} 帧，选择 {1} 次", "{0} frames, {1} choices"), data["frames"], data["decisions"]);
            if (Number(data, "sdk") >= 0) counts += String.Format(T("，SDK 回答 {0} 次", ", {0} SDK replies"), data["sdk"]);
            note.Text = outcome + "    " + status + Environment.NewLine + counts;
            Write(note.Text);
            if (shadow != null && shadow.ContainsKey("questions") && shadow.ContainsKey("rows"))
                Write(String.Format(T("影子核对了 {0} 个问题和 {1} 条公开事件。", "Shadow checked {0} prompts and {1} public events."),
                       shadow["questions"], shadow["rows"]), true);
        }

        string Surface(string value)
        {
            switch (value)
            {
                case "SELECT_LIST": return T("选卡列表", "card list");
                case "SELECT_ZONE": case "SELECT_PLACE": return T("区域", "zone");
                case "SELECT_STAND": return T("表示形式", "position");
                case "CHECK_TIMING": return T("响应窗口", "response window");
                case "IDLE": return T("主要阶段菜单", "main menu");
                case "BATTLE": return T("战斗菜单", "battle menu");
                case "DIALOG": return T("对话框", "dialog");
                default: return T("游戏界面", "game window");
            }
        }

        bool DuelLine(string body)
        {
            int pos = body.IndexOf(" {", StringComparison.Ordinal);
            if (pos <= 0) return false;
            string key = body.Substring(0, pos);
            switch (key)
            {
                case "opening": case "prepared": case "shadow ready": case "board": case "observing":
                case "prompt": case "decision": case "public": case "receipt": case "click":
                case "complete": case "interrupted": case "button pressed": case "button still pending": break;
                default: return false;
            }
            var d = json.Deserialize<Data>(body.Substring(pos + 1));
            switch (key)
            {
                case "opening":
                    StopProgress();
                    string mode = (string)d["mode"];
                    situation = String.Format(T("第 {0} 局", "Duel {0}"), d["game"]) + "    " +
                        (mode == "ranked" ? T("排位测试", "Ranked test") : mode == "room" ? T("私人房间", "Room") : T("单人关卡", "Solo")) +
                        "    " + ((string)d["output"] == "engine" ? T("引擎直出", "Engine") : T("鼠标点击", "Mouse"));
                    if ((bool)d["continuous"]) situation += T("    自动连打", "    Auto-rematch");
                    Write(situation);
                    Waiting(T("读取本方卡组并核对推理服务", "Reading your deck and checking the server"));
                    break;
                case "prepared":
                    Write(T("推理服务已就绪    对局编号 ", "Server ready    Duel ID ") + d["id"]);
                    Waiting(T("启动本局监听", "Starting the listener"));
                    break;
                case "shadow ready":
                    Write(T("影子引擎已核对开局    ", "Shadow opening checked    ") +
                          ((bool)d["first"] ? T("我方先攻", "Going first") : T("我方后攻", "Going second")));
                    break;
                case "board": Board(d); break;
                case "prompt":
                    frameTag = FrameTag(d);
                    string what = frameTag + Prompt(d) + String.Format(T("    {0} 个候选", "    {0} options"), d["count"]);
                    Write(what + T("    已请求推理服务", "    Sent to server"), true);
                    Waiting(what + T("    等待服务返回", "    Waiting for server"));
                    break;
                case "observing":
                    frameTag = "";
                    if ((bool)d["start"])
                        Write(FrameTag(d) + T("当前无需我方选择，继续跟随游戏。", "No choice required. Following the game."), true);
                    Waiting(FrameTag(d) + T("当前无需我方选择，继续跟随游戏", "No choice required. Following the game"));
                    break;
                case "decision": Decided(d); break;
                case "public": PublicAction(d); break;
                case "click":
                    bool ok = (bool)d["ok"];
                    string input = frameTag + (ok ? T("鼠标已操作    ", "Mouse input    ") : T("鼠标未完成操作    ", "Incomplete mouse input    ")) +
                        Surface((string)d["kind"]) + "    " + d["s"] + T(" 秒", " s");
                    Write(input, ok);
                    Waiting(frameTag + (ok ? T("等待游戏回执或下一步界面", "Waiting for receipt or next prompt") :
                        T("正在核对游戏界面", "Checking the game window")));
                    break;
                case "button pressed":
                    Write(T("游戏已捕获鼠标按下    ", "Game captured mouse press    ") + d["captured_ms"] + T(" 毫秒", " ms"), true);
                    break;
                case "button still pending":
                    Write(T("鼠标已松开，界面仍在等待操作，正在重新核对。", "Mouse released. The control is still waiting. Checking it again."));
                    break;
                case "receipt": Receipt(d); break;
                case "complete": Completed(d); break;
                case "interrupted":
                    if (!(bool)d["stopped"])
                        Write(FrameTag(d) + (Number(d, "question") >= 0 ?
                            T("对局中断，影子尚未核对问题 ", "Duel interrupted. Pending shadow prompt ") + d["question"] :
                            T("对局中断。", "Duel interrupted.")) + "    " + progress);
                    StopProgress();
                    break;
            }
            return true;
        }
    }
}
