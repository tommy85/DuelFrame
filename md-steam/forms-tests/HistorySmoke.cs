// Build with the Windows .NET Framework x64 compiler. Run against the packaged EXE.
// No game, listener, registry changes or live settings are needed.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;
using Data = System.Collections.Generic.Dictionary<string, object>;

internal static class HistorySmoke
{
    static Form form;
    static Type type;
    const BindingFlags Member = BindingFlags.NonPublic | BindingFlags.Instance;

    static T Field<T>(string name)
    {
        return (T)type.GetField(name, Member).GetValue(form);
    }

    static void Call(string name, params object[] args)
    {
        type.GetMethod(name, Member).Invoke(form, args);
    }

    static void Check(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
    }

    static Data Results(int won, int lost, int draw)
    {
        return new Data { {"won",won}, {"lost",lost}, {"drawn",draw}, {"games",won+lost+draw} };
    }

    static Data Scores(string key, bool other)
    {
        var stats = other ? Results(1,0,0) : Results(2,2,1);
        stats["heads"] = other ? 1 : 2;
        stats["known"] = other ? 1 : 6;
        stats["started"] = other ? 1 : 7;
        return new Data {
            {"deck_key",key}, {"name","My deck"}, {"last","2026-01-09"}, {"deck",stats},
            {"by_toss", new Data {
                {"heads",other ? Results(1,0,0) : Results(1,0,1)},
                {"tails",other ? Results(0,0,0) : Results(1,2,0)},
                {"unknown",Results(0,0,0)} }},
            {"recent",other ? new[] { "Win" } : new[] { "Draw","Lose","Win" }}
        };
    }

    static void Capture(string folder, string stem, int page)
    {
        var pages = Field<List<Panel>>("pages");
        for (int i = 0; i < pages.Count; ++i) pages[i].Visible = i == page;
        Application.DoEvents();
        using (var image = new Bitmap(pages[page].Width, pages[page].Height))
        {
            pages[page].DrawToBitmap(image, new Rectangle(Point.Empty, image.Size));
            image.Save(Path.Combine(folder, stem + ".png"), System.Drawing.Imaging.ImageFormat.Png);
        }
    }

    static void Show(string language, string folder)
    {
        Call("SelectMode", false);
        var live = Scores("a0000001",false);
        live["mode"] = "room";
        live["selected"] = new Data { {"won",3}, {"lost",6}, {"drawn",1}, {"games",10}, {"known",10}, {"heads",5}, {"started",11} };
        live["overall"] = new Data { {"known",21}, {"heads",13} };
        live["result"] = null;
        var snapshot = new Data(live);
        snapshot["lists"] = new[] { live, Scores("a0000002",true) };
        type.GetField("recentScores",Member).SetValue(form,snapshot);
        Field<Label>("activeDeck").Text = "My deck";
        Call("ShowHistory",live);
        var picker = Field<ComboBox>("historyDeck");
        var values = Field<Label[]>("metricValue");
        var details = Field<Label[]>("metricDetail");
        var summary = Field<Label>("quickStats");
        string original = summary.Text;
        Check(picker.Items.Count == 2 && picker.SelectedIndex == 0, "Current list duplicated");
        Check(values[0].Text == "40.0%" && original.Contains("40.0%"), "Deck win rate");
        Capture(folder, language + "-room",4);
        for (int i=3; i<6; ++i) Check(values[i].Visible, "Toss visibility");
        Check(values[1].Text == "33.3%" && values[3].Text == "50.0%" && values[4].Text == "33.3%"
            && values[5].Text == "\u2014", "Toss split");
        Check(original.Contains("50.0%") && original.Contains("33.3%") && original.Contains("\n"), "Quick split");
        Check(details[3].Text.StartsWith("1 ") && details[3].Text.Contains("0 "), "Heads counts");
        Check(details[4].Text.StartsWith("1 ") && details[4].Text.Contains("2 "), "Tails counts");
        foreach (var line in original.Split('\n'))
            Check(TextRenderer.MeasureText(line.Trim(),summary.Font).Width <= summary.Width, "Clipped quick statistics");
        Capture(folder, language+"-summary",0);
        picker.SelectedIndex = 1;
        Check(values[0].Text == "100.0%" && original == summary.Text, "Historical deck changed live summary");
        Check(Field<Label[]>("past")[1].Text == "\u00b7", "Stale recent game");
        picker.SelectedIndex = 0;
        Check(values[0].Text == "40.0%", "Return to live deck");
    }

