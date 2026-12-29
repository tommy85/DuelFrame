using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        const string LoaderPage = "https://github.com/LavaGang/MelonLoader.Installer/releases/latest";

        static string CurrentGame()
        {
            var games = Process.GetProcessesByName("masterduel");
            try
            {
                if (games.Length == 1) return Path.GetDirectoryName(games[0].MainModule.FileName);
            }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
            finally { foreach (var game in games) game.Dispose(); }
            return "";
        }

        static bool SameGame(string directory)
        {
            string game = CurrentGame();
            return !String.IsNullOrEmpty(game) && String.Equals(game, directory, StringComparison.OrdinalIgnoreCase);
        }

        string PluginMessage(string result)
        {
            switch (result)
            {
                case "ready": return T("尚未安装桌面插件。是否安装到以上目录？", "Desktop plugin missing. Install it in the folder above?");
                case "repair": return T("插件缺失或版本已变化。是否修复？", "The plugin is missing or out of date. Repair it?");
                case "present": return T("插件文件已核对。启动 MD 后可检查连接。", "Plugin files verified. Start MD to check the connection.");
                case "legacy": return T("检测到旧版 MirrorForce 插件。是否暂时停用这些插件并安装桌面插件？原文件将保留，卸载时恢复。", "Pause the legacy MirrorForce mods and install the desktop plugin? Uninstall restores the original files.");
                case "installed": return T("安装完成。请手动启动或重启 MD，再检查插件连接。", "Installed. Start or restart MD manually, then check the connection.");
                case "absent": return T("此目录没有由 DuelFrame 管理的插件。", "No plugin managed by DuelFrame in this folder.");
                case "removed": return T("插件已卸载，已恢复暂时停用的旧插件。可手动启动 MD。", "Plugin removed. Any paused mods were restored. Start MD manually.");
                case "running": return T("请先手动退出 MD，再确认操作。无需退出 Steam。", "Close MD manually and confirm again. You can leave Steam open.");
                case "loader": return T("尚未安装插件。是否先安装 DLL？还需使用 MelonLoader 官方安装器为此游戏配置 .NET 6 加载器。", "Install the plugin DLL now? This game also needs the .NET 6 loader. Use the MelonLoader installer below.");
                case "needs-loader": return T("插件文件已就位。请使用左下方官方安装器为此游戏安装 MelonLoader，手动启动 MD 后检查连接。", "Plugin file installed. Use the MelonLoader installer below for this game. Start MD manually and test the connection.");
                case "game": return T("请在现有游戏目录选择 masterduel.exe。", "Choose masterduel.exe in your existing game folder.");
                case "path": return T("请选择本机真实安装路径，不能含链接或目录联接。", "Select a local game folder without links or junctions.");
                case "bundle": return T("安装包缺少插件或校验失败，请使用含插件的完整安装包。", "Missing or damaged plugin. Use a complete DuelFrame package with the plugin.");
                case "unsupported": return T("当前 MD 版本尚未适配。请更新 DuelFrame 后重试。", "Unsupported MD version. Check for a compatible DuelFrame update.");
                case "busy": return T("另一个安装操作正在进行，请稍后重试。", "Another setup operation is in progress. Try again shortly.");
                case "denied": return T("当前用户无法访问游戏目录，请检查文件权限。", "Check your permissions for this game folder.");
                case "process": return T("无法确认 MD 是否已退出。请检查系统进程后重试。", "Could not check whether MD is running. Check Windows and try again.");
                case "wrong-game": return T("请只启动所选目录下的 MD，再检查连接。", "Start just the selected copy of MD before testing the connection.");
                case "foreign": return T("同名 DLL 未受本程序管理或已被更改。请先自行备份并移出该文件。", "An unmanaged or modified DLL has the same name. Back it up and move it out first.");
                case "conflict":
                case "changed":
                case "receipt": return T("文件与安装记录不一致。请保留备份并检查 Mods 目录。", "Files differ from the install record. Keep your backups and check the Mods folder.");
                default: return T("操作未完成。请检查游戏路径和本地安装包，再重新检查。", "Setup did not complete. Check the game folder and DuelFrame package, then recheck.");
            }
        }

        async Task<string> PluginAction(string action, string directory, bool pauseLegacy)
        {
            if (String.IsNullOrWhiteSpace(directory)) return "game";
            string interpreter = File.Exists(EmbeddedPython) ? EmbeddedPython : python.Text.Trim();
            var args = new[] { "-I", "-B", "-X", "utf8", Path.Combine(Home, "launch.py"), "plugin", action, directory };
            var info = new ProcessStartInfo(interpreter, String.Join(" ", args.Select(Quote)) +
                (pauseLegacy ? " --pause-legacy" : ""));
            info.WorkingDirectory = Home;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.RedirectStandardOutput = true;
            info.StandardOutputEncoding = Encoding.UTF8;
            return await Task.Run(delegate {
                using (var process = Process.Start(info))
                {
                    string output = process.StandardOutput.ReadToEnd().Trim();
                    process.WaitForExit();
                    return process.ExitCode == 0 ? output : "io";
                }
            });
        }

        void ManagePlugin() { PluginSetup(false); }

        void PluginSetup(bool selected)
        {
            if (child != null) return;
            using (var form = new Form())
            {
                form.Text = T("DuelFrame   ·   引擎直出", "DuelFrame   ·   Engine output");
                form.Icon = Icon;
                form.StartPosition = FormStartPosition.CenterParent;
                form.FormBorderStyle = FormBorderStyle.FixedDialog;
                form.MaximizeBox = form.MinimizeBox = false;
                form.AutoScaleMode = AutoScaleMode.None;
                form.ClientSize = new Size(714, 516);
                form.BackColor = Color.White;
                form.Font = Font;
                TextAt(form, T("桌面插件", "Desktop plugin"), 26, 12, 398, 42, 21, Ink, true);
                TextAt(form, T("1   选择已安装的 MD。Steam 启动选项无需修改。", "1   Select your installed game. Keep Steam launch options unchanged."), 26, 62, 662, 30, 15, Ink, true);
                var path = new TextBox { ReadOnly = true };
                string game = CurrentGame();
                Edit(form, path, game.Length == 0 ? prefs.PluginGame : game, 26, 99, 532);
                path.ReadOnly = true;
                TextAt(form, T("2   退出 MD 后安装插件。安装和卸载均需你确认。", "2   Exit MD before installing or removing the plugin."), 26, 150, 664, 29, 15, Ink, true);
                TextAt(form, T("插件由 MelonLoader .NET 6 加载。安装会在游戏的 Mods 目录写入 DuelFrame.Desktop.dll。第三方插件可能影响游戏稳定性或账号使用，请仅在已获授权的范围内使用。",
                    "MelonLoader .NET 6 loads DuelFrame.Desktop.dll from the game's Mods folder. Third-party mods may affect stability or account access. Use only with authorization."),
                    26, 183, 662, 58, 14, Color.FromArgb(148, 69, 18));
                TextAt(form, T("3   手动启动 MD，点「检查连接」。游戏更新后，可重新检查并修复。", "3   Start MD manually and check the connection. Recheck after game updates."), 26, 249, 663, 32, 15, Ink, true);
                var box = Place(form, new Panel { BackColor = Paper }, 26, 291, 662, 81);
                var status = TextAt(box, "", 14, 5, 632, 71, 14, Ink, true);
                var browse = ButtonAt(form, T("选择游戏", "Browse"), 569, 99, 119, delegate {});
                var install = ButtonAt(form, T("确认安装 / 修复", "Install / repair"), 26, 388, 171, delegate {}, true);
                var remove = ButtonAt(form, T("确认卸载", "Uninstall"), 207, 388, 129, delegate {});
                var refresh = ButtonAt(form, T("重新检查", "Recheck files"), 346, 388, 146, delegate {});
                var connect = ButtonAt(form, T("检查连接", "Test connection"), 502, 388, 186, delegate {});
                var loader = ButtonAt(form, T("MelonLoader 官方安装器", "MelonLoader installer"), 26, 451, 255, delegate {
                    try { Process.Start(new ProcessStartInfo(LoaderPage) { UseShellExecute = true }); }
                    catch (Exception ex) { LocalError(ex); }
                });
                var close = ButtonAt(form, T("返回", "Back"), 569, 451, 119, form.Close);
                form.CancelButton = close;
                bool busy = false, check = false;
                string state = "";
                Action<bool> controls = delegate(bool active) {
                    busy = !active;
                    install.Enabled = active && (state == "ready" || state == "repair" || state == "legacy" || state == "present" || state == "loader");
                    remove.Enabled = active && path.Text.Length != 0;
                    browse.Enabled = refresh.Enabled = connect.Enabled = close.Enabled = loader.Enabled = active;
                };
                Func<string, Task> request = async delegate(string action) {
                    if (busy) return;
                    controls(false);
                    status.Text = T("正在检查本地文件…", "Checking local files…");
                    try
                    {
                        string result = await PluginAction(action, path.Text, action == "install" && state == "legacy");
                        status.Text = PluginMessage(result);
                        bool ok = result == "installed" || result == "present" || result == "removed";
                        status.ForeColor = ok ? Accent : Ink;
                        if (action != "check") Write(status.Text);
                        if (result != "running") state = result;
                        if (path.Text.Length != 0 && result != "game" && result != "path")
                        {
                            prefs.PluginGame = path.Text;
                            Save();
                        }
                        if (selected && result == "present" && SameGame(path.Text)) check = true;
                    }
                    catch (Exception ex) { state = ""; status.Text = PluginMessage("io"); LocalError(ex); }
                    finally { controls(true); }
                    selected = false;
                    if (check) form.Close();
                };
                browse.Click += async delegate {
                    using (var picker = new OpenFileDialog { Filter = "Master Duel|masterduel.exe", FileName = "masterduel.exe" })
                    {
                        if (Directory.Exists(path.Text)) picker.InitialDirectory = path.Text;
                        if (picker.ShowDialog(form) != DialogResult.OK) return;
                        path.Text = Path.GetDirectoryName(picker.FileName);
                        await request("check");
                    }
                };
                refresh.Click += async delegate { await request("check"); };
                install.Click += async delegate { await request("install"); };
                remove.Click += async delegate { await request("remove"); };
                connect.Click += delegate {
                    if (!SameGame(path.Text))
                    {
                        status.Text = PluginMessage("wrong-game");
                        status.ForeColor = Ink;
                        return;
                    }
                    check = true;
                    form.Close();
                };
                form.FormClosing += delegate(object sender, FormClosingEventArgs e) { if (busy) e.Cancel = true; };
                form.Shown += async delegate { await request("check"); };
                form.ShowDialog(this);
                if (check && SameGame(path.Text)) Run("check", new System.Collections.Generic.List<string> { "--plugin-only" });
                else if (check) Write(PluginMessage("wrong-game"));
            }
        }
    }
}
