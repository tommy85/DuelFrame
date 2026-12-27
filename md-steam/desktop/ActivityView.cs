using System;
using System.Collections.Generic;
using System.Drawing;
using System.Text;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        readonly List<KeyValuePair<string, bool>> history = new List<KeyValuePair<string, bool>>();
        Form viewer;
        TextBox transcript, query;
        CheckBox includeDetails, follow;
        Label matchCount;
        int matches;

        void ResetActivity()
        {
            StopProgress();
            if (viewer != null) viewer.Close();
            history.Clear();
            console.Clear();
        }

        bool Matches(string message, bool detail)
        {
            return (!detail || includeDetails.Checked) &&
                message.IndexOf(query.Text.Trim(), StringComparison.CurrentCultureIgnoreCase) >= 0;
        }

        void ShowCount()
        {
            matchCount.Text = String.Format(T("显示 {0} / {1} 行", "{0} of {1} lines"), matches, history.Count);
        }

        void AddActivity(string message, bool detail)
        {
            history.Add(new KeyValuePair<string, bool>(message, detail));
            if (viewer == null) return;
            if (follow.Checked && Matches(message, detail))
            {
                transcript.AppendText(message + Environment.NewLine);
                matches++;
            }
            ShowCount();
        }

        void FilterActivity()
        {
            var content = new StringBuilder();
            matches = 0;
            foreach (var item in history)
            {
                if (!Matches(item.Key, item.Value)) continue;
                content.AppendLine(item.Key);
                matches++;
            }
            transcript.Text = content.ToString();
            if (follow.Checked)
            {
                transcript.Select(transcript.TextLength, 0);
                transcript.ScrollToCaret();
            }
            ShowCount();
        }

        void OpenActivity()
        {
            if (viewer != null)
            {
                viewer.WindowState = FormWindowState.Normal;
                viewer.Activate();
                return;
            }
            viewer = new Form {
                Icon = Icon, Text = T("DuelFrame  ·  活动记录", "DuelFrame  ·  Activity"),
                StartPosition = FormStartPosition.CenterParent, Font = Face(14), AutoScaleMode = AutoScaleMode.None,
                MinimumSize = new Size(816, 350), ClientSize = new Size(900, 520), BackColor = Paper
            };
            TextAt(viewer, T("筛选", "Filter"), 18, 15, 52, 30, 14, Ink, true);
            query = Place(viewer, new TextBox { AccessibleName = T("按帧号、卡名或动作筛选", "Filter by frame, card or action") },
                          70, 18, 264, 28);
            includeDetails = Place(viewer, new CheckBox { Text = T("显示细节", "Details"), Checked = true }, 355, 15, 110, 30);
            follow = Place(viewer, new CheckBox { Text = T("跟随最新", "Live updates"), Checked = true }, 475, 15, 136, 30);
            matchCount = TextAt(viewer, "", 630, 15, 250, 30, 13, Muted);
            matchCount.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            matchCount.TextAlign = ContentAlignment.MiddleRight;
            transcript = Place(viewer, new TextBox {
                Multiline = true, ReadOnly = true, MaxLength = 0, ScrollBars = ScrollBars.Vertical, WordWrap = true,
                BorderStyle = BorderStyle.None, BackColor = Navy, ForeColor = Color.FromArgb(213, 239, 235),
                Font = Face(14), AccessibleName = T("本次活动记录", "Session activity")
            }, 18, 60, 864, 410);
            transcript.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            TextAt(viewer, T("取消「跟随最新」可暂停滚动。支持按帧号、卡名或动作筛选，按 Ctrl+C 复制。",
                             "Pause live updates to read. Filter by frame, card or action. Ctrl+C copies text."),
                     18, 477, 606, 33, 13, Muted).Anchor = AnchorStyles.Left | AnchorStyles.Bottom;
            ButtonAt(viewer, T("逐帧输入与输出", "Frame input / output"), 708, 477, 174, ShowFrames, true)
                .Anchor = AnchorStyles.Right | AnchorStyles.Bottom;
            query.TextChanged += delegate { FilterActivity(); };
            includeDetails.CheckedChanged += delegate { FilterActivity(); };
            follow.CheckedChanged += delegate { if (follow.Checked) FilterActivity(); };
            viewer.FormClosed += delegate { viewer = null; };
            viewer.Shown += delegate { FilterActivity(); query.Focus(); };
            viewer.Show(this);
        }
    }
}