    static void CheckHint(Control target, string language, string folder)
    {
        var panel = Field<Label>("outputHint");
        var timer = Field<System.Windows.Forms.Timer>("hintDelay");
        var tips = Field<ToolTip>("outputTips");
        Check(tips.GetToolTip(target).Length == 0 && tips.GetToolTip(target.Parent).Length == 0,
              "Competing native tooltip");
        Point inside = target.PointToScreen(new Point(3, 3));
        Point outside = target.PointToScreen(new Point(-2, -2));
        foreach (bool enabled in new[] { true, false })
        {
            target.Enabled = enabled;
            var hit = enabled ? target : target.Parent;
            typeof(Control).GetMethod("OnMouseEnter", Member).Invoke(hit, new object[] { EventArgs.Empty });
            Check(Field<Control>("hintTarget") == target, "Hover handler bound to the wrong output control");
            Check(timer.Enabled && !panel.Visible, "No hover delay");
            Call("LeaveOutputHint", target, inside);
            Call("ShowOutputHint", inside);
            Check(panel.Visible && panel.Text == target.AccessibleDescription && !timer.Enabled,
                  "Output explanation lost or timer still armed");
            Check(!panel.Bounds.IntersectsWith(target.Parent.Bounds), "Hint covers its source");
            Size bounds = panel.ClientSize - panel.Padding.Size;
            var size = TextRenderer.MeasureText(panel.Text, panel.Font, new Size(bounds.Width, Int32.MaxValue),
                                                 TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix);
            Check(size.Height <= bounds.Height && size.Width <= bounds.Width, "Clipped output hint");
            Call("QueueOutputHint", target);
            Call("LeaveOutputHint", target, inside);
            Check(panel.Visible && !timer.Enabled, "Moving within a control restarted its hint");
            Call("LeaveOutputHint", target, outside);
            Check(!panel.Visible && !timer.Enabled, "Hint persisted outside its control");
        }
        target.Enabled = true;
        Call("QueueOutputHint", target);
        Call("ShowOutputHint", inside);
        var args = new object[] { new Message(), Keys.Escape };
        Check((bool)type.GetMethod("ProcessCmdKey",Member).Invoke(form,args) && !panel.Visible,
              "Escape did not dismiss the explanation");
        Call("QueueOutputHint", target);
        typeof(Form).GetMethod("OnDeactivate",Member).Invoke(form,new object[] { EventArgs.Empty });
        Check(!timer.Enabled && Field<Control>("hintTarget") == null, "Hover survived window deactivation");
        Call("QueueOutputHint", target);
        Call("ShowOutputHint", outside);
        Check(!panel.Visible && !timer.Enabled, "Stale hover after leaving");
        Call("QueueOutputHint", target);
        Call("ShowOutputHint", inside);
        if (target == Field<CheckBox>("simulate")) Capture(folder, language + "-output-hint", 0);
        Call("ShowPage", 1);
        Check(Field<Control>("hintTarget") == null && !timer.Enabled, "Stale hint across pages");
        Call("ShowPage", 0);
        Check(!panel.Visible, "Reopened page showed a stale hint");
    }

