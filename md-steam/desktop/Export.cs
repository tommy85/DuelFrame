using System;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        Button exportLogs;

        static string RawFile(string directory)
        {
            string raw = Path.Combine(directory, "diagnostic.log");
            return File.Exists(raw) ? raw : Path.Combine(directory, "client.log");
        }

        void ExportMenu()
        {
            var menu = new ContextMenuStrip();
            var current = menu.Items.Add(T("导出本次原始日志…", "Save current raw log…"));
            var history = menu.Items.Add(T("导出历史原始日志…", "Save a previous raw log…"));
            var bundle = menu.Items.Add(T("导出记录包（含本方录像）…", "Export logs and own replays…"));
            current.Enabled = !String.IsNullOrEmpty(running) && File.Exists(RawFile(running));
            current.Click += delegate { Export(running, false); };
            history.Click += delegate { Export(null, false); };
            bundle.Click += delegate { Export(child == null ? null : running, true); };
            menu.Closed += delegate { BeginInvoke(new Action(menu.Dispose)); };
            menu.Show(exportLogs, new Point(0, exportLogs.Height));
        }

        void Export(string directory, bool bundle)
        {
            try
            {
                if (directory == null)
                {
                    using (var select = new OpenFileDialog {
                        Title = T("选择记录目录中的日志", "Select a log from the desired session"),
                        Filter = T("对局日志|diagnostic.log;client.log", "Session logs|diagnostic.log;client.log"),
                        InitialDirectory = Path.GetFullPath(logs.Text.Trim())
                    })
                    {
                        if (select.ShowDialog(this) != DialogResult.OK) return;
                        directory = Path.GetDirectoryName(select.FileName);
                    }
                }
                using (var target = new SaveFileDialog {
                    Title = T("另存记录", "Save a copy"),
                    Filter = bundle ? T("记录包|*.zip", "Session archive|*.zip") : T("原始日志|*.log", "Raw log|*.log"),
                    FileName = "DuelFrame-" + Path.GetFileName(directory) + (bundle ? ".zip" : ".log"),
                    OverwritePrompt = true, AddExtension = true
                })
                {
                    if (target.ShowDialog(this) != DialogResult.OK) return;
                    SaveCopy(directory, target.FileName, bundle);
                    Write(T("已导出到 ", "Saved to ") + target.FileName);
                }
            }
            catch (Exception ex)
            {
                Trace(ex.ToString());
                Write(T("导出未完成，请选择可写入的新文件名。", "Export failed. Choose another writable file."));
            }
        }

        internal static void SaveCopy(string directory, string destination, bool bundle)
        {
            string raw = RawFile(directory);
            if (!File.Exists(raw)) throw new FileNotFoundException();
            var files = (bundle ? Directory.GetFiles(directory).Where(f => {
                string n = Path.GetFileName(f);
                return n == "diagnostic.log" || n == "client.log" || n == "audit.json"
                    || n.EndsWith(".jsonl.gz", StringComparison.OrdinalIgnoreCase)
                    || n.EndsWith(".steps.jsonl", StringComparison.OrdinalIgnoreCase);
            }).ToArray() : new[] { raw });
            string path = Path.GetFullPath(destination);
            if (files.Any(f => String.Equals(Path.GetFullPath(f), path, StringComparison.OrdinalIgnoreCase))
                    || Path.GetDirectoryName(path).Equals(Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar),
                        StringComparison.OrdinalIgnoreCase))
                throw new IOException("The source session is read-only.");
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".part";
            try
            {
                using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    if (bundle)
                    {
                        using (var zip = new ZipArchive(output, ZipArchiveMode.Create, true))
                            foreach (string file in files)
                                using (var part = zip.CreateEntry(Path.GetFileName(file)).Open())
                                    CopySnapshot(file, part);
                    }
                    else CopySnapshot(raw, output);
                }
                if (File.Exists(path)) File.Replace(temp, path, null);
                else File.Move(temp, path);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }

        static void CopySnapshot(string path, Stream destination)
        {
            using (var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            {
                byte[] buffer = new byte[65536];
                long left = input.Length;
                while (left > 0)
                {
                    int read = input.Read(buffer, 0, (int)Math.Min(left, buffer.Length));
                    if (read == 0) throw new EndOfStreamException();
                    destination.Write(buffer, 0, read);
                    left -= read;
                }
            }
        }
    }
}
