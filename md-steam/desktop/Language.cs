using System;
using System.Collections.Generic;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        string T(string zh, string en) { return prefs.English ? en : zh; }

        static readonly Dictionary<string, string> English = new Dictionary<string, string> {
            { "工作区", "WORKSPACE" }, { "对局控制", "Play" }, { "导入卡组", "Import deck" },
            { "录像复验", "Verify replay" }, { "连接设置", "Settings" },
            { "战绩统计", "Duel stats" }, { "刷新当前卡组", "Refresh deck" },
            { "排位测试需 Konami 授权", "Ranked by permission" },
            { "活动记录", "Activity" }, { "打开记录目录", "Open folder" }, { "导出原始日志", "Export logs" },
            { "展开记录", "Expand log" },
            { "本方卡组", "Game deck" }, { "我方选择先后攻时", "When you win the toss" },
            { "先攻", "Go first" }, { "后攻", "Go second" }, { "对局模式", "Duel mode" },
            { "私人房间", "Room" }, { "单人关卡", "Solo" }, { "排位测试", "Ranked test" },
            { "操作方式", "Controls" }, { "鼠标点击", "Mouse" }, { "引擎直出", "Engine" },
            { "自动连打", "Auto-rematch" }, { "仿真输出", "Simulated output" },
            { "我已取得 Konami 对本次排位测试的授权", "Konami authorized this ranked test" },
            { "开始监听", "Start listening" }, { "停止   F8", "Stop   F8" }, { "停止", "Stop" },
            { "检查连接", "Check setup" }, { "YDK 文件", "YDK file" }, { "选择 YDK", "Browse YDK" },
            { "保存名称", "Deck name" }, { "要替换的卡组名或 ID，留空则新建", "Replace name or ID (blank for new)" },
            { "缺卡时允许保存模板", "Allow templates if cards are missing" },
            { "导入到当前编辑的卡组", "Import into the open deck" },
            { "预览持有情况", "Check collection" }, { "导入并核对", "Import and verify" },
            { "本方对局录像复验", "Verify a local replay" },
            { "选择一个本地席位的 .jsonl.gz 文件。复验使用本机规则引擎，只读取该席位当时可见的信息。",
              "Choose a .jsonl.gz file. The local rules engine replays only the information available to that seat." },
            { "打开录像", "Browse" }, { "开始复验", "Verify" }, { "打开目录", "Open folder" },
            { "SDK 推理服务", "SDK server" }, { "Python 解释器", "Python" }, { "规则引擎", "Rules engine" },
            { "推理密钥", "Room key" }, { "本机默认留空", "Blank for local default" },
            { "已内置", "Built in" }, { "本地读取", "Local reader" },
            { "引擎插件", "Engine plugin" },
            { "检查卡表更新", "Update card tables" },
            { "启动时检查卡表", "Check on startup" },
            { "内置只读组件已安装", "Bundled read-only component installed" },
            { "未找到只读组件，请重新安装。", "Reader missing. Reinstall DuelFrame." },
            { "记录目录", "Log folder" }, { "浏览", "Browse" }, { "保存设置", "Save settings" }
        };
        readonly Dictionary<Control, string> captions = new Dictionary<Control, string>();

        void CaptureLabels(Control parent)
        {
            foreach (Control c in parent.Controls)
            {
                if ((c is Label || c is ButtonBase) && c != deckFile && c != activeDeck && English.ContainsKey(c.Text))
                    captions.Add(c, c.Text);
                if (c.HasChildren) CaptureLabels(c);
            }
        }

        void ApplyLanguage()
        {
            foreach (var pair in captions) pair.Key.Text = T(pair.Value, English[pair.Value]);
            OutputHelp();
            TableCaption();
            ShowPage(pageIndex);
            ResetActiveDeck();
            ReplayNote();
            string name = recipe.Text;
            DeckChanged();
            recipe.Text = name;
            Switches();
            State(false);
            ResetActivity();
            Write(T("在游戏里选择卡组。开始监听时自动读取本方卡组。", "Select a deck in the game. Listening reads your own deck automatically."));
        }
    }
}
