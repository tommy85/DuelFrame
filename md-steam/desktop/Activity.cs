using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        string failureCode;
        static void Append(string path, string text)
        {
            try { File.AppendAllText(path, text + Environment.NewLine, new UTF8Encoding(false)); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        void Trace(string line)
        {
            if (logPath != null) Append(Path.Combine(running, "diagnostic.log"), line);
        }

        void Write(string line, bool detail = false)
        {
            if (String.IsNullOrWhiteSpace(line) || IsDisposed) return;
            string message = DateTime.Now.ToString("HH:mm:ss.fff") + "    " + line.Replace("\r\n", "   ").Replace('\n', ' ');
            if (logPath != null) Append(logPath, message);
            AddActivity(message, detail);
            if (detail) return;
            if (console.TextLength > 100000)
            {
                int previousLine = console.GetLineFromCharIndex(console.TextLength / 2);
                console.Select(0, console.GetFirstCharIndexFromLine(previousLine));
                console.SelectedText = "";
            }
            console.AppendText("  " + message + Environment.NewLine);
            console.SelectionStart = console.TextLength;
            console.ScrollToCaret();
        }

        void LocalError(Exception error)
        {
            Trace(error.ToString());
            string why = error.Message;
            if (why.Contains("Room key")) Write(T("密钥格式有误。请粘贴服务端配置的单行密钥。", "Enter the single-line key configured on the server."));
            else if (why.Contains("F8")) Write(T("请释放 F8 快捷键后再启动。", "Free the F8 shortcut before starting."));
            else if (why.Contains("YDK")) Write(T("请选择可用的 YDK 文件。", "Choose a readable YDK file."));
            else if (why.Contains("Konami")) Write(T("请先确认已取得 Konami 授权。", "Confirm you have Konami’s permission first."));
            else Write(T("未能完成操作，请检查文件路径、连接设置和目录权限。", "Check your file paths, server settings and folder permissions."));
        }

        string FailureMessage(string command)
        {
            string why;
            switch (failureCode)
            {
                case "tables":
                    why = command == "audit" ? T("找不到录像对应的本地卡表，请恢复原卡表后复验。", "Restore the recording's table version locally and try again.")
                        : T("卡表版本不一致。请在连接设置中检查卡表更新，并让推理服务加载同一版卡表。",
                            "Card tables differ. Check for updates in Settings and load the same release on the server.");
                    break;
                case "editor":
                    why = T("请打开目标卡组并重新核对。编辑器已关闭、切换或内容已改变。",
                        "Open the target deck and check again. The editor closed or the selection changed."); break;
                case "deck":
                    why = T("无法读取当前卡组。请在所选模式中查看本方自组卡组后返回。", "Cannot read the selected deck. Open your own deck in this mode, then return."); break;
                case "mismatch":
                    why = T("牌表与开局不一致。请在游戏中确认卡组后重新监听。", "Deck mismatch. Check the in-game deck before listening again."); break;
                case "late":
                    why = T("没有完整的开局信息。请在下一局前开始监听。", "The opening was missed. Start listening before the next duel."); break;
                case "access":
                    why = T("请检查连接设置中的推理密钥和服务地址。公网连接需使用 HTTPS。",
                            "Check the Room key and URL in Settings. Use HTTPS over the internet."); break;
                case "service":
                    why = T("推理服务未就绪，请检查地址和 SDK 1.9。", "The inference server is unavailable. Check the URL and SDK 1.9."); break;
                case "game":
                    why = T("无法读取游戏，请检查客户端和当前对局模式。", "Cannot read the game. Check the client and selected mode."); break;
                case "plugin":
                    why = T("未连接到游戏内的 DuelFrame.Desktop.dll。房间或排位可切换到鼠标点击。",
                        "The game did not acknowledge DuelFrame.Desktop.dll. Use Mouse for Room or Ranked."); break;
                case "input":
                    why = T("未确认游戏操作。请检查游戏前台窗口。", "Input was not confirmed. Check the game window."); break;
                case "capture":
                    why = T("游戏没有确认鼠标按下或松开。", "The game did not confirm the mouse press or release."); break;
                case "reader":
                    why = T("本机对局事件读取进程已断开。", "The local duel event reader disconnected."); break;
                case "event":
                    why = T("收到的对局事件不完整，已保存本局记录。", "An incomplete duel event was recorded."); break;
                case "timing":
                    why = T("未收到开局时点的回执，也未看到可操作的提示。", "No opening response or playable prompt was observed."); break;
                case "result":
                    why = T("对局连接已结束，未收到胜负结果。", "The duel connection closed before reporting the result."); break;
                case "popup":
                    why = T("出现额外弹窗，请先在游戏中处理。", "Handle the unexpected dialog in the game."); break;
                case "rematch":
                    why = T("无法确认原匹配页面，已停止连打。", "Could not confirm the original lobby. Auto-rematch stopped."); break;
                case "shadow":
                    why = T("对局记录与影子引擎不一致，已保存现场。", "A replay mismatch was recorded. The diagnostic log is available."); break;
                case "rules":
                    why = T("请检查本机规则文件和版本。", "Check the local rules files and version."); break;
                case "missing":
                    why = T("卡组缺卡，请先预览持有情况。", "Cards are missing. Check your collection first."); break;
                case "ydk":
                    why = T("无法读取牌表，请检查卡号和文件格式。", "Cannot read this deck. Check the card numbers and file format."); break;
                default:
                    why = command == "decks" ? T("没有完成导入，请检查卡组名称、空位和编辑器。", "Import incomplete. Check the deck name, available slots and editor.")
                        : command == "audit" ? T("复验未通过，请查看诊断文件。", "Verification failed. See the diagnostic file.")
                        : T("操作未完成，可导出原始日志排查。", "Operation interrupted. Export the raw log for details."); break;
            }
            return command == "play" ? T("已停止。如在对局中，请手动接管。", "Stopped. Take over any active duel. ") + why : why;
        }

        void UpdateDeck(Dictionary<string, object> data)
        {
            object name;
            if (!data.TryGetValue("event", out name)) return;
            switch ((string)name)
            {
                case "failure": failureCode = (string)data["code"]; return;
                case "check":
                    string item = (string)data["item"], status = (string)data["status"];
                    if (status == "failed" && failureCode == null) failureCode = item;
                    if (status == "ok")
                    {
                        string label = item == "plugin" ? T("桌面插件", "Desktop plugin") :
                            item == "game" ? T("游戏客户端", "Game client") :
                            item == "service" ? T("SDK 1.9 推理服务", "SDK 1.9 server") :
                            item == "deck" ? T("本方卡组", "Your deck") : T("本机规则文件", "Rules files");
                        Write(label + T("检查通过。", " verified."));
                    }
                    return;
                case "active":
                    ResetHistory();
                    activeDeck.Text = Convert.ToString(data["name"]);
                    if (activeDeck.Text == "") activeDeck.Text = T("游戏内卡组", "In-game deck");
                    activeDeck.ForeColor = Ink;
                    deckInfo.Text = String.Format(T("主卡组 {0}    额外 {1}", "Main {0}    Extra {1}"), data["main"], data["extra"]);
                    Write(T("已读取本方卡组  ", "Selected deck  ") + activeDeck.Text + "    " + deckInfo.Text);
                    return;
                case "stats":
                    ShowHistory(data);
                    return;
                case "stats_error":
                    ResetHistory();
                    Write(T("本机战绩文件暂不可用，本局操作不受影响。", "Local stats unavailable. Play can continue."));
                    return;
                case "preview":
                    int missing = ((Dictionary<string, object>)data["missing"]).Values.Sum(x => Convert.ToInt32(x));
                    deckProgress.Text = String.Format(T("主卡组 {0} 张    额外 {1} 张    缺少 {2} 张",
                        "Main {0}    Extra {1}    Missing {2}"), data["main"], data["extra"], missing);
                    deckProgress.ForeColor = missing == 0 ? Accent : Color.Firebrick; break;
                case "target":
                    editorStamp = Convert.ToString(data["stamp"]);
                    editorTarget = String.Format(T("当前卡组「{0}」    主卡组 {1}    额外 {2}    ID {3}",
                        "Open deck “{0}”    Main {1}    Extra {2}    ID {3}"),
                        data["name"], data["main"], data["extra"], data["slot"]);
                    deckProgress.Text = editorTarget + Environment.NewLine + deckProgress.Text;
                    break;
                case "backup":
                    deckProgress.Text = T("已备份原卡组，正在核对编辑器。", "Backed up the original deck. Checking the editor."); break;
                case "editing":
                    deckTotal = Convert.ToInt32(data["distinct"]);
                    deckAdded = 0;
                    deckProgress.Text = String.Format(T("正在核对 {0} 种卡。", "Checking {0} distinct cards."), deckTotal); break;
                case "added":
                    if ((bool)data["ok"]) deckAdded++;
                    deckProgress.Text = String.Format(T("已添加 {0} / {1} 种卡。请保持游戏在前台。",
                        "Added {0} of {1} distinct cards. Keep the game in the foreground."), deckAdded, deckTotal);
                    return;
                case "verified":
                    object unchanged;
                    string verified = data.TryGetValue("unchanged", out unchanged) && Convert.ToBoolean(unchanged)
                        ? T("已核对卡组「{0}」，内容一致，无需保存。", "Verified “{0}”. No changes to save. ")
                        : T("已保存并核对卡组「{0}」。", "Saved and verified “{0}”. ");
                    deckProgress.Text = String.Format(verified, data["name"])
                        + ((bool)data["legal"] ? T("规则检查通过。", "Rules check passed.") : T("请核对游戏内限制。", "Check in-game restrictions."));
                    deckProgress.ForeColor = Accent; break;
                default: return;
            }
            Write(deckProgress.Text);
        }

        void ClientLine(string line, bool error)
        {
            if (line == null || IsDisposed) return;
            if (InvokeRequired) { BeginInvoke(new Action<string, bool>(ClientLine), line, error); return; }
            Trace(line);
            if (error || child == null || File.Exists(stopFile)) return;
            try
            {
                if (line.StartsWith("{\"event\"", StringComparison.Ordinal))
                {
                    UpdateDeck(json.Deserialize<Dictionary<string, object>>(line));
                    return;
                }
                if (line.StartsWith("通过  ")) return;
                if (line.StartsWith("待处理  ")) return;
                if (line.Length <= 9) return;
                string body = line.Substring(9);
                if (DuelLine(body)) return;
                if (body.StartsWith("waiting for a new") || body.StartsWith("等待手动进入"))
                {
                    Write(T("监听已就绪。请在游戏中手动开始首局。", "Listening. Start the first duel manually in the game."));
                    Waiting(T("等待你在游戏中开始首局", "Waiting for you to start the first duel"));
                }
                else if (body.StartsWith("waiting for rematch"))
                {
                    Write(T("下一局已就绪，正在核对匹配页面。", "Ready for the next duel. Checking the lobby."));
                    Waiting(T("正在核对匹配页面", "Checking the lobby"));
                }
                else if (body.StartsWith("ranked queue "))
                    Write(body.EndsWith("rating") ? T("已识别巅峰赛。", "Rating Duels selected.")
                        : T("已识别标准排位。", "Standard ranked duels selected."));
                else if (body.StartsWith("turn preference "))
                    Write(body.EndsWith("second") ? T("轮到我方选择时选后攻。", "Go second when given the choice.")
                        : T("轮到我方选择时选先攻。", "Go first when given the choice."));
                else if (body == "toss heads" || body == "toss tails")
                    Write(body == "toss heads" ? T("硬币正面，我方选择先后攻。", "Heads. We choose the turn order.")
                        : T("硬币反面，对手选择先后攻。", "Tails. The opponent chooses the turn order."));
                else if (body.StartsWith("对局操作 "))
                {
                    if (body.EndsWith("先攻") || body.EndsWith("后攻"))
                    {
                        Write(body.EndsWith("先攻") ? T("已选择先攻。", "Selected first.") : T("已选择后攻。", "Selected second."));
                        Waiting(T("等待开局信息", "Waiting for the opening"));
                    }
                    else if (body.EndsWith("开始下一局"))
                    {
                        Write(T("已请求下一局。", "Requested the next duel."));
                        Waiting(T("匹配中，等待开局信息", "Matchmaking. Awaiting the opening"));
                    }
                    else if (body.EndsWith("确认巅峰赛分数")) Write(T("已确认巅峰赛分数变化。", "Confirmed the rating change."));
                    else if (body.EndsWith("返回巅峰赛")) Write(T("正在返回巅峰赛页面。", "Returning to Rating Duels."));
                    else Write(T("已确认结算页面。", "Confirmed the result screen."));
                }
                else if (body.StartsWith("终局已核对")) Write(T("等待结算并返回当前模式。", "Waiting to return to the current mode."));
                else if (body == "window paused")
                {
                    paused = true;
                    elapsed.Stop();
                    StatusLine();
                    Write(T("游戏已切到后台，暂停操作。回到游戏后会自动继续。", "Game in background. Input resumes when you return to the game."));
                }
                else if (body == "window resumed")
                {
                    paused = false;
                    elapsed.Start();
                    StatusLine();
                    Write(T("游戏已回到前台，正在核对当前画面。", "Game active. Checking the current prompt."));
                }
                else if (body == "material mouse")
                    Write(T("当前插件不支持按位置选素材，使用前台鼠标核对并选择。", "This plugin needs a foreground click to select materials by position."));
                else if (body.StartsWith("engine issued "))
                {
                    string state = frameTag + T("已发出操作，等待游戏回执", "Action issued. Waiting for game receipt");
                    Write(state, true);
                    Waiting(state);
                }
                else if (body.StartsWith("on the screen is something else "))
                {
                    string state = frameTag + T("当前界面与选择不符，等待目标界面", "Waiting for the matching game window");
                    Write(state);
                    Waiting(state);
                }
                else if (body.StartsWith("client already answered timing "))
                    Write(T("游戏已自动回答开局时点。", "Game answered the opening window automatically."), true);
                else if (body.StartsWith("client already answered blind list "))
                    Write(T("游戏已完成盲选，已记录回执。", "The game completed a blind selection. Receipt recorded."), true);
                else if (body.StartsWith("local blind selection "))
                    Write(T("插件已随机选择一个背面位置，等待游戏确认。", "Selected a face-down position at random. Waiting for confirmation."), true);
                else if (body.StartsWith("notice issued "))
                    Write(T("已点击提示框的确认按钮，等待窗口关闭。", "Clicked the notice button. Waiting for dismissal."), true);
                else if (body.StartsWith("notice pending "))
                    Write(T("提示框暂时无法确认，正在核对按钮。", "Notice still open. Checking the button."), true);
                else if (body.StartsWith("notice closed "))
                    Write(T("已确认提示框关闭。", "Notice dismissed."), true);
                else if (body.StartsWith("draw "))
                    Write(body.StartsWith("draw true ") ? T("已执行抽卡操作。", "Draw input issued.") : T("正在等待抽卡操作。", "Draw pending."), true);
                else if (body.StartsWith("engine draw "))
                    Write(T("插件已推进抽牌动画，阶段 ", "Plugin advanced draw animation, stage ") + body.Substring("engine draw ".Length), true);
                else if (body.StartsWith("pointer moved "))
                    Write(T("已移动鼠标，保持对局活跃。", "Moved the pointer to keep the duel active."), true);
                else if (body == "simulation enabled")
                    Write(T("已启用仿真输出。", "Simulated output enabled."));
                else if (body.StartsWith("response delay "))
                    Write(T("仿真输出等待 ", "Simulated output delay ") + body.Substring("response delay ".Length) + T(" 毫秒。", " ms."), true);
                else if (body.StartsWith("engine waiting "))
                    Write(frameTag + T("插件正在核对当前窗口与可选项。", "The plugin is checking the current prompt and options."), true);
                else if (body.StartsWith("engine accepted "))
                    Write(T("桌面插件已接收指令，等待游戏回执。", "Plugin accepted the command. Waiting for game receipt."), true);
                else if (body.StartsWith("each chance to respond "))
                    Write(T("已开启全部响应时点。", "All response windows enabled."), true);
                else if (body.StartsWith("control retired "))
                    Write(T("按钮已随画面切换消失，正在核对新画面。", "Control closed during transition. Checking the new screen."), true);
                else if (body.StartsWith("attached "))
                    Write(T("桌面插件已连接本方席位。", "Desktop plugin attached to your seat."));
            }
            catch (Exception ex) { Trace(ex.ToString()); }
        }
    }
}
