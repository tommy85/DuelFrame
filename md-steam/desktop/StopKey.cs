using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        const int StopKeyId = 0x4446, HotKeyMessage = 0x0312;
        const uint NoRepeat = 0x4000;
        bool stopKeyActive;
        string stopFile;
        Hotkey hotkey;

        [DllImport("user32.dll", SetLastError = true)]
        static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);
        [DllImport("user32.dll")]
        static extern bool UnregisterHotKey(IntPtr window, int id);
        [DllImport("user32.dll", SetLastError = true)]
        static extern bool PostMessage(IntPtr window, int msg, IntPtr wParam, IntPtr lParam);

        // This thread owns the shortcut and writes the local stop flag.
        // It never waits for log I/O, the Forms thread or the Python worker.
        sealed class Hotkey : NativeWindow, IDisposable
        {
            const int Shutdown = 0x8001;
            readonly Thread thread;
            readonly ManualResetEvent ready = new ManualResetEvent(false);
            readonly string path;
            readonly Action<Exception> notify;
            bool stopping;
            public bool Registered { get; private set; }

            public Hotkey(string file, Action<Exception> callback)
            {
                path = file;
                notify = callback;
                thread = new Thread(Listen) { IsBackground = true, Name = "DuelFrame F8" };
                thread.SetApartmentState(ApartmentState.STA);
                thread.Start();
                ready.WaitOne();
            }

            void Listen()
            {
                try
                {
                    CreateHandle(new CreateParams { Parent = new IntPtr(-3) });
                    Registered = RegisterHotKey(Handle, StopKeyId, NoRepeat, (uint)Keys.F8);
                }
                catch (System.ComponentModel.Win32Exception) { Registered = false; }
                finally { ready.Set(); }
                try { if (Registered) Application.Run(); }
                finally
                {
                    if (Registered) UnregisterHotKey(Handle, StopKeyId);
                    if (Handle != IntPtr.Zero) DestroyHandle();
                }
            }

            protected override void WndProc(ref Message message)
            {
                if (message.Msg == Shutdown) { Application.ExitThread(); return; }
                if (message.Msg == HotKeyMessage && message.WParam.ToInt32() == StopKeyId)
                {
                    if (stopping) return;
                    Exception error = null;
                    try { MarkStopped(path, "hotkey"); stopping = true; }
                    catch (Exception ex) { error = ex; }
                    notify(error);
                    return;
                }
                base.WndProc(ref message);
            }

            public void Dispose()
            {
                if (Registered) PostMessage(Handle, Shutdown, IntPtr.Zero, IntPtr.Zero);
                thread.Join();
                ready.Dispose();
            }
        }

        static void MarkStopped(string path, string reason)
        {
            if (File.Exists(path)) return;
            string draft = path + "." + reason;
            try
            {
                File.WriteAllText(draft, reason);
                File.Move(draft, path);
            }
            catch (IOException)
            {
                if (!File.Exists(path)) throw;
                File.Delete(draft);
            }
        }

        void ArmStopKey()
        {
            string session = stopFile;
            hotkey = new Hotkey(session, delegate(Exception error) {
                try
                {
                    BeginInvoke(new Action(delegate {
                        if (session != stopFile || child == null || !stop.Enabled) return;
                        if (error == null) Stopping("hotkey");
                        else StopError(error);
                    }));
                }
                catch (InvalidOperationException) { } // window already closed
            });
            stopKeyActive = hotkey.Registered;
            stopKey.Text = stopKeyActive ? T("F8 全局停止已启用", "F8 global stop enabled")
                : T("F8 不可用，请点停止", "F8 unavailable. Click Stop.");
            stopKey.ForeColor = stopKeyActive ? Accent : Color.FromArgb(170, 64, 18);
            Write(stopKey.Text);
        }

        void ReleaseStopKey()
        {
            if (hotkey != null) hotkey.Dispose();
            hotkey = null;
            stopKeyActive = false;
        }

        protected override void OnHandleDestroyed(EventArgs e)
        {
            ReleaseStopKey();
            base.OnHandleDestroyed(e);
        }
    }
}