    static void CheckRoomKey(string profile)
    {
        var url = Field<TextBox>("server");
        var key = Field<TextBox>("roomKey");
        string value = Guid.NewGuid().ToString("N");
        Check(url.Text == "http://127.0.0.1:19441" && key.Text == "" && key.UseSystemPasswordChar,
              "Expected local Room defaults and a masked key");
        url.Text = "https://room.example.org";
        key.Text = value;
        Call("Save");
        Check(!File.ReadAllText(profile).Contains(value), "Raw Room key in settings");
        var prefs = Field<object>("prefs");
        string saved = (string)prefs.GetType().GetField("ProtectedRoomKey").GetValue(prefs);
        var decrypt = type.GetMethod("DecryptRoomKey", BindingFlags.NonPublic|BindingFlags.Static);
        Check((string)decrypt.Invoke(null,new object[] { url.Text, saved }) == value, "Cannot restore key");
        using (var restored = (Form)Activator.CreateInstance(type))
        {
            var field = (TextBox)type.GetField("roomKey", Member).GetValue(restored);
            Check(field.Text == value && field.UseSystemPasswordChar, "Restoring protected settings");
        }
        var start = new System.Diagnostics.ProcessStartInfo { UseShellExecute = false };
        Call("ConfigureRoom", start, true);
        Check(start.EnvironmentVariables["DUELFRAME_ROOM_KEY"] == value && !start.Arguments.Contains(value),
              "Incorrect key transport");
        Call("ConfigureRoom", start, false);
        Check(start.EnvironmentVariables["DUELFRAME_ROOM_KEY"] == null, "Key in unrelated command");
        url.Text = "http://127.0.0.1:19441";
        Check(key.Text == "" && !key.CanUndo && (string)decrypt.Invoke(null,new object[] { url.Text, saved }) == "",
              "Room key followed an address change");
        Call("Save");
    }

    [STAThread]
    static void Main(string[] args)
    {
        Thread.CurrentThread.CurrentCulture = CultureInfo.InvariantCulture;
        Application.EnableVisualStyles();
        type = Assembly.LoadFrom(Path.GetFullPath(args[0])).GetType("DuelFrame.Studio",true);
        var settings = type.GetField("SettingsFile",BindingFlags.NonPublic|BindingFlags.Static);
        var original = settings.GetValue(null);
        string profile = Path.GetTempFileName();
        Directory.CreateDirectory(args[1]);
        try
        {
            File.WriteAllText(profile,"{\"UpdateTables\":false,\"Solo\":true}");
            settings.SetValue(null,profile);
            form = (Form)Activator.CreateInstance(type);
            form.StartPosition = FormStartPosition.Manual;
            form.Location = new Point(-3000,0);
            form.Show();
            Check(Field<Button[]>("room").Length == 2 && !Field<bool>("ranked"), "Legacy mode must open a private Room");
            CheckRoomKey(profile);
            Check(!File.ReadAllText(profile).Contains("Solo"), "Retired preference");

            var prior = new Dictionary<Control,string>();
            foreach (string lang in new[] {"zh","en"})
            {
                Field<ComboBox>("language").SelectedIndex = lang == "en" ? 1 : 0;
                Call("ShowPage", 0);
                var controls = new List<Control>(Field<Button[]>("output"));
                controls.Add(Field<CheckBox>("simulate"));
                controls.Add(Field<TextBox>("roomKey"));
                foreach (var c in controls)
                {
                    string help = c.AccessibleDescription;
                    Check(help.Length >= 20 && (!prior.ContainsKey(c) || prior[c] != help),
                        "Missing output help or stale language");
                    prior[c] = help;
                    if (c == Field<TextBox>("roomKey"))
                    {
                        var tips = Field<ToolTip>("outputTips");
                        Check(help == tips.GetToolTip(c) && help == tips.GetToolTip(c.Parent), "Missing key help");
                    }
                    else CheckHint(c,lang,args[1]);
                }
                Show(lang,args[1]);
                Capture(args[1],lang + "-settings",3);
            }
            Console.WriteLine("Room, history picker, current win rates and bilingual hover hints passed.");
        }
        finally
        {
            if (form != null) form.Dispose();
            settings.SetValue(null,original);
            File.Delete(profile);
        }
    }
}
