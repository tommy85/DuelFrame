using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        void Save()
        {
            prefs.SimulateOutput = simulate.Checked;
            prefs.UpdateTables = autoTables.Checked;
            prefs.Deck = file.Text.Trim();
            prefs.Server = server.Text.Trim();
            prefs.ProtectedRoomKey = EncryptRoomKey(prefs.Server, roomKey.Text);
            prefs.Python = File.Exists(EmbeddedPython) ? EmbeddedPython : python.Text.Trim();
            prefs.Engine = engine.Text.Trim();
            prefs.Logs = logs.Text.Trim();
            if (prefs.Logs.Length == 0) prefs.Logs = Path.Combine(Store, "runs");
            prefs.Logs = Path.GetFullPath(prefs.Logs);
            var paths = json.Deserialize<Profile>(json.Serialize(prefs));
            if (paths.Python == EmbeddedPython) paths.Python = "python.exe";
            if (paths.Engine == Path.Combine(Home, "engine")) paths.Engine = "";
            File.WriteAllText(SettingsFile, json.Serialize(paths), new UTF8Encoding(false));
        }
        void AuditStatus(bool stopped, bool ok)
        {
            replayStatus.ForeColor = stopped || ok ? Accent : Color.Firebrick;
            if (stopped) { replayStatus.Text = T("已停止复验。", "Verification stopped."); return; }
            string fileName = Path.Combine(running, "audit.json");
            try
            {
                if (!ok || !File.Exists(fileName)) throw new InvalidDataException();
                var data = json.Deserialize<Dictionary<string, object>>(File.ReadAllText(fileName, Encoding.UTF8));
                var views = ((System.Collections.IEnumerable)data["views"]).Cast<Dictionary<string, object>>().ToList();
                if (!(bool)data["complete"] || views.Count == 0) throw new InvalidDataException();
                string scope = views.All(v => v.ContainsKey("through_end") && (bool)v["through_end"])
                    ? T("终局、回合数与 LP 一致", "Result, turns and LP verified")
                    : T("旧录像仅到最后一问", "Legacy recording through last prompt only");
                replayStatus.Text = String.Format(T("复验通过    {0}\r\n{1} 次询问    {2} 行公开事件",
                    "Verified    {0}\r\n{1} prompts    {2} public events"), scope,
                    views.Sum(v => Convert.ToInt32(v["questions"])), views.Sum(v => Convert.ToInt32(v["rows"])));
                if (views.All(v => v.ContainsKey("alternate_responses")))
                    replayStatus.Text += String.Format(T("\r\n影子检查点 {0} 个    内部改选 {1} 次",
                        "\r\nShadow checkpoints {0}    Alternate responses {1}"),
                        views.Sum(v => Convert.ToInt32(v["decision_points"])),
                        views.Sum(v => Convert.ToInt32(v["alternate_responses"])));
                if (data.ContainsKey("original_failure") && (bool)data["original_failure"])
                    replayStatus.Text += T("\r\n原录像有失败记录，此处仅反映本次复验。",
                        "\r\nThe original run failed. These results apply to this verification.");
            }
            catch (Exception ex)
            {
                Trace(ex.ToString());
                replayStatus.Text = T("复验未通过，请查看本局诊断文件。", "Verification failed. See the diagnostic file.");
            }
        }
        void OpenFolder()
        {
            try
            {
                Save();
                Directory.CreateDirectory(prefs.Logs);
                Process.Start("explorer.exe", Quote(Path.GetFullPath(prefs.Logs)));
            }
            catch (Exception error) { LocalError(error); }
        }
        void State(bool busy)
        {
            if (!busy)
            {
                ReleaseStopKey();
                stopKey.Text = T("操作时按 F8 全局停止", "F8 stops all input while running");
                stopKey.ForeColor = Muted;
            }
            foreach (var button in actions.Concat(room).Concat(output)) button.Enabled = !busy;
            foreach (Control control in new Control[] { language, file, server, roomKey, python, engine, logs, recipe, replace, templates, replay, authorized, continuous, simulate })
                control.Enabled = !busy;
            currentEditor.Enabled = !busy;
            autoTables.Enabled = !busy;
            tableUpdate.Enabled = !busy && !checkingTables;
            replace.Enabled = !busy && !currentEditor.Checked;
            foreach (var t in turns) t.Enabled = !busy && Mode != "solo";
            if (!busy) UpdateListen();
            stopDeck.Enabled = stopAudit.Enabled = stop.Enabled = busy;
            badge.Text = busy ? T("●   运行中", "●   Running") : T("○   等待启动", "○   Ready");
            badge.BackColor = busy ? Mint : Color.FromArgb(226, 233, 242);
            badge.ForeColor = busy ? Accent : Muted;
        }
        void Stop() { RequestStop("button"); }

        void RequestStop(string source)
        {
            if (child == null || !stop.Enabled) return;
            try { MarkStopped(stopFile, source); }
            catch (Exception ex) { StopError(ex); return; }
            Stopping(source);
        }
        void StopError(Exception ex)
        {
            stopKey.Text = T("无法停止，请检查本地目录权限", "Cannot stop. Check folder permissions.");
            stopKey.ForeColor = Color.Firebrick;
            Trace(ex.ToString()); Write(stopKey.Text);
        }
        void Stopping(string source)
        {
            stopKey.Text = T("正在停止本次操作", "Stopping this session");
            badge.Text = T("正在停止", "Stopping");
            Trace("stop requested " + source);
            string where = source == "hotkey" ? T("已按 F8。", "F8 pressed. ") :
                source == "close" ? T("已请求关闭窗口。", "Window close requested. ") :
                T("已点击停止。", "Stop clicked. ");
            Write(where + T("正在停止，游戏保持打开。", "Stopping. The game will stay open."));
            stopDeck.Enabled = stopAudit.Enabled = stop.Enabled = false;
        }
        void ClosingStudio(object sender, FormClosingEventArgs e)
        {
            if (child != null)
            {
                RequestStop("close");
                e.Cancel = true;
                Write(T("操作结束后即可关闭窗口。", "You can close the window once the session stops."));
            }
            else
            {
                try { Save(); }
                catch (Exception error) { LocalError(error); }
            }
        }
        static string Quote(string s)
        {
            var buffer = new StringBuilder("\"");
            int n = 0;
            foreach (char c in s)
            {
                if (c == '\\') { n++; continue; }
                buffer.Append('\\', c == '"' ? n * 2 + 1 : n);
                n = 0;
                buffer.Append(c);
            }
            return buffer.Append('\\', n * 2).Append('"').ToString();
        }

        void Run(string command, List<string> args, bool confirmEditor = false)
        {
            if (child != null) return;
            bool probe = args.Contains("--plugin-only");
            try
            {
                Save();
                if (command != "audit" && !File.Exists(Reader))
                    throw new InvalidOperationException(T("缺少内置只读组件，请重新安装 DuelFrame。",
                        "The bundled reader is missing. Reinstall DuelFrame."));
                if (prefs.Python == "") throw new InvalidOperationException("请在连接设置中选择 python.exe。");
                if (command == "decks")
                {
                    if (!File.Exists(prefs.Deck)) throw new InvalidOperationException("请选择可用的 YDK 文件。");
                    args.AddRange(new[] { "--deck", prefs.Deck });
                }
                if (command == "play" || command == "stats" || command == "check" && !probe) ResetActiveDeck();
                if (command == "stats") args.AddRange(new[] { "--mode", Mode });
                if (command == "check" && !probe) args.Add("--selected");
                if (command == "play" || command == "check")
                    args.AddRange(new[] { "--mode", Mode,
                        "--output", prefs.Direct ? "engine" : "mouse", "--server", prefs.Server });
                if (command == "play")
                {
                    if (ranked && !authorized.Checked)
                        throw new InvalidOperationException("请先确认本次测试已取得 Konami 授权。");
                    if (ranked) args.Add("--konami-authorized");
                    if (simulate.Checked) args.Add("--simulate-output");
                    if (Mode != "solo") args.AddRange(new[] { "--turn", prefs.Second ? "second" : "first" });
                    if (Mode != "solo" && continuous.Checked) args.Add("--continuous");
                }
                if (command != "decks" && command != "stats" && prefs.Engine != "") args.AddRange(new[] { "--game", prefs.Engine });
                if (command == "decks") ResetDeckStatus();
                if (command == "play") Switches();
                if (command == "audit")
                {
                    if (prefs.Engine == "") throw new InvalidOperationException("请在连接设置中选择规则引擎目录。");
                    replayStatus.ForeColor = Muted;
                    replayStatus.Text = T("正在复验本方录像…", "Verifying this replay…");
                }
                running = Path.Combine(prefs.Logs, DateTime.Now.ToString("yyyyMMdd-HHmmss-") + Guid.NewGuid().ToString("N").Substring(0, 6));
                Directory.CreateDirectory(running);
                // The foreground key must work even with a remote log directory.
                string session = Guid.NewGuid().ToString("N");
                string controls = Path.Combine(Store, "stops");
                Directory.CreateDirectory(controls);
                stopFile = Path.Combine(controls, session);
                bool sendsInput = command == "play" || command == "decks" && args.Contains("--save");
                args.AddRange(new[] { "--out", running, "--stop", stopFile });
                args.InsertRange(0, new[] { "-I", "-B", "-u", "-X", "utf8", Path.Combine(Home, "launch.py"), command });
                var info = new ProcessStartInfo(prefs.Python, String.Join(" ", args.Select(Quote)));
                info.WorkingDirectory = Home;
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.RedirectStandardError = info.RedirectStandardOutput = true;
                info.StandardOutputEncoding = info.StandardErrorEncoding = Encoding.UTF8;
                info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                info.EnvironmentVariables["DUELFRAME_LANG"] = prefs.English ? "en" : "zh";
                info.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
                info.EnvironmentVariables["DUELFRAME_SESSION"] = session;
                ConfigureRoom(info, command == "play" || command == "check" && !probe);
                var p = new Process { StartInfo = info, EnableRaisingEvents = true };
                p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { ClientLine(e.Data, false); };
                p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { ClientLine(e.Data, true); };
                p.Exited += delegate {
                    p.WaitForExit();
                    BeginInvoke(new Action(delegate {
                        bool stopped = File.Exists(stopFile);
                        StopProgress();
                        State(false);
                        badge.Text = stopped ? T("已停止", "Stopped") : p.ExitCode == 0 ? T("已完成", "Complete") : T("请检查记录", "Check log");
                        if (p.ExitCode != 0 && !stopped) badge.ForeColor = Color.FromArgb(162, 64, 18);
                        if (command == "audit") AuditStatus(stopped, p.ExitCode == 0);
                        if (command == "play" && Directory.Exists(running))
                        {
                            string path = Directory.EnumerateFiles(running, "*.jsonl.gz").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
                            if (path != null) replay.Text = path;
                        }
                        Trace("exit " + p.ExitCode);
                        if (stopped) Write(T("已停止。", "Stopped."));
                        else if (p.ExitCode != 0) Write(FailureMessage(command));
                        else if (probe) Write(T("引擎直出已连接，仍需手动开始监听。", "Engine connected. Start listening when ready."));
                        else if (command == "check") Write(T("检查通过，游戏和推理服务已连接。", "Checks passed. Game and server connected."));
                        else if (command == "audit") Write(replayStatus.Text);
                        logPath = null;
                        child = null;
                        if (command == "play")
                        {
                            authorized.Checked = continuous.Checked = false;
                            Switches();
                        }
                        UpdateListen();
                        bool confirm = confirmEditor && !stopped && p.ExitCode == 0 && currentEditor.Checked;
                        p.Dispose();
                        if (confirm) ConfirmOpenEditor();
                    }));
                };
                logPath = Path.Combine(running, "client.log");
                ResetActivity();
                failureCode = null;
                Write(T("记录目录  ", "Log folder  ") + running);
                State(true);
                if (command == "check")
                {
                    badge.Text = T("正在检查", "Checking");
                    Write(probe ? T("已选择引擎直出，正在检查游戏内插件…", "Engine selected. Checking the in-game plugin…")
                                : T("正在检查游戏、卡组、推理服务和规则文件…", "Checking game, deck, inference server and rules files…"));
                }
                if (sendsInput) ArmStopKey();
                if (command == "play" && (ranked || continuous.Checked) && !stopKeyActive)
                    throw new InvalidOperationException("F8 未能注册。请释放快捷键后再启动排位测试或自动连打。");
                child = p;
                p.Start();
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();
            }
            catch (Exception error)
            {
                LocalError(error);
                if (child != null) child.Dispose();
                child = null;
                logPath = null;
                if (command == "play") authorized.Checked = continuous.Checked = false;
                State(false);
            }
        }

        void StartDuel() { Run("play", new List<string>()); }
        void Diagnose() { Run("check", new List<string>()); }
        void Audit()
        {
            if (!File.Exists(replay.Text.Trim())) { Write(T("请先选择一个录像文件。", "Choose a replay first.")); return; }
            Run("audit", new List<string> { replay.Text.Trim() });
        }
        void DeckAction(bool apply)
        {
            var args = new List<string>();
            if (currentEditor.Checked)
            {
                // Read the exact draft before showing a confirmation that identifies it.
                args.Add("--current");
                Run("decks", args, apply);
                return;
            }
            if (apply)
            {
                string name = recipe.Text.Trim(), target = replace.Text.Trim();
                if (name == "") { Write(T("请填写卡组的保存名称。", "Enter a deck name.")); return; }
                string question = target == "" ? String.Format(T("将新建卡组「{0}」。", "Create the deck “{0}”."), name)
                    : String.Format(T("将备份并替换「{0}」，保存为「{1}」。", "Back up “{0}” and replace it with “{1}”."), target, name);
                if (MessageBox.Show(this, question + T("\n导入期间请保持游戏在前台。继续吗？",
                        "\nKeep the game in the foreground while importing. Continue?"),
                        T("核对导入目标", "Confirm import"), MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2)
                    != DialogResult.Yes) return;
                args.AddRange(new[] { "--save", "--name", name });
                if (target != "") args.AddRange(new[] { "--replace", target });
                if (templates.Checked) args.Add("--allow-missing");
            }
            Run("decks", args);
        }

        void ConfirmOpenEditor()
        {
            if (String.IsNullOrEmpty(editorStamp) || String.IsNullOrEmpty(editorTarget))
            {
                Write(T("未能确认当前卡组，未执行导入。", "No changes made. Could not identify the open deck."));
                return;
            }
            string name = recipe.Text.Trim();
            if (name == "") { Write(T("请填写卡组的保存名称。", "Enter a deck name.")); return; }
            string summary = deckProgress.Text + Environment.NewLine + Environment.NewLine
                + String.Format(T("备份当前内容并保存为「{0}」？请保持卡组编辑器打开。", "Back up the open deck and save as “{0}”? Keep the deck editor open."), name);
            if (MessageBox.Show(this, summary, T("核对导入目标", "Confirm import"),
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2)
                    != DialogResult.Yes) return;
            var args = new List<string> { "--current", "--expect-current", editorStamp, "--name", name, "--save" };
            if (templates.Checked) args.Add("--allow-missing");
            Run("decks", args);
        }
    }
}
