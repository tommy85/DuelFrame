using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        readonly ToolTip outputTips = new ToolTip {
            InitialDelay = 420, ReshowDelay = 100, AutoPopDelay = 18000, ShowAlways = true
        };

        void Explain(Control control, string text)
        {
            control.AccessibleDescription = text;
            outputTips.SetToolTip(control, text);
            // During a duel the option is disabled. Its own panel still receives hover.
            outputTips.SetToolTip(control.Parent, text);
        }

        void OutputHelp()
        {
            Explain(roomKey, T(
                "本机使用默认密钥时留空。远程填入服务端单独配置的密钥。公网请使用 HTTPS。\r\n保存时仅供当前 Windows 用户使用，修改推理服务地址会清除密钥。",
                "Leave blank for the local default. Enter your private server key for remote use.\r\nUse HTTPS over the internet. Saved for this Windows user. Changing the URL clears the key."));
            Explain(output[0], T(
                "在游戏窗口内移动鼠标并点击选项。切到后台会暂停，切回游戏后继续。\r\n私人房间无需插件。单人关卡需插件读取局面。按 F8 停止。",
                "Moves the pointer and clicks game controls. Refocus the game to resume.\r\nRoom works without a plugin. Solo needs the plugin to read the duel. F8 stops input."));
            Explain(output[1], T(
                "由游戏插件提交决策并推进抽牌动画。房间里的空闲移动和连打仍使用鼠标。\r\n点击检查插件，确认后才会安装。仅在获得授权时使用。按 F8 停止。",
                "The plugin submits decisions and advances draws. Room still uses the mouse\r\nfor idle movement and rematches. Click to check the plugin. Install only with\r\npermission and confirmation. F8 stops input."));
            Explain(simulate, T(
                "两种输出均可用。每次响应目标为 200–500 毫秒，已用时间计入其中。\r\n空闲时缓慢小幅移动鼠标。手动移动或操作中暂停，静止后恢复。\r\n鼠标点牌时在目标内微调位置。移动鼠标不会停止出牌，接管请按 F8。",
                "Both modes target 200–500 ms per response, including elapsed time.\r\nSmall idle movements pause during input and resume when still.\r\nMouse clicks vary slightly within the card. Press F8 to take control."));
        }

        void ShowPage(int n)
        {
            pageIndex = n;
            title.Text = nav[n].Text;
            for (int i = 0; i < pages.Count; i++)
            {
                nav[i].BackColor = i == n ? Slate : Navy;
                nav[i].ForeColor = i == n ? Color.White : Color.FromArgb(179, 200, 219);
                nav[i].FlatAppearance.MouseOverBackColor = Slate;
                pages[i].Visible = i == n;
            }
            if (n == 4) LoadRecentDecks();
        }

        void PlayPage()
        {
            var p = pages[0];
            TextAt(p, "本方卡组", 24, 15, 138, 26, 15, Ink, true);
            Place(p, deckInfo, 158, 15, 193, 26);
            deckInfo.ForeColor = Accent;
            deckInfo.Font = Face(13, true);
            deckInfo.TextAlign = ContentAlignment.MiddleRight;
            Place(p, activeDeck, 24, 48, 327, 37);
            activeDeck.UseMnemonic = false;
            activeDeck.AutoEllipsis = true;
            activeDeck.TextAlign = ContentAlignment.MiddleLeft;
            activeDeck.Padding = new Padding(11, 0, 6, 0);
            activeDeck.BackColor = Paper;
            TextAt(p, "我方选择先后攻时", 388, 15, 327, 26, 15, Ink, true);
            turns[0] = ButtonAt(p, "先攻", 388, 48, 162, delegate { prefs.Second = false; Switches(); });
            turns[1] = ButtonAt(p, "后攻", 558, 48, 162, delegate { prefs.Second = true; Switches(); });
            TextAt(p, "对局模式", 24, 111, 260, 25, 15, Ink, true);
            TextAt(p, "操作方式", 388, 111, 260, 25, 15, Ink, true);
            room[0] = ButtonAt(p, "私人房间", 24, 144, 105, delegate { SelectMode(0); });
            room[1] = ButtonAt(p, "单人关卡", 135, 144, 105, delegate { SelectMode(1); });
            room[2] = ButtonAt(p, "排位测试", 246, 144, 105, delegate { SelectMode(2); });
            var mouseArea = Place(p, new Panel(), 388, 144, 162, 37);
            var engineArea = Place(p, new Panel(), 558, 144, 162, 37);
            output[0] = ButtonAt(mouseArea, "鼠标点击", 0, 0, 162, delegate { SelectOutput(false); });
            output[1] = ButtonAt(engineArea, "引擎直出", 0, 0, 162, delegate { SelectOutput(true); });
            Disposed += delegate { outputTips.Dispose(); };
            Place(p, note, 24, 187, 696, 51);
            note.TextAlign = ContentAlignment.MiddleLeft;
            note.ForeColor = Muted;
            note.Font = Face(14);
            Place(p, continuous, 24, 238, 146, 29);
            continuous.Text = "自动连打";
            continuous.ForeColor = Ink;
            var simulateArea = Place(p, new Panel(), 177, 238, 172, 29);
            Place(simulateArea, simulate, 0, 0, 172, 29);
            simulate.Text = "仿真输出";
            simulate.ForeColor = Ink;
            simulate.Checked = prefs.SimulateOutput;
            Place(p, authorized, 354, 238, 366, 29);
            authorized.Text = "我已取得 Konami 对本次排位测试的授权";
            authorized.ForeColor = Color.FromArgb(153, 65, 14);
            authorized.CheckedChanged += delegate { UpdateListen(); };
            Place(p, new Panel { BackColor = Border }, 24, 278, 696, 1);
            listen = Work(p, "开始监听", 24, 297, 166, StartDuel);
            Place(p, Style(stop, "停止   F8", Stop, false), 200, 297, 116, 37);
            Place(p, quickStats, 324, 286, 247, 58);
            quickStats.TextAlign = ContentAlignment.MiddleCenter;
            quickStats.Font = Face(13, true);
            quickStats.ForeColor = Accent;
            quickStats.UseMnemonic = false;
            Work(p, "检查连接", 579, 297, 141, Diagnose, false);
        }

        void SelectOutput(bool direct)
        {
            if (child != null) return;
            prefs.Direct = direct;
            Switches();
            if (direct)
                PluginSetup(true);
            else
                Write(T("已选择鼠标点击，游戏在前台时执行。", "Mouse selected. Input runs while the game is active."));
        }

        void SelectMode(int index)
        {
            if (child != null) return;
            ranked = index == 2;
            if (!ranked) prefs.Solo = index == 1;
            authorized.Checked = continuous.Checked = false;
            ResetActiveDeck();
            Switches();
        }

        void ResetActiveDeck()
        {
            activeDeck.Text = T("开局时自动读取游戏内卡组", "Read from the game at launch");
            activeDeck.ForeColor = Muted;
            deckInfo.Text = "";
            ResetHistory();
        }

        void UpdateListen()
        {
            if (listen != null) listen.Enabled = child == null && (!ranked || authorized.Checked);
        }

        void Switches()
        {
            for (int i = 0; i < room.Length; i++)
            {
                bool mode = i == (ranked ? 2 : prefs.Solo ? 1 : 0);
                room[i].BackColor = mode ? Mint : Paper;
                room[i].ForeColor = mode ? Accent : Muted;
                room[i].FlatAppearance.BorderSize = mode ? 1 : 0;
                room[i].FlatAppearance.BorderColor = Accent;
            }
            for (int i = 0; i < output.Length; i++)
            {
                bool direct = prefs.Direct == (i == 1);
                output[i].BackColor = direct ? Accent : Paper;
                output[i].ForeColor = direct ? Color.White : Muted;
                output[i].FlatAppearance.BorderSize = direct ? 1 : 0;
                output[i].FlatAppearance.BorderColor = Accent;
                bool selected = prefs.Second == (i == 1) && Mode != "solo";
                turns[i].BackColor = selected ? Mint : Paper;
                turns[i].ForeColor = selected ? Accent : Muted;
                turns[i].FlatAppearance.BorderSize = selected ? 1 : 0;
                turns[i].FlatAppearance.BorderColor = Accent;
                turns[i].Enabled = child == null && Mode != "solo";
            }
            continuous.Visible = Mode != "solo";
            authorized.Visible = ranked;
            UpdateListen();
            note.ForeColor = ranked ? Color.FromArgb(153, 65, 14) : Muted;
            if (ranked)
            {
                note.Text = T("免责声明    使用前须取得 Konami 授权，本程序不授予或代为核验授权。",
                    "Disclaimer    You need Konami’s permission. This app cannot grant or verify it.")
                    + Environment.NewLine + T("先进入标准排位或巅峰赛页面再监听。首局手动开始，全程在场，F8 停止连打。",
                    "Open Standard or Rating before listening. Start manually and stay present. F8 stops play.");
                return;
            }
            note.Text = (prefs.Solo
                ? T("请在单人关卡选好自组卡组，确认已加载桌面插件，再开始监听。", "Select your own deck in Solo and load the desktop plugin before listening.")
                : T("请在游戏房间里选好卡组。开始监听后，双方手动开始第一局。", "Select a deck in the private room. Start listening, then begin the first duel manually."))
                + Environment.NewLine + (prefs.Direct
                    ? (prefs.Solo ? T("桌面插件处理决策与抽牌动画。", "The plugin handles decisions and draw animations.")
                                  : T("插件处理决策与抽牌动画。空闲移动与连打仍需鼠标。", "The plugin handles decisions and draws. Idle movement and rematches use the mouse."))
                    : T("请保持游戏在前台。接管前先按 F8 停止鼠标操作。", "Keep the game in the foreground. Press F8 before taking over the mouse."));
        }

        void DeckPage()
        {
            var p = pages[1];
            TextAt(p, "YDK 文件", 24, 12, 175, 28, 15, Ink, true);
            Place(p, deckFile, 24, 47, 548, 37);
            deckFile.AutoEllipsis = true;
            deckFile.ForeColor = Muted;
            deckFile.UseMnemonic = false;
            deckFile.TextAlign = ContentAlignment.MiddleLeft;
            Work(p, "选择 YDK", 592, 47, 128, DeckFile, false);
            TextAt(p, "保存名称", 24, 95, 300, 28, 14, Ink, true);
            TextAt(p, "要替换的卡组名或 ID，留空则新建", 378, 95, 345, 28, 14, Ink, true);
            Edit(p, recipe, "", 24, 130, 332);
            Edit(p, replace, "", 378, 130, 342);
            Place(p, currentEditor, 24, 182, 339, 30);
            currentEditor.Text = "导入到当前编辑的卡组";
            currentEditor.ForeColor = Ink;
            currentEditor.CheckedChanged += delegate {
                replace.Enabled = !currentEditor.Checked && child == null;
                ResetDeckStatus();
            };
            Place(p, templates, 378, 182, 342, 30);
            templates.Text = "缺卡时允许保存模板";
            templates.ForeColor = Ink;
            Place(p, deckProgress, 24, 217, 693, 59);
            deckProgress.TextAlign = ContentAlignment.MiddleLeft;
            deckProgress.ForeColor = Muted;
            deckProgress.Font = Face(14);
            deckProgress.UseMnemonic = false;
            ResetDeckStatus();
            Work(p, "预览持有情况", 24, 297, 161, () => DeckAction(false), false);
            Work(p, "导入并核对", 195, 297, 167, () => DeckAction(true));
            Place(p, Style(stopDeck, "停止", Stop, false), 588, 297, 132, 37);
        }

        void ReplayPage()
        {
            var p = pages[2];
            TextAt(p, "本方对局录像复验", 24, 18, 518, 36, 18, Ink, true);
            TextAt(p, "选择一个本地席位的 .jsonl.gz 文件。复验使用本机规则引擎，只读取该席位当时可见的信息。",
                24, 64, 670, 51, 14, Muted);
            Edit(p, replay, "", 24, 130, 554);
            Work(p, "打开录像", 589, 130, 131, delegate {
                using (var dialog = new OpenFileDialog { Filter = "DuelFrame|*.jsonl.gz;*.jsonl.xz" })
                    if (dialog.ShowDialog(this) == DialogResult.OK) replay.Text = dialog.FileName;
            }, false);
            Place(p, replayStatus, 24, 178, 696, 93);
            replayStatus.Font = Face(14);
            replayStatus.TextAlign = ContentAlignment.MiddleLeft;
            replayStatus.UseMnemonic = false;
            replay.TextChanged += delegate { ReplayNote(); };
            ReplayNote();
            Place(p, new Panel { BackColor = Border }, 24, 274, 696, 1);
            Work(p, "开始复验", 24, 297, 167, Audit);
            Place(p, Style(stopAudit, "停止", Stop, false), 204, 297, 116, 37);
            ButtonAt(p, "打开目录", 581, 297, 139, OpenFolder);
        }

        void ReplayNote()
        {
            replayStatus.ForeColor = Muted;
            replayStatus.Text = T("复验会逐步核对公开事件和可选操作，并显示录像是否包含终局。\r\n客户端录像可核对当时的预测。独立引擎产生的录像还可验证预测是否正确。",
                "Verify public events, legal choices and the recorded result.\r\nIndependent engine recordings can also validate predicted choices.");
        }

        static string FindEngine()
        {
            // A compatible offline installation stays outside the MSI.
            // Never copy game libraries or invoke them during discovery.
            foreach (var path in new[] { Path.Combine(Home, "engine"), Path.Combine(Store, "engine") })
                if (File.Exists(Path.Combine(path, @"masterduel_Data\Plugins\x86_64\duel.dll")) &&
                    Directory.Exists(Path.Combine(path, @"sim\Data\CardData"))) return path;
            return "";
        }

        void SetupPage()
        {
            var p = pages[3];
            bool bundled = File.Exists(EmbeddedPython);
            string[] labels = { "SDK 推理服务", "规则引擎", "记录目录", "Python 解释器" };
            string[] values = { prefs.Server, prefs.Engine, prefs.Logs, prefs.Python };
            var fields = new[] { server, engine, logs, python };
            for (int i = 0; i < fields.Length; i++)
            {
                int n = i, y = 10 + 44 * (i == 0 ? 0 : i + 1);
                TextAt(p, labels[i], 23, y, 135, 37, 14, Ink, true);
                Edit(p, fields[i], values[i], 164, y, i == 0 ? 555 : 457);
                if (i == 3 && bundled)
                {
                    fields[i].ReadOnly = true;
                    fields[i].TabStop = false;
                    TextAt(p, "已内置", 635, y, 84, 37, 14, Accent, true);
                }
                else if (i > 0) Work(p, "浏览", 635, y, 84, delegate { Browse(fields[n], n == 3); }, false);
            }
            SetupRoomKey(p);
            bool installed = File.Exists(Reader);
            TextAt(p, "本地读取", 23, 230, 135, 37, 14, Ink, true);
            TextAt(p, installed ? "内置只读组件已安装" : "未找到只读组件，请重新安装。",
                164, 230, 345, 37, 14, installed ? Accent : Color.Firebrick);
            SetupTables(p);
            Work(p, "检查连接", 24, 299, 149, Diagnose, false);
            Work(p, "引擎插件", 184, 299, 152, ManagePlugin, false);
            Work(p, "保存设置", 570, 299, 149, delegate {
                try { Save(); Write(T("设置已保存。", "Settings saved.")); }
                catch (Exception ex) { LocalError(ex); }
            }, true);
        }

        void Browse(TextBox box, bool exe)
        {
            if (exe)
            {
                using (var d = new OpenFileDialog { Filter = "Python|python.exe;python3.exe" })
                    if (d.ShowDialog(this) == DialogResult.OK) box.Text = d.FileName;
            }
            else using (var d = new FolderBrowserDialog { SelectedPath = box.Text })
                if (d.ShowDialog(this) == DialogResult.OK) box.Text = d.SelectedPath;
        }

        void DeckFile()
        {
            using (var d = new OpenFileDialog { Filter = T("YGOPro 卡组|*.ydk", "YGOPro decks|*.ydk") })
                if (d.ShowDialog(this) == DialogResult.OK) file.Text = d.FileName;
        }

        void DeckChanged()
        {
            ResetDeckStatus();
            string path = file.Text.Trim();
            deckFile.Text = path.Length == 0 ? T("尚未选择卡组", "No file selected") : path;
            if (!File.Exists(path)) return;
            try
            {
                string name = Path.GetFileNameWithoutExtension(path);
                int[] counts = new int[3];
                int part = 0;
                foreach (var raw in File.ReadLines(path))
                {
                    var line = raw.Trim();
                    int card;
                    if (line.StartsWith("#name:", StringComparison.OrdinalIgnoreCase)) name = line.Substring(6).Trim();
                    else if (line.ToLowerInvariant() == "#extra") part = 1;
                    else if (line.ToLowerInvariant() == "#main") part = 0;
                    else if (line.ToLowerInvariant() == "!side" || line.ToLowerInvariant() == "#side") part = 2;
                    else if (int.TryParse(line, out card) && card > 0) counts[part]++;
                }
                recipe.Text = name;
                deckProgress.Text = String.Format(T("主卡组 {0} 张    额外 {1} 张    忽略备选区 {2} 张。保存前会备份被替换的卡组。",
                    "Main {0}    Extra {1}    Side {2} (ignored). Replacements are backed up first."), counts[0], counts[1], counts[2]);
            }
            catch (Exception ex) { LocalError(ex); }
        }

        void ResetDeckStatus()
        {
            deckTotal = deckAdded = 0;
            editorStamp = editorTarget = null;
            if (currentEditor.Checked)
            {
                deckProgress.Text = T("请在游戏中打开目标卡组。导入前将显示卡组名称及卡片数量，确认后备份并保存。",
                    "Open the deck in the game. Check its name and size before confirming the backup and import.");
                deckProgress.ForeColor = Muted;
                return;
            }
            deckProgress.Text = T("只导入主卡组和额外卡组。替换前会备份，保存后回读核对。\r\n此功能不会合成、购买或分解卡片。",
                "Only the Main and Extra Decks are imported. Back up before replacement and verify after saving.\r\nThis tool never crafts, buys or dismantles cards.");
            deckProgress.ForeColor = Muted;
        }
    }
}
