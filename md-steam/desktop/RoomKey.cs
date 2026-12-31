using System;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        readonly TextBox roomKey = new TextBox { UseSystemPasswordChar = true };

        static byte[] RoomScope(string url)
        {
            // Bind the protected value to the exact configured address and Windows user.
            return Encoding.UTF8.GetBytes("DuelFrame.Room.v1\n" + url.Trim());
        }

        static string EncryptRoomKey(string url, string value)
        {
            if (String.IsNullOrEmpty(value)) return "";
            if (value.Length > 512 || !Regex.IsMatch(value, @"\A[A-Za-z0-9._~+/-]+=*\z"))
                throw new ArgumentException("Room key format");
            byte[] raw = Encoding.ASCII.GetBytes(value);
            try
            {
                return Convert.ToBase64String(ProtectedData.Protect(raw, RoomScope(url),
                    DataProtectionScope.CurrentUser));
            }
            finally { Array.Clear(raw, 0, raw.Length); }
        }

        static string DecryptRoomKey(string url, string saved)
        {
            if (String.IsNullOrEmpty(saved)) return "";
            try
            {
                byte[] raw = ProtectedData.Unprotect(Convert.FromBase64String(saved), RoomScope(url),
                    DataProtectionScope.CurrentUser);
                try { return Encoding.ASCII.GetString(raw); }
                finally { Array.Clear(raw, 0, raw.Length); }
            }
            catch (FormatException) { return ""; }
            catch (CryptographicException) { return ""; }
        }

        void SetupRoomKey(Panel page)
        {
            TextAt(page, "推理密钥", 23, 54, 135, 37, 14, Ink, true);
            Edit(page, roomKey, DecryptRoomKey(server.Text, prefs.ProtectedRoomKey), 164, 54, 352);
            TextAt(page, "本机默认留空", 527, 54, 192, 37, 13, Muted);
            roomKey.ClearUndo();
            server.TextChanged += delegate {
                roomKey.Clear();
                roomKey.ClearUndo();
            };
        }

        void ConfigureRoom(ProcessStartInfo info, bool connect)
        {
            const string name = "DUELFRAME_ROOM_KEY";
            info.EnvironmentVariables.Remove(name);
            if (connect && roomKey.Text.Length != 0)
                info.EnvironmentVariables[name] = roomKey.Text;
        }
    }
}
