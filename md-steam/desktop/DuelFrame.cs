using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("DuelFrame")]
[assembly: System.Reflection.AssemblyProduct("DuelFrame")]
[assembly: System.Reflection.AssemblyDescription("Master Duel · Solo, private rooms and authorized ranked tests")]
[assembly: System.Reflection.AssemblyVersion("1.9.14.0")]

namespace DuelFrame
{
    internal static class Program
    {
        [DllImport("user32.dll")] private static extern bool SetProcessDPIAware();
        [STAThread] public static void Main()
        {
            string name;
            using (var user = WindowsIdentity.GetCurrent())
                name = @"Local\DuelFrame-" + user.User.Value;
            using (var display = new EventWaitHandle(false, EventResetMode.AutoReset, name + "-show"))
            using (var instance = new Mutex(false, name))
            {
                bool acquired;
                try { acquired = instance.WaitOne(0); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) { display.Set(); return; }
                try
                {
                    SetProcessDPIAware();
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    using (var studio = new Studio())
                    {
                        RegisteredWaitHandle watch = null;
                        studio.Shown += delegate {
                            watch = ThreadPool.RegisterWaitForSingleObject(display, delegate {
                                try { studio.BeginInvoke(new Action(studio.Reopen)); }
                                catch (InvalidOperationException) { /* already closed */ }
                            }, null, Timeout.Infinite, false);
                        };
                        try { Application.Run(studio); }
                        finally { if (watch != null) watch.Unregister(null); }
                    }
                }
                finally { instance.ReleaseMutex(); }
            }
        }
    }

    internal sealed class Profile
    {
        public string Deck = "";
        public string Server = "http://127.0.0.1:19441";
        public string ProtectedRoomKey = "";
        public string Python = "python.exe";
        public string Engine = "";
        public string PluginGame = "";
        public string Logs = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DuelFrame", "runs");
        public bool Solo;
        public bool Direct;
        public bool SimulateOutput;
        public bool UpdateTables = true;
        public bool Second;
        public bool English;
    }

    // All controls are native Windows controls, including keyboard navigation.
    internal sealed partial class Studio : Form
    {
        static readonly Color Paper = Color.FromArgb(243, 246, 250), Ink = Color.FromArgb(22, 42, 63),
            Muted = Color.FromArgb(80, 102, 124), Navy = Color.FromArgb(19, 36, 56),
            Slate = Color.FromArgb(38, 62, 83), Accent = Color.FromArgb(0, 116, 105),
            Mint = Color.FromArgb(215, 245, 237), Border = Color.FromArgb(217, 226, 234);
        static readonly string Home = AppDomain.CurrentDomain.BaseDirectory;
        static readonly string EmbeddedPython = Path.Combine(Home, "python", "python.exe");
        static readonly string Reader = Path.Combine(Home, "DuelFrame.Reader.exe");
        static readonly string Store = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DuelFrame");
        static readonly string SettingsFile = Path.Combine(Store, "settings.json");
        readonly JavaScriptSerializer json = new JavaScriptSerializer();
        readonly List<Panel> pages = new List<Panel>();
        readonly List<Button> nav = new List<Button>();
        readonly List<Button> actions = new List<Button>();
        readonly TextBox file = new TextBox(), server = new TextBox(), python = new TextBox(), engine = new TextBox(),
            logs = new TextBox(), recipe = new TextBox(), replace = new TextBox(), replay = new TextBox();
        readonly TextBox console = new TextBox();
        readonly CheckBox templates = new CheckBox(), currentEditor = new CheckBox();
        string editorStamp, editorTarget;
        readonly Label title = new Label(), badge = new Label(), deckInfo = new Label(), note = new Label(), deckFile = new Label(),
            deckProgress = new Label(), replayStatus = new Label();
        readonly Button[] room = new Button[3], output = new Button[2], turns = new Button[2];
        readonly Label activeDeck = new Label();
        readonly ComboBox language = new ComboBox();
        int pageIndex;
        readonly CheckBox continuous = new CheckBox(), authorized = new CheckBox(), simulate = new CheckBox();
        Button listen;
        // Authorization and automatic rematches never enter settings.json.
        bool ranked;
        string Mode { get { return ranked ? "ranked" : prefs.Solo ? "solo" : "room"; } }
        readonly Button stop = new Button(), stopDeck = new Button(), stopAudit = new Button();
        readonly Label stopKey = new Label();
        readonly Profile prefs;
        int deckTotal, deckAdded;
        Panel strip, body;
        Process child;
        string running, logPath;

