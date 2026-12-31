using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Data = System.Collections.Generic.Dictionary<string, object>;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        sealed class DeckScores
        {
            public string Caption, Key;
            public Data Scores;
            public bool Current;
            public override string ToString() { return Caption; }
        }

        readonly ComboBox historyDeck = new ComboBox();
        Data activeScores, recentScores;
        int historyRequest;
        bool arrangingHistory;

        static string HistoryKey(Data row)
        {
            object key;
            return row != null && row.TryGetValue("deck_key", out key) ? Convert.ToString(key) : "";
        }

        void UpdateDeckList(bool preserve)
        {
            var prior = preserve ? historyDeck.SelectedItem as DeckScores : null;
            int selected = 0;
            arrangingHistory = true;
            historyDeck.BeginUpdate();
            try
            {
                historyDeck.Items.Clear();
                historyDeck.AccessibleName = T("选择战绩卡组，最多显示最近 20 副", "Select a deck from the last 20 played");
                string key = HistoryKey(activeScores);
                if (activeScores != null)
                    historyDeck.Items.Add(new DeckScores { Current = true, Scores = activeScores, Key = key,
                        Caption = T("当前  ·  ", "Current  ·  ") + activeDeck.Text });
                if (recentScores != null && (string)recentScores["mode"] == Mode)
                {
                    foreach (Data item in Items(recentScores, "lists"))
                    {
                        string id = HistoryKey(item);
                        if (id == key || id.Length == 0) continue;
                        string name = Convert.ToString(item["name"]);
                        if (String.IsNullOrWhiteSpace(name)) name = T("历史卡组", "Previous deck");
                        string caption = String.Format("{0}    ·    {1}    ·    #{2}", name, item["last"],
                            id.Substring(0, Math.Min(8, id.Length)));
                        var row = new Data(item);
                        row["selected"] = recentScores["selected"];
                        row["overall"] = recentScores["overall"];
                        int index = historyDeck.Items.Add(new DeckScores { Caption = caption, Scores = row, Key = id });
                        if (prior != null && !prior.Current && prior.Key == id) selected = index;
                    }
                }
                historyDeck.Enabled = historyDeck.Items.Count > 0;
                if (historyDeck.Items.Count == 0)
                    historyDeck.Items.Add(T("暂无历史战绩，可在游戏中选好卡组后刷新", "No history yet. Select a deck in the game and refresh."));
                historyDeck.SelectedIndex = selected;
            }
            finally
            {
                historyDeck.EndUpdate();
                arrangingHistory = false;
            }
            RenderSelection();
        }

        void RenderSelection()
        {
            if (arrangingHistory) return;
            var entry = historyDeck.SelectedItem as DeckScores;
            if (entry == null) ClearMetrics();
            else RenderMetrics(entry.Scores);
        }

        // Read only the local scores. No game reader, server, input controls
        // or run logs are involved in browsing historical decks.
        static Data ReadRecentDecks(string executable, string mode)
        {
            string args = "-I -B -X utf8 " + Quote(Path.Combine(Home, "launch.py"))
                + " stats --recent --mode " + mode;
            var info = new ProcessStartInfo(executable, args) {
                WorkingDirectory = Home, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8
            };
            using (var proc = Process.Start(info))
            {
                string output = proc.StandardOutput.ReadToEnd();
                proc.WaitForExit();
                if (proc.ExitCode != 0) throw new InvalidDataException();
                return new JavaScriptSerializer().Deserialize<Data>(output);
            }
        }

        async void LoadRecentDecks()
        {
            string mode = Mode;
            int token = ++historyRequest;
            try
            {
                string executable = File.Exists(EmbeddedPython) ? EmbeddedPython : prefs.Python;
                var snapshot = await Task.Run(() => ReadRecentDecks(executable, mode));
                if (IsDisposed || Disposing || token != historyRequest || Mode != mode) return;
                if (snapshot == null || (string)snapshot["mode"] != mode) throw new InvalidDataException();
                recentScores = snapshot;
                UpdateDeckList(true);
            }
            catch (Exception)
            {
                if (IsDisposed || Disposing || token != historyRequest || Mode != mode) return;
                recentScores = null;
                UpdateDeckList(false);
                historyNote.Text = T("暂时读不到本机历史战绩。请重新打开战绩统计。", "Could not read local records. Reopen Duel stats to refresh.");
            }
        }
    }
}
