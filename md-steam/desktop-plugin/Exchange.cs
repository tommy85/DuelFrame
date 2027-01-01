using System.Text.Json;

namespace MirrorForce.MD;

internal sealed record Lease(int pid, string session, string mode, string output, string? control = null, int channel = 0,
                             string? declarations = null)
{
    internal bool Valid(int process) => channel == 2 && process == pid && Guid.TryParseExact(session, "N", out _)
        && (control == null || Guid.TryParseExact(control, "N", out _))
        && (mode == "check" && output == "none"
            || mode is "room" or "ranked" or "rating" && output == "engine");
}

// The Python application owns the lease. The plugin accepts no network
// connections, method names or arbitrary paths.
internal sealed class Exchange
{
    internal sealed record Command(int seq, string view, int a, int b, int c, Game.Choice row,
                                   int hand_uid = 0, string? question = null, int[][]? materials = null);
    static readonly string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "DuelFrame", "links");
    static readonly string Control = Path.Combine(Root, Environment.ProcessId + ".json");
    // Once a complete material menu has been sampled, a later Unity tick
    // cannot bind that same command to different local instances.
    internal sealed class MaterialBinding
    {
        int sequence;
        Game.Prompt? prompt;
        int[]? keys;
        bool changed;

        internal bool Same(Command command, Game.Prompt observed, Game.Sample sample)
        {
            if (command.seq > sequence)
            {
                sequence = command.seq;
                prompt = observed;
                keys = sample.LocalKeys.ToArray();
                changed = false;
            }
            else if (command.seq != sequence || !ReferenceEquals(prompt,observed)
                     || keys == null || !keys.SequenceEqual(sample.LocalKeys))
                changed = true;
            return !changed;
        }
    }

    internal readonly MaterialBinding Materials = new();
    // A callback may arrive before the panel finishes opening. Even an
    // identical second callback is another question, not a retry.
    internal sealed class ConfirmationBinding
    {
        int sequence;
        Game.Prompt? prompt;

        internal bool Same(Command command, Game.Prompt? observed)
        {
            if (command.seq > sequence)
            {
                sequence = command.seq;
                prompt = null;
            }
            if (command.seq != sequence) return false;
            if (prompt != null) return ReferenceEquals(prompt, observed);
            if (observed is { Name: "RunDialog", A: 3, B: 1 } && observed.C == command.c)
                prompt = observed;
            return true;
        }
    }
    internal readonly ConfirmationBinding Confirmations = new();
    readonly string folder;
    internal readonly Lease Config;
    int commands;
    Command? pending;

    internal Exchange(Lease lease)
    {
        if (!lease.Valid(Environment.ProcessId)) throw new InvalidOperationException("invalid lease");
        Config = lease;
        folder = Path.Combine(Root, lease.session);
    }

    internal static bool Connected(Lease lease) =>
        lease.Valid(Environment.ProcessId) && File.Exists(Path.Combine(Root, lease.session, "connected.ready"));

    internal void ReadDeclarations(Game game)
    {
        if (Config.declarations is not { Length: 64 } digest)
            throw new InvalidDataException("Update the DuelFrame app for versioned card declarations");
        using var stream = OpenMessage(Path.Combine(folder, "declarations.json"));
        if (stream.Length is <= 0 or > 16 * 1024 * 1024) throw new InvalidDataException("Invalid catalogue length");
        using var reader = new BinaryReader(stream);
        game.LoadDeclarations(reader.ReadBytes((int)stream.Length), digest);
    }

    static FileStream OpenMessage(string path) => new FileStream(path, FileMode.Open,
        FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);

    internal static Lease? Current()
    {
        try
        {
            var file = new FileInfo(Control);
            if (!file.Exists || file.Length > 512 || (DateTime.UtcNow - file.LastWriteTimeUtc).Duration().TotalSeconds > 7)
                return null;
            using var stream = OpenMessage(file.FullName);
            var x = JsonSerializer.Deserialize<Lease>(stream);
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
        // Publish a single-use completion signal only after the payload
        // handle closes. The reader never opens the signal's contents.
        using (var payload = new FileStream(file + ".json", FileMode.CreateNew, FileAccess.Write, FileShare.Delete))
            JsonSerializer.Serialize(payload, value);
        if (Current() != Config) return;
        using (var signal = new FileStream(file + ".ready", FileMode.CreateNew, FileAccess.Write,
            FileShare.ReadWrite | FileShare.Delete)) { }
    }

    internal Command? Pending()
    {
        // Automatic UI replies can leave gaps in the decision sequence.
        // Count only published commands. Never reopen an acknowledged file.
        string next = Path.Combine(folder, "command-" + (commands + 1));
        if (!File.Exists(next + ".ready")) return pending;
        var file = new FileInfo(next + ".json");
        if (file.Length > 65536) throw new InvalidDataException("Oversize command");
        using var stream = OpenMessage(file.FullName);
        var command = JsonSerializer.Deserialize<Command>(stream);
        if (command == null || command.seq <= (pending?.seq ?? 0)) throw new InvalidDataException("Invalid command order");
        commands++;
        return pending = command;
    }

    // A visible material has a host and a one-based depth. A list can
    // display the same title at several depths and in a different order.
    static bool MaterialRows(Command command, Game.Frame frame)
    {
        var row = command.row;
        if (command.view != "RunList" || command.b is < 6 or >= 138 || command.hand_uid != 0 ||
            command.question != null || frame.selection == null || command.materials is not { Length: > 0 } marks ||
            row.api is not ("list" or "multi") || row.api == "list" && row.args.Length != 1 ||
            frame.selection.multi != (row.api=="multi") || row.args.Length < frame.selection.min ||
            row.args.Length > frame.selection.max || row.args.Any(i => i < 0 || i >= frame.selection.count) ||
            row.args.Length != row.args.Distinct().Count() || marks.Length > row.args.Length) return false;
        var selected = new HashSet<(int,int,int)>();
        int seen = 0;
        foreach (int index in row.args)
        {
            var options = frame.choices.Where(x => x.api == (row.api == "list" ? "list" : "pick") &&
                x.args.Length == 1 && x.args[0] == index).ToArray();
            if (options.Length != 1) return false;
            var option = options[0];
            if (option.material_slot == null) continue;
            if (seen >= marks.Length || marks[seen++] is not { Length: 5 } m ||
                index != m[0] || m[1] is < 0 or > 1 || m[2] is < 0 or > 6 || m[3] is < 1 or > 255 ||
                !selected.Add((m[1],m[2],m[3])) || m[4] < 1 || m[4] != option.card_id ||
                !option.material_slot.SequenceEqual(m[1..4]) ||
                row.api == "list" && (row.card_id != m[4] || row.material_slot == null ||
                    !row.material_slot.SequenceEqual(option.material_slot))) return false;
        }
        return seen == marks.Length;
    }

    // Match a row against the current Unity prompt. Only the local menu
    // supplies arguments to the engine. A different prompt cannot reuse it.
    internal static Game.Choice? Match(Command command, Game.Prompt prompt, Game.Frame frame, string? question = null)
    {
        var row = command.row;
        if (row == null || row.args == null || command.view != prompt.Name || command.a != prompt.A
            || command.b != prompt.B || command.c != prompt.C || command.view != frame.window
            || frame.subtype != (command.view == "RunList" ? command.b : command.a))
            return null;
        if (row.material_slot != null && (command.materials == null || row.api != "list")) return null;
        if (command.materials != null && !MaterialRows(command, frame)) return null;
        if (command.question != null || command is { view: "RunDialog", a: 3, b: 1 })
        {
            // A Yes/No result is 0 or 1. The card name in this text is
            // display metadata, sometimes absent from the live menu. It
            // is never sufficient by itself to establish dialog identity.
            if (command is not { view: "RunDialog", a: 3, b: 1, hand_uid: 0 }
                    || String.IsNullOrWhiteSpace(question) || command.question != question
                    || row is not { api: "dialog", card_id: >= 0, text_id: 1, value: null }
                    || row.args.Length != 1 || row.args[0] is not (0 or 1)
                    || frame.selection != null || frame.choices.Count != 2
                    || (row.card_id != 0 && !frame.board.cards.Any(x => x.card_id == row.card_id))
                    || !frame.choices.All(x => x is { api: "dialog", text_id: 1, value: null }
                        && x.args.Length == 1 && (x.card_id == 0 || x.card_id == row.card_id))
                    || !frame.choices.Select(x => x.args[0]).OrderBy(x => x).SequenceEqual(new[] { 0, 1 }))
                return null;
            return frame.choices.Single(x => x.args[0] == row.args[0]);
        }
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
