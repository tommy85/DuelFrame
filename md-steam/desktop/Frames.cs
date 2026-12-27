using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;
using Data = System.Collections.Generic.Dictionary<string, object>;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        static object[] Items(Data data, string key)
        {
            object items;
            var list = data.TryGetValue(key, out items) ? items as System.Collections.IList : null;
            return list == null ? new object[0] : list.Cast<object>().ToArray();
        }

        static Data ObjectAt(Data data, string key)
        {
            object value;
            return data.TryGetValue(key, out value) ? value as Data : null;
        }

        // Read only this local session. The file remains open for writes
        // during a duel, so ignore a single unfinished line at the end.
        List<Data> FrameRows(string path, int frame, out int last)
        {
            var result = new List<Data>();
            last = 0;
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var input = new StreamReader(file, Encoding.UTF8))
            {
                string line;
                var reader = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
                while ((line = input.ReadLine()) != null)
                {
                    if (line.Length == 0) continue;
                    if (input.EndOfStream && !line.EndsWith("}", StringComparison.Ordinal)) break;
                    var d = reader.Deserialize<Data>(line);
                    int n = Number(d, "seq");
                    if (n < 0) continue;
                    if ((string)d["event"] == "input") last = n;
                    if (n == frame || Items(d, "frames").Any(x => Convert.ToInt32(x) == frame) ||
                        Items(d, "pending").Any(x => Convert.ToInt32(x) == frame)) result.Add(d);
                }
            }
            return result;
        }

        string FrameText(List<Data> rows, bool raw)
        {
            var text = new StringBuilder();
            if (raw)
            {
                var writer = new System.Web.Script.Serialization.JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
                foreach (var row in rows) text.AppendLine(writer.Serialize(row)).AppendLine();
                return text.ToString();
            }
            var input = rows.FirstOrDefault(x => (string)x["event"] == "input");
            if (input == null) return T("这帧还没有输入。", "No input for this frame yet.");
            var request = ObjectAt(input, "request");
            var board = ObjectAt(ObjectAt(request, "frame"), "board");
            var lp = Items(board, "lp");
            int me = Number(board, "my_player");
            text.AppendFormat(T("第 {0} 回合    {1}    {2}    我方 LP {3}    对方 LP {4}",
                                "Turn {0}    {1}    {2}    Your LP {3}    Opponent LP {4}"),
                Number(board, "turn") + 1, Number(board, "turn_player") == me ? T("我方", "Your turn") : T("对方", "Opponent’s turn"),
                Phase(Number(board, "phase")), lp[me], lp[1-me]).AppendLine();
            var output = rows.FirstOrDefault(x => (string)x["event"] == "output");
            int choice = output == null ? -1 : Number(output, "index");
            var options = Items(input, "options");
            text.AppendLine().AppendFormat(T("游戏输入    {0} 个候选    {1} 条事件", "Game input    {0} options    {1} events"),
                                           options.Length, Items(request, "events").Length).AppendLine();
            if (options.Length == 0) text.AppendLine(T("只跟随局面，没有请求选择。", "Observation only. No choice requested."));
            foreach (Data option in options)
                text.AppendFormat("{0} {1,3}    {2}    {3}", Number(option, "row") == choice + 1 ? "▶" : "  ",
                                  option["row"], Prompt(option), Choice(option)).AppendLine();
            text.AppendLine().AppendLine(T("推理服务输出", "Inference server output"));
            if (output == null) text.AppendLine(T("没有收到回答。", "No reply received."));
            else
            {
                text.AppendLine((choice < 0 ? T("未选择", "No selection") : T("选择第 ", "Selected row ") + (choice + 1) + T(" 项", "")) + Timing(output));
                var sdk = ObjectAt(output, "sdk");
                if (sdk == null || !sdk.ContainsKey("batches"))
                    text.AppendLine(T("服务未附带 SDK 输入输出。", "The service did not attach an SDK trace."));
                else if (Items(sdk, "batches").Length == 0)
                    text.AppendLine(T("本帧没有新的 SDK 消息。", "No new SDK messages for this frame."));
                else foreach (Data batch in Items(sdk, "batches"))
                {
                    text.AppendFormat(T("SDK 1.9 输入    {0} 条消息", "SDK 1.9 input    {0} messages"), Items(batch, "messages").Length).AppendLine();
                    text.AppendLine(batch["response"] == null ? T("无需回答", "No reply required") :
                        T("SDK 回答（十六进制）    ", "SDK response (hex)    ") + batch["response"]);
                }
            }
            text.AppendLine().AppendLine(T("执行与确认", "Input and confirmation"));
            bool sent = false;
            foreach (Data row in rows)
            {
                string kind = (string)row["event"];
                var d = ObjectAt(row, "data");
                if (kind == "control")
                {
                    switch ((string)row["action"])
                    {
                        case "click":
                            text.AppendLine(T("鼠标    ", "Mouse    ") + Surface((string)d["kind"]) +
                                ((bool)d["ok"] ? T("    已操作", "    Sent") : T("    未完成", "    Incomplete"))); break;
                        case "button pressed": text.AppendLine(T("游戏捕获鼠标按下", "Game captured the mouse press")); break;
                        case "window paused": text.AppendLine(T("切到后台，暂停输入", "Background. Input paused")); break;
                        case "window resumed": text.AppendLine(T("已回前台，重新核对", "Foreground. Checking the prompt")); break;
                        case "engine issued": text.AppendLine(T("已发送引擎指令", "Engine command issued")); break;
                        case "solo click": text.AppendLine(T("已发送单人关卡点击", "Solo click issued")); break;
                    }
                }
                else if (kind == "receipt")
                {
                    sent = true;
                    text.AppendLine(FrameTag(d) + ReceiptStatus((string)d["status"]) + Timing(d));
                }
                else if (kind == "interrupted")
                    text.AppendLine(d != null && d.ContainsKey("stopped") && (bool)d["stopped"] ?
                        T("监听已手动停止。", "Listening was stopped manually.") : T("本局中断。", "Duel interrupted."));
            }
            if (!sent && choice >= 0) text.AppendLine(T("尚未记录本次操作的回执。", "No receipt recorded for this choice yet."));
            text.AppendLine().AppendLine(T("勾选「原始数据」可查看完整局面、候选参数和 SDK 原始字节。",
                                           "Select Raw data for the full board, option parameters and SDK bytes."));
            return text.ToString();
        }

        void ShowFrames()
        {
            var panel = new Form {
                Icon = Icon, StartPosition = FormStartPosition.CenterParent,
                Text = T("DuelFrame  ·  逐帧输入与输出", "DuelFrame  ·  Frame input / output"),
                Font = Face(14), BackColor = Paper, AutoScaleMode = AutoScaleMode.None,
                MinimumSize = new Size(858, 370), ClientSize = new Size(928, 592)
            };
            var files = Place(panel, new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList,
                AccessibleName = T("对局", "Duel") }, 16, 20, 276, 32);
            var frame = Place(panel, new NumericUpDown { Minimum = 1, Maximum = Int32.MaxValue,
                AccessibleName = T("帧号", "Frame") }, 353, 20, 87, 28);
            TextAt(panel, "#", 330, 15, 22, 31, 16, Ink, true);
            var raw = Place(panel, new CheckBox { Text = T("原始数据", "Raw data") }, 610, 15, 120, 34);
            var message = Place(panel, new TextBox {
                Multiline = true, ReadOnly = true, MaxLength = 0, ScrollBars = ScrollBars.Vertical,
                BorderStyle = BorderStyle.None, BackColor = Navy, ForeColor = Color.White, Font = Face(15),
                AccessibleName = T("帧详情", "Frame details")
            }, 16, 65, 896, 508);
            message.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            int desired;
            if (!Int32.TryParse(query.Text.Trim().TrimStart('#'), out desired) || desired < 1) desired = 0;
            List<string> paths = new List<string>();
            bool loading = false;
            Action<bool> refresh = latest => {
                if (loading || files.SelectedIndex < 0) return;
                loading = true;
                try
                {
                    int n = (int)frame.Value, last;
                    var rows = FrameRows(paths[files.SelectedIndex], n, out last);
                    if (latest && last > 0 && n != last)
                    {
                        frame.Value = last;
                        rows = FrameRows(paths[files.SelectedIndex], last, out last);
                    }
                    message.Text = FrameText(rows, raw.Checked);
                    message.Select(0, 0);
                    message.ScrollToCaret();
                }
                catch (Exception error)
                {
                    Trace(error.ToString());
                    message.Text = T("未能读取该帧。请检查文件是否完整。", "Cannot read this frame. Check the file.");
                }
                finally { loading = false; }
            };
            Action<string> add = path => {
                paths.Add(path);
                string name = Path.GetFileName(path);
                files.Items.Add(name.Length >= 24 ? name.Substring(0, 24) : name);
            };
            ButtonAt(panel, "‹", 299, 12, 30, delegate { if (frame.Value > 1) frame.Value--; });
            ButtonAt(panel, "›", 446, 12, 34, delegate { if (frame.Value < frame.Maximum) frame.Value++; });
            ButtonAt(panel, T("最新帧", "Latest"), 487, 12, 103, delegate { refresh(true); });
            ButtonAt(panel, T("打开记录", "Open file"), 786, 12, 126, delegate {
                using (var dialog = new OpenFileDialog {
                    Title = T("打开逐帧日志", "Open a frame trace"), InitialDirectory = prefs.Logs,
                    Filter = T("逐帧日志|*.steps.jsonl", "Frame trace|*.steps.jsonl")
                })
                {
                    if (dialog.ShowDialog(panel) != DialogResult.OK) return;
                    if (!paths.Contains(dialog.FileName)) add(dialog.FileName);
                    files.SelectedIndex = paths.IndexOf(dialog.FileName);
                    refresh(true);
                }
            }).Anchor = AnchorStyles.Top | AnchorStyles.Right;
            try
            {
                if (running != null && Directory.Exists(running))
                    foreach (string path in Directory.GetFiles(running, "*.steps.jsonl").OrderByDescending(File.GetLastWriteTimeUtc))
                        add(path);
            }
            catch (IOException error) { Trace(error.ToString()); }
            catch (UnauthorizedAccessException error) { Trace(error.ToString()); }
            if (desired > 0) frame.Value = desired;
            if (paths.Count != 0) files.SelectedIndex = 0;
            else message.Text = T("本次还没有逐帧日志。可打开以前保存的记录。", "No frame trace yet. You can open a saved file.");
            files.SelectedIndexChanged += delegate { refresh(false); };
            frame.ValueChanged += delegate { refresh(false); };
            raw.CheckedChanged += delegate { refresh(false); };
            panel.Shown += delegate { refresh(desired == 0); };
            panel.Show(viewer);
        }
    }
}
