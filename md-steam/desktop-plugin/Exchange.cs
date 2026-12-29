using System.Text.Json;

namespace MirrorForce.MD;

internal sealed record Lease(int pid, string session, string mode, string output, string? control = null)
{
    internal bool Valid(int process) => process == pid && Guid.TryParseExact(session, "N", out _)
        && (control == null || Guid.TryParseExact(control, "N", out _))
        && (mode == "check" && output == "none" || mode == "solo" && output is "mouse" or "engine"
            || mode is "room" or "ranked" or "rating" && output == "engine");
}

// The Python application owns the lease. The plugin accepts no network
// connections, method names or arbitrary paths.
internal sealed class Exchange
{
    internal sealed record Command(int seq, string view, int a, int b, int c, Game.Choice row, int hand_uid = 0);
    static readonly string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "DuelFrame", "links");
    static readonly string Control = Path.Combine(Root, Environment.ProcessId + ".json");
    readonly string folder;
    internal readonly Lease Config;
    int pointer;

    internal Exchange(Lease lease)
    {
        if (!lease.Valid(Environment.ProcessId)) throw new InvalidOperationException("invalid lease");
        Config = lease;
        folder = Path.Combine(Root, lease.session);
    }

    internal static Lease? Current()
    {
        try
        {
            var file = new FileInfo(Control);
            if (!file.Exists || file.Length > 512 || (DateTime.UtcNow - file.LastWriteTimeUtc).Duration().TotalSeconds > 7)
                return null;
            var x = JsonSerializer.Deserialize<Lease>(File.ReadAllText(file.FullName));
            return x?.Valid(Environment.ProcessId) == true
                && Directory.Exists(Path.Combine(Root, x.session))
                && !File.Exists(Path.Combine(Root, "..", "stops", x.control ?? x.session)) ? x : null;
        }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { return null; }
    }

    internal void Post(string name, object value)
    {
        if (Current() != Config) throw new InvalidOperationException("desktop session closed");
        string file = Path.Combine(folder, name);
        File.WriteAllText(file + ".tmp", JsonSerializer.Serialize(value));
        File.Move(file + ".tmp", file + ".json", true);
    }

    internal Command? Pending()
    {
        var file = new FileInfo(Path.Combine(folder, "command.json"));
        return !file.Exists || file.Length > 65536 ? null :
            JsonSerializer.Deserialize<Command>(File.ReadAllText(file.FullName));
    }

    internal async Task<Bridge.Reply?> Frame(Bridge.Request request)
    {
        Post("frame-" + request.seq, request);
        string file = Path.Combine(folder, "reply-" + request.seq + ".json");
        while (Current() == Config)
        {
            if (File.Exists(file))
            {
                var reply = JsonSerializer.Deserialize<Bridge.Reply>(await File.ReadAllTextAsync(file).ConfigureAwait(false));
                File.Delete(file);
                return reply;
            }
            await Task.Delay(15).ConfigureAwait(false);
        }
        return null;
    }

    internal void Click(Game.Choice row, string view, int kind)
        => Post("mouse-" + ++pointer, new { view, kind, row });

    // Match a row against the current Unity prompt. Only the local menu
    // supplies arguments to the engine. A different prompt cannot reuse it.
    internal static Game.Choice? Match(Command command, Game.Prompt prompt, Game.Frame frame)
    {
        var row = command.row;
        if (row == null || row.args == null || command.view != prompt.Name || command.a != prompt.A
            || command.b != prompt.B || command.c != prompt.C || command.view != frame.window
            || frame.subtype != (command.view == "RunList" ? command.b : command.a))
            return null;
        if (row.api == "multi" && frame.selection is { multi: true } sel)
        {
            var allowed = frame.choices.Where(x => x.api == "pick" && x.args.Length == 1).Select(x => x.args[0]).ToHashSet();
            if (row.args.Length < sel.min || row.args.Length > sel.max ||
                row.args.Distinct().Count() != row.args.Length || !row.args.All(allowed.Contains)) return null;
            return new Game.Choice("multi", row.args.ToArray());
        }
        if (row.api is not ("command" or "target" or "phase" or "dialog" or "pass" or "finish" or "list" or "blind")) return null;
        return frame.choices.SingleOrDefault(x => x.api == row.api && x.args.SequenceEqual(row.args)
            && (row.card_id == 0 || x.card_id == row.card_id) && (row.value == null || x.value == row.value));
    }
}
