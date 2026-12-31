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
        readonly CheckBox autoTables = new CheckBox();
        readonly Label tableInfo = new Label();
        Button tableUpdate;
        bool checkingTables;
        string tableStatus, tableVersion;

        void SetupTables(Panel p)
        {
            Place(p, autoTables, 521, 229, 200, 37);
            autoTables.Checked = prefs.UpdateTables;
            autoTables.Text = "启动时检查卡表";
            autoTables.ForeColor = Ink;
            autoTables.CheckedChanged += delegate {
                try { Save(); }
                catch (Exception error) { LocalError(error); }
            };
            Place(p, tableInfo, 24, 264, 696, 27);
            tableInfo.Font = Face(13);
            tableInfo.TextAlign = System.Drawing.ContentAlignment.MiddleLeft;
            tableInfo.AutoEllipsis = true;
            tableInfo.UseMnemonic = false;
            tableUpdate = ButtonAt(p, "检查卡表更新", 347, 299, 208, delegate { CheckTables(true); });
        }

        void TableCaption()
        {
            string message;
            switch (checkingTables ? "checking" : tableStatus)
            {
                case "checking": message = T("正在核对卡表和映射…", "Checking card tables and mappings…"); break;
                case "current": message = T("卡表已是最新", "Card tables are current"); break;
                case "updated": message = T("已更新卡表，下次监听生效", "Card tables updated for the next session"); break;
                case "offline": message = T("未连接到更新服务，使用本机卡表", "Update feed unavailable. Using local tables"); break;
                case "rejected": message = T("卡表校验失败，保留本机版本", "Update rejected. Kept the local tables"); break;
                case "pinned": message = T("已固定卡表版本", "Pinned card tables"); break;
                case "local": message = T("本机卡表", "Local card tables"); break;
                case "error": message = T("无法检查卡表，请检查安装和目录权限。", "Check the installation and folder permissions."); break;
                default: message = T("卡表与编号映射", "Card tables and ID mappings"); break;
            }
            if (!checkingTables && !String.IsNullOrEmpty(tableVersion))
                message += "    ·    " + tableVersion;
            tableInfo.Text = message;
            tableInfo.ForeColor = checkingTables ? Muted : tableStatus == "error" || tableStatus == "rejected"
                ? System.Drawing.Color.Firebrick : Accent;
        }

        async void CheckTables(bool online)
        {
            if (checkingTables || child != null) return;
            checkingTables = true;
            tableUpdate.Enabled = false;
            TableCaption();
            try
            {
                if (!File.Exists(EmbeddedPython)) throw new FileNotFoundException();
                var info = new ProcessStartInfo(EmbeddedPython, "-I -B -X utf8 " + Quote(Path.Combine(Home, "launch.py"))
                    + " tables " + (online ? "check" : "status")) {
                    WorkingDirectory = Home, UseShellExecute = false, CreateNoWindow = true,
                    RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8
                };
                var data = await Task.Run(delegate {
                    using (var process = Process.Start(info))
                    {
                        string output = process.StandardOutput.ReadToEnd();
                        process.WaitForExit();
                        if (process.ExitCode != 0) throw new InvalidDataException();
                        return new JavaScriptSerializer().Deserialize<Data>(output);
                    }
                });
                if ((string)data["event"] != "tables" || (string)data["environment"] != "md")
                    throw new InvalidDataException();
                tableVersion = "MD " + Convert.ToString(data["version"]) + "    " + ((string)data["id"]).Substring(0, 12);
                tableStatus = (string)data["status"];
            }
            catch (Exception) { tableStatus = "error"; }
            finally
            {
                checkingTables = false;
                if (!IsDisposed && !Disposing)
                {
                    tableUpdate.Enabled = child == null;
                    TableCaption();
                    if (online) Write(tableInfo.Text);
                }
            }
        }
    }
}
