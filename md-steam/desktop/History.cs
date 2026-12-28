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
        Label historyDeck, historyTitle, historySource, historyNote, historyRecent;
        readonly Label[] metricTitle = new Label[3], metricValue = new Label[3], metricDetail = new Label[3];
        readonly Label[] past = new Label[10];

        void HistoryPage()
        {
            var p = pages[4];
            historyTitle = TextAt(p, "", 24, 10, 520, 23, 13, Muted, true);
            historyDeck = TextAt(p, "", 24, 34, 513, 34, 19, Ink, true);
            Work(p, "刷新当前卡组", 558, 23, 162, () => Run("stats", new List<string>()), false);
            for (int i = 0; i < metricValue.Length; i++)
            {
                var tile = Place(p, new Panel { BackColor = i == 0 ? Mint : Paper }, 24 + i * 236, 80, 224, 122);
                metricTitle[i] = TextAt(tile, "", 13, 8, 200, 24, 13, Ink, true);
                metricValue[i] = TextAt(tile, "", 12, 31, 200, 48, 29, i == 0 ? Accent : Ink, true);
                metricDetail[i] = TextAt(tile, "", 13, 78, 202, 39, 13, Muted);
            }
            historyRecent = TextAt(p, "", 24, 212, 677, 26, 13, Muted, true);
            for (int i = 0; i < past.Length; ++i)
            {
                past[i] = TextAt(p, "", 24 + i * 70, 245, 64, 33, 14, Ink, true);
                past[i].TextAlign = ContentAlignment.MiddleCenter;
            }
            historySource = TextAt(p, "", 24, 288, 699, 27, 13, Ink);
            historyNote = TextAt(p, "", 24, 314, 699, 40, 12, Muted);
        }

        string HistoryMode()
        {
            return Mode == "solo" ? T("单人关卡", "Solo") : Mode == "room" ?
                T("私人房间", "Room") : T("排位测试", "Ranked test");
        }

        void ResetHistory()
        {
            quickStats.Text = "";
            historyTitle.Text = HistoryMode() + T("    /    当前卡组", "    /    Selected deck");
            historyDeck.Text = T("在游戏中选择卡组后点击刷新", "Select a deck in the game, then refresh");
            metricTitle[0].Text = T("当前卡组胜率", "Deck win rate");
            metricTitle[1].Text = T("当前卡组硬币正面", "Heads with this deck");
            metricTitle[2].Text = T("本模式硬币正面", "Heads in this mode");
            for (int i = 0; i < 3; i++) { metricValue[i].Text = "—"; metricDetail[i].Text = ""; }
            historyRecent.Text = T("本卡组最近 10 局    最新在左", "Last 10 results with this deck, newest first");
            foreach (var box in past) { box.Text = "·"; box.BackColor = Paper; box.ForeColor = Muted; }
            historySource.Text = "";
            historyNote.Text = T("仅统计此 Windows 用户在本机使用 DuelFrame 的对局。胜率按胜场除以已结算局数计算，含平局。\r\n硬币只统计确认过选择权的开局。换名、换异画不影响记录，修改牌表会分别统计。",
                "Local to this Windows user. Win rate includes draws in the total. Only confirmed tosses count.\r\nRenaming and alternate artwork keep the same record. A changed deck list starts a separate record.");
        }

        static string Ratio(int numerator, int denominator)
        {
            return denominator > 0 ? (100.0 * numerator / denominator).ToString("0.0") + "%" : "—";
        }

        void TossMetric(int i, Data counts)
        {
            if (Mode == "solo")
            {
                metricDetail[i].Text = T("单人关卡不统计硬币", "No tosses in Solo");
                return;
            }
            int total = Number(counts, "known"), heads = Number(counts, "heads");
            metricValue[i].Text = Ratio(heads, total);
            metricDetail[i].Text = String.Format(T("{0} 正    {1} 反    {2} 未确认", "{0} H    {1} T    {2} unknown"),
                heads, total-heads, Number(counts, "started")-total);
        }

        void ShowHistory(Data data)
        {
            if ((string)data["mode"] != Mode) return;
            ResetHistory();
            var deck = ObjectAt(data, "deck");
            var all = ObjectAt(data, "overall");
            int games = Number(deck, "games"), wins = Number(deck, "won");
            historyDeck.Text = activeDeck.Text;
            historyTitle.Text += String.Format(T("    /    已结算 {0} 局", "    /    {0} completed"), games);
            metricValue[0].Text = Ratio(wins, games);
            metricDetail[0].Text = String.Format(T("{0} 胜    {1} 负    {2} 平", "{0} W    {1} L    {2} D"),
                wins, Number(deck, "lost"), Number(deck, "drawn"));
            TossMetric(1, deck);
            TossMetric(2, ObjectAt(data, "selected"));
            quickStats.Text = String.Format(T("胜率 {0}  ·  {1} 局", "Win rate {0}  ·  {1} games"), metricValue[0].Text, games);
            if (Mode != "solo") quickStats.Text += Environment.NewLine + T("卡组硬币正面 ", "Heads with deck ") + metricValue[1].Text;
            object[] recent = Items(data, "recent");
            for (int i = 0; i < Math.Min(recent.Length, past.Length); i++)
            {
                bool won = (string)recent[i] == "Win", lost = (string)recent[i] == "Lose";
                past[i].Text = won ? T("胜", "W") : lost ? T("负", "L") : T("平", "D");
                past[i].BackColor = won ? Mint : lost ? Color.FromArgb(252, 232, 226) : Paper;
                past[i].ForeColor = won ? Accent : lost ? Color.FromArgb(153, 65, 14) : Ink;
            }
            historySource.Text = String.Format(T("全部线上对局    正面 {0} / {1}    {2}", "All online modes    Heads {0} / {1}    {2}"),
                Number(all, "heads"), Number(all, "known"), Ratio(Number(all, "heads"), Number(all, "known")));
            if (data["result"] != null)
                Write(HistoryMode() + "    " + metricDetail[0].Text + T("    胜率 ", "    Win rate ") + metricValue[0].Text);
        }
    }
}
