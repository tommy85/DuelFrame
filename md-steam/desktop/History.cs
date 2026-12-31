using System;
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;
using Data = System.Collections.Generic.Dictionary<string, object>;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        readonly Label quickStats = new Label();
        Label historyTitle, historySource, historyNote, historyRecent;
        readonly Label[] metricTitle = new Label[6], metricValue = new Label[6], metricDetail = new Label[6];
        readonly Label[] past = new Label[10];

        void HistoryPage()
        {
            var p = pages[4];
            historyTitle = TextAt(p, "", 24, 10, 520, 23, 13, Muted, true);
            Place(p, historyDeck, 24, 34, 517, 32);
            historyDeck.DropDownStyle = ComboBoxStyle.DropDownList;
            historyDeck.Font = Face(15, true);
            historyDeck.MaxDropDownItems = 12;
            historyDeck.SelectedIndexChanged += delegate { RenderSelection(); };
            Work(p, "刷新当前卡组", 558, 23, 162, () => Run("stats", new List<string>()), false);
            for (int i = 0; i < metricValue.Length; i++)
            {
                var tile = Place(p, new Panel { BackColor = i == 0 ? Mint : Paper }, 24 + i % 3 * 236, 73 + i / 3 * 85, 224, 79);
                metricTitle[i] = TextAt(tile, "", 12, 3, 202, 21, 13, Ink, true);
                metricValue[i] = TextAt(tile, "", 11, 22, 202, 33, 23, i == 0 ? Accent : Ink, true);
                metricDetail[i] = TextAt(tile, "", 12, 53, 204, 22, 13, Muted);
            }
            historyRecent = TextAt(p, "", 24, 241, 365, 24, 13, Muted, true);
            for (int i = 0; i < past.Length; ++i)
            {
                past[i] = TextAt(p, "", 24 + i * 70, 267, 64, 33, 14, Ink, true);
                past[i].TextAlign = ContentAlignment.MiddleCenter;
            }
            historySource = TextAt(p, "", 390, 241, 330, 24, 12, Muted);
            historySource.TextAlign = ContentAlignment.MiddleRight;
            historyNote = TextAt(p, "", 24, 307, 699, 46, 12, Muted);
        }

        string HistoryMode()
        {
            return Mode == "solo" ? T("单人关卡", "Solo") : Mode == "room" ?
                T("私人房间", "Room") : T("排位测试", "Ranked test");
        }

        void ResetHistory()
        {
            activeScores = null;
            quickStats.Text = "";
            outputTips.SetToolTip(quickStats, "");
            UpdateDeckList(false);
        }

        void ClearMetrics()
        {
            historyTitle.Text = HistoryMode() + T("    /    最近使用的卡组", "    /    Recent decks");
            metricTitle[0].Text = T("卡组胜率", "Deck win rate");
            bool solo = Mode == "solo";
            metricTitle[1].Text = solo ? T("单人关卡总胜率", "All Solo decks") : T("卡组正面率", "Heads with this deck");
            metricTitle[2].Text = solo ? T("卡组已开局", "Starts with this deck") : T("本模式正面率", "Heads in this mode");
            metricTitle[3].Text = T("硬币正面 · 胜率", "Deck win rate · Heads");
            metricTitle[4].Text = T("硬币反面 · 胜率", "Deck win rate · Tails");
            metricTitle[5].Text = T("硬币未确认 · 胜率", "Deck win rate · Unknown");
            for (int i = 0; i < metricValue.Length; i++)
            {
                metricValue[i].Text = "—";
                metricDetail[i].Text = "";
                metricValue[i].Parent.Visible = i < 3 || !solo;
            }
            historyRecent.Text = T("本卡组最近 10 局    最新在左", "Last 10 results with this deck, newest first");
            foreach (var box in past) { box.Text = "·"; box.BackColor = Paper; box.ForeColor = Muted; }
            historySource.Text = "";
            historyNote.Text = (solo ? T("单人关卡不统计硬币。", "Solo has no coin toss. ") :
                T("正面表示我方有先后攻选择权。未确认的开局不计入正面率。", "Heads means we choose turn order. Only confirmed tosses count toward the heads rate."))
                + Environment.NewLine + T("胜率按胜场除以已结算局数计算，含平局。更换牌表会单独统计，改名或更换异画不影响记录。",
                    "Win rate includes draws. A changed list starts a new record. Renaming and alternate artwork keep it.");
        }

        static string Ratio(int numerator, int denominator)
        {
            return denominator > 0 ? (100.0 * numerator / denominator).ToString("0.0") + "%" : "—";
        }

        void TossMetric(int i, Data counts)
        {
            int total = Number(counts, "known"), heads = Number(counts, "heads");
            metricValue[i].Text = Ratio(heads, total);
            metricDetail[i].Text = String.Format(T("{0} 正    {1} 反    {2} 未确认", "{0} H    {1} T    {2} unknown"),
                heads, total-heads, Number(counts, "started")-total);
        }

        void WinMetric(int i, Data counts)
        {
            if (counts == null) return;
            int wins = Number(counts, "won");
            metricValue[i].Text = Ratio(wins, Number(counts, "games"));
            metricDetail[i].Text = String.Format(T("{0} 胜    {1} 负    {2} 平", "{0} W    {1} L    {2} D"),
                wins, Number(counts, "lost"), Number(counts, "drawn"));
        }

        void ShowHistory(Data data)
        {
            if ((string)data["mode"] != Mode) return;
            bool preserveSelection = activeScores != null;
            activeScores = data;
            RenderMetrics(data);
            // Only the live list may update the shortcut on the Controls page.
            int games = Number(ObjectAt(data, "deck"), "games");
            quickStats.Text = String.Format(T("总胜率 {0}  ·  {1} 局", "Win rate {0}  ·  {1} games"), metricValue[0].Text, games);
            outputTips.SetToolTip(quickStats, "");
            if (Mode != "solo")
            {
                quickStats.Text += Environment.NewLine + String.Format(
                    T("正面胜率 {0}   反面胜率 {1}", "Win %   Heads {0}   Tails {1}"), metricValue[3].Text, metricValue[4].Text);
                outputTips.SetToolTip(quickStats, metricTitle[1].Text + " " + metricValue[1].Text + Environment.NewLine
                    + String.Format(T("开局 {0} 局", "{0} starts"), Number(ObjectAt(data, "deck"), "started")) + "    "
                    + metricDetail[1].Text + Environment.NewLine + T("按选择权统计，详见战绩统计。", "See Duel stats for the full breakdown."));
            }
            if (data["result"] != null)
                Write(HistoryMode() + "    " + metricDetail[0].Text + T("    胜率 ", "    Win rate ") + metricValue[0].Text);
            UpdateDeckList(preserveSelection);
            if (pageIndex == 4) LoadRecentDecks();
        }

        void RenderMetrics(Data data)
        {
            ClearMetrics();
            var deck = ObjectAt(data, "deck");
            var all = ObjectAt(data, "overall");
            int games = Number(deck, "games");
            historyTitle.Text += String.Format(T("    /    已结算 {0} 局", "    /    {0} completed"), games);
            WinMetric(0, deck);
            var selected = ObjectAt(data, "selected");
            if (Mode == "solo")
            {
                WinMetric(1, selected);
                metricValue[2].Text = Number(deck, "started").ToString();
                metricDetail[2].Text = T("单人关卡不统计硬币", "No tosses in Solo");
            }
            else
            {
                TossMetric(1, deck);
                TossMetric(2, selected);
                var split = ObjectAt(data, "by_toss");
                if (split != null)
                {
                    WinMetric(3, ObjectAt(split, "heads"));
                    WinMetric(4, ObjectAt(split, "tails"));
                    WinMetric(5, ObjectAt(split, "unknown"));
                }
                historySource.Text = String.Format(T("全部线上对局    正面 {0} / {1}    {2}", "All online modes    Heads {0} / {1}    {2}"),
                    Number(all, "heads"), Number(all, "known"), Ratio(Number(all, "heads"), Number(all, "known")));
            }
            object[] recent = Items(data, "recent");
            for (int i = 0; i < Math.Min(recent.Length, past.Length); i++)
            {
                bool won = (string)recent[i] == "Win", lost = (string)recent[i] == "Lose";
                past[i].Text = won ? T("胜", "W") : lost ? T("负", "L") : T("平", "D");
                past[i].BackColor = won ? Mint : lost ? Color.FromArgb(252, 232, 226) : Paper;
                past[i].ForeColor = won ? Accent : lost ? Color.FromArgb(153, 65, 14) : Ink;
            }
        }
    }
}