        [DllImport("user32.dll")] static extern bool FlashWindow(IntPtr window, bool invert);
        internal void Reopen()
        {
            if (IsDisposed || Disposing) return;
            // Starting a second copy must not interrupt an in-progress game.
            if (child != null) { FlashWindow(Handle, true); return; }
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            var target = OwnedForms.LastOrDefault(f => f.Visible) ?? this;
            target.BringToFront();
            target.Activate();
        }

        static Font Face(float size, bool bold = false)
        {
            return new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel);
        }
        static T Place<T>(Control on, T c, int x, int y, int width, int height) where T : Control
        {
            c.SetBounds(x, y, width, height);
            on.Controls.Add(c);
            return c;
        }
        static Label TextAt(Control on, string text, int x, int y, int w, int h, float size, Color color, bool bold = false)
        {
            return Place(on, new Label { Text = text, BackColor = Color.Transparent, TextAlign = ContentAlignment.MiddleLeft,
                Font = Face(size, bold), ForeColor = color, AutoEllipsis = true, UseMnemonic = false }, x, y, w, h);
        }
        static Button Style(Button b, string text, Action run, bool primary)
        {
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderSize = 0;
            b.BackColor = primary ? Accent : Color.FromArgb(231, 238, 244);
            b.ForeColor = primary ? Color.White : Ink;
            b.Text = text;
            b.Font = Face(14, true);
            b.Cursor = Cursors.Hand;
            b.Click += delegate { run(); };
            return b;
        }
        Button ButtonAt(Control on, string text, int x, int y, int w, Action run, bool primary = false)
        {
            return Place(on, Style(new Button(), text, run, primary), x, y, w, 37);
        }
        Button Work(Control on, string text, int x, int y, int w, Action run, bool primary = true)
        {
            var b = ButtonAt(on, text, x, y, w, run, primary);
            actions.Add(b);
            return b;
        }
        static void Edit(Control on, TextBox box, string value, int x, int y, int width)
        {
            var line = Place(on, new Panel { BackColor = Border }, x, y, width, 37);
            var bg = Place(line, new Panel { BackColor = Color.White }, 1, 1, width - 2, 35);
            box.BorderStyle = BorderStyle.None;
            box.BackColor = Color.White;
            box.ForeColor = Ink;
            box.Font = Face(14);
            box.Text = value;
            Place(bg, box, 10, 7, width - 22, 24);
        }

        public Studio()
        {
            Text = "DuelFrame   ·   Master Duel";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            ClientSize = new Size(1000, 660);
            MinimumSize = new Size(1016, 699);
            StartPosition = FormStartPosition.CenterScreen;
            Font = Face(14);
            AutoScaleMode = AutoScaleMode.None;
            BackColor = Paper;
            DoubleBuffered = true;
            AllowDrop = true;
            Directory.CreateDirectory(Store);
            try { prefs = json.Deserialize<Profile>(File.ReadAllText(SettingsFile, Encoding.UTF8)); }
            catch { prefs = new Profile(); }
            if (prefs == null) prefs = new Profile();
            if (File.Exists(EmbeddedPython)) prefs.Python = EmbeddedPython;
            if (String.IsNullOrEmpty(prefs.Engine))
                prefs.Engine = FindEngine();
            strip = Place(this, new Panel { BackColor = Navy }, 0, 0, 196, 660);
            strip.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left;
            strip.Paint += Logo;
            TextAt(strip, "DuelFrame", 62, 29, 129, 30, 21, Color.White, true);
            TextAt(strip, "MASTER  DUEL", 64, 59, 123, 17, 10, Color.FromArgb(157, 191, 206), true);
            TextAt(strip, "工作区", 25, 112, 150, 22, 12, Color.FromArgb(148, 172, 192));
            string[] names = { "对局控制", "导入卡组", "录像复验", "连接设置", "战绩统计" };
            for (int i = 0; i < names.Length; i++)
            {
                int n = i;
                var b = ButtonAt(strip, names[i], 14, 145 + i * 52, 168, () => ShowPage(n));
                b.Height = 44;
                b.Padding = new Padding(14, 0, 0, 0);
                b.TextAlign = ContentAlignment.MiddleLeft;
                b.Tag = names[i];
                nav.Add(b);
            }
            TextAt(strip, "●   SDK 1.9", 26, 579, 166, 28, 15, Color.FromArgb(102, 225, 199), true)
                .Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            TextAt(strip, "排位测试需 Konami 授权", 26, 609, 166, 23, 12, Color.FromArgb(166, 190, 205))
                .Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
            body = Place(this, new Panel(), 226, 0, 744, 660);
            body.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
            Place(body, title, 0, 22, 400, 43);
            title.Font = Face(26, true);
            title.ForeColor = Ink;
            title.TextAlign = ContentAlignment.MiddleLeft;
            Place(body, badge, 587, 28, 157, 32);
            badge.TextAlign = ContentAlignment.MiddleCenter;
            badge.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            badge.Font = Face(13, true);
            Place(body, language, 445, 31, 126, 32);
            language.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            language.DropDownStyle = ComboBoxStyle.DropDownList;
            language.Items.AddRange(new object[] { "中文", "English" });
            language.SelectedIndex = prefs.English ? 1 : 0;
            language.AccessibleName = "Language / 语言";
            for (int i = 0; i < nav.Count; i++)
            {
                Panel p = Place(body, new Panel { BackColor = Color.White }, 0, 82, 744, 365);
                p.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
                pages.Add(p);
            }
            PlayPage(); DeckPage(); ReplayPage(); SetupPage(); HistoryPage();
            TextAt(body, "活动记录", 0, 461, 82, 34, 15, Ink, true);
            Place(body, stopKey, 82, 461, 254, 34);
            stopKey.TextAlign = ContentAlignment.MiddleLeft;
            stopKey.Font = Face(13, true);
            stopKey.Text = "操作时按 F8 全局停止";
            stopKey.ForeColor = Muted;
            ButtonAt(body, "展开记录", 340, 458, 112, OpenActivity).Anchor = AnchorStyles.Top | AnchorStyles.Right;
            var export = ButtonAt(body, "导出原始日志", 460, 458, 139, ExportMenu);
            export.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            exportLogs = export;
            var open = ButtonAt(body, "打开记录目录", 607, 458, 137, OpenFolder);
            open.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            console.Multiline = true;
            console.ScrollBars = ScrollBars.Vertical;
            Place(body, console, 0, 505, 744, 131);
            console.BorderStyle = BorderStyle.None;
            console.ReadOnly = true;
            console.ForeColor = Color.FromArgb(199, 228, 225);
            console.BackColor = Color.FromArgb(29, 48, 65);
            console.Font = Face(13);
            console.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom;
            file.TextChanged += delegate { DeckChanged(); };
            DragEnter += delegate(object sender, DragEventArgs e) {
                if (e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy; };
            DragDrop += delegate(object sender, DragEventArgs e) {
                var args = (string[])e.Data.GetData(DataFormats.FileDrop);
                if (args == null || args.Length != 1 || child != null) return;
                if (args[0].EndsWith(".ydk", StringComparison.OrdinalIgnoreCase)) { file.Text = args[0]; ShowPage(1); }
                else if (args[0].EndsWith(".gz", StringComparison.OrdinalIgnoreCase) || args[0].EndsWith(".xz", StringComparison.OrdinalIgnoreCase))
                { replay.Text = args[0]; ShowPage(2); }
            };
            FormClosing += ClosingStudio;
            file.Text = prefs.Deck;
            CaptureLabels(this);
            ApplyLanguage();
            Shown += delegate { CheckTables(prefs.UpdateTables); };
            language.SelectedIndexChanged += delegate {
                prefs.English = language.SelectedIndex == 1;
                ApplyLanguage();
                try { Save(); }
                catch (Exception ex) { LocalError(ex); }
            };
        }

        static void Logo(object sender, PaintEventArgs e)
        {
            var g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var pen = new Pen(Color.FromArgb(117, 226, 200), 2))
            using (var brush = new SolidBrush(Color.FromArgb(47, 158, 145)))
            {
                var before = g.Save();
                g.TranslateTransform(31, 51);
                g.RotateTransform(-16);
                g.DrawRectangle(pen, -11, -16, 22, 32);
                g.Restore(before);
                g.FillRectangle(brush, 31, 34, 23, 34);
                g.DrawRectangle(pen, 31, 34, 23, 34);
                g.FillPolygon(Brushes.White, new[] { new Point(42, 42), new Point(48, 51), new Point(42, 60), new Point(36, 51) });
            }
        }
    }
}
