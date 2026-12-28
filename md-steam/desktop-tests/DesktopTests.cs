using MirrorForce.MD;
using System.Text.Json;

internal static class DesktopTests
{
    static int checkedCount;
    static void Check(bool value)
    {
        if (!value) throw new Exception($"condition {checkedCount + 1} failed");
        checkedCount++;
    }

    static void Main(string[] args)
    {
        if (args.Length > 0)
        {
            if (args.Length < 2 || args[0] is not ("room" or "solo"))
                throw new ArgumentException("expected room|solo and one or more engine traces");
            Traced.Room = args[0] == "room";
            int start = 1;
            if (!Traced.Room && args[1] == "--frames" && args.Length >= 4)
            {
                Replay.CaptureDirectory = Directory.CreateDirectory(args[2]).FullName;
                start = 3;
            }
            Environment.ExitCode = Replay.Run(args[start..], !Traced.Room);
            return;
        }
        int pid = Environment.ProcessId;
        var config = new Lease(pid, Guid.NewGuid().ToString("N"), "room", "engine");
        Check(config.Valid(pid));
        Check(!(config with { mode = "rank" }).Valid(pid));
        Check((config with { mode = "check", output = "none" }).Valid(pid));
        Check(!(config with { mode = "check" }).Valid(pid));
        Check((config with { mode = "ranked", control = Guid.NewGuid().ToString("N") }).Valid(pid));
        Check(!(config with { mode = "ranked", output = "mouse" }).Valid(pid));
        Check(!(config with { control = "../other" }).Valid(pid));
        Check(!(config with { session = "../other" }).Valid(pid));
        Check(!config.Valid(pid + 1));
        Check(!(config with { output = "mouse" }).Valid(pid));
        Check((config with { mode = "solo", output = "mouse" }).Valid(pid));
        var game = new Game(typeof(Fake));
        var told = new Told(game, 1);
        Fake.CurrentPhase = Fake.Phase.Battle;
        Fake.CurrentStep = 2;
        Fake.DamageStep = 2;
        told.Event("CardHappen", 0, 44, 0, null);
        Fake.CurrentStep = 3;
        told.Event("CardHappen", 0, 44, 0, null);
        JsonElement Timing() => JsonSerializer.SerializeToElement(told.Tail()).GetProperty("battle_steps");
        Check(Timing().GetRawText() == "[[0,2,0],[1,3,2]]");
        told.Heard(1);
        Check(Timing().GetRawText() == "[[1,3,2]]");
        told.Heard(2);
        Check(Timing().GetArrayLength() == 0);
        Fake.DamageStep = 0;
        told.Event("CardHappen", 0, 44, 0, null);
        Check(Timing().GetArrayLength() == 0);
        Fake.CurrentPhase = Fake.Phase.Main;
        Fake.CurrentStep = Fake.DamageStep = 0;
        var worker = new Worker();
        var summon = new Game.Choice("command", new[] { 1, 13, 0, 4 });
        Fake.Calls = 0;
        Fake.CachedGameMode = "SoloSingle";
        Game.Choice? clicked = null;
        game.Pointer = (row, _, _) => clicked = row;
        game.Submit(summon, worker, "WaitInput", 2);
        Check(clicked == summon && Fake.Calls == 0);
        game.Pointer = null;
        game.Submit(summon, worker, "WaitInput", 2);
        Check(Fake.Calls == 1);
        Fake.CachedGameMode = "Room";
        Fake.BothHuman = true;
        Check(!game.Allowed);
        game.DesktopMode = "room";
        Check(game.Allowed);
        game.Submit(summon, worker, "WaitInput", 2);
        Check(Fake.Calls == 2);
        game.DesktopMode = "ranked";
        foreach (string mode in new[] { "Room", "RankSingle", "DuelistCup", "RankEvent", "SoloSingle", "Unknown" })
        {
            Fake.CachedGameMode = mode;
            Check(!game.Allowed);
        }
        Fake.CachedGameMode = "Rank";
        Fake.Replay = true;
        Check(!game.Allowed);
        Fake.Replay = false;
        Check(game.Allowed);
        game.Submit(summon, worker, "WaitInput", 2);
        Check(Fake.Calls == 3);
        game.DesktopMode = "room";
        Fake.CachedGameMode = "Room";
        Fake.Calls = 2;
        Fake.Replay = true;
        Check(!game.Allowed);
        Fake.Replay = false;
        foreach (string mode in new[] { "Rank", "RankSingle", "DuelistCup", "RankEvent", "SoloSingle", "Unknown" })
        {
            Fake.CachedGameMode = mode;
            Check(!game.Allowed);
            try { game.Submit(summon, worker, "WaitInput", 2); throw new Exception("unauthorized submit"); }
            catch (InvalidOperationException) { }
        }
        Check(Fake.Calls == 2);
        var board = new Game.Board(1, 1, 1, 2, new[] { 8000, 8000 }, Array.Empty<int[]>(), new());
        var frame = new Game.Frame(board, "WaitInput", 2, new() { summon });
        var prompt = new Game.Prompt("WaitInput", 2, 0, 2);
        var requested = new Exchange.Command(1, "WaitInput", 2, 0, 2, summon);
        var copy = JsonSerializer.Deserialize<Exchange.Command>(JsonSerializer.Serialize(requested))!;
        Check(ReferenceEquals(Exchange.Match(copy, prompt, frame), summon));
        Check(Exchange.Match(copy with { a = 3 }, prompt, frame) == null);
        Check(Exchange.Match(copy with { c = 0 }, prompt, frame) == null);
        Check(Exchange.Match(copy, prompt, frame with { subtype = 3 }) == null);
        Check(Exchange.Match(copy with { row = new Game.Choice("surrender", Array.Empty<int>()) }, prompt, frame) == null);
        var picks = new List<Game.Choice> { new("pick", new[] { 0 }), new("pick", new[] { 2 }) };
        var list = new Game.Frame(board, "RunList", 6, picks, new Game.Selection(1, 2, 3, true, Array.Empty<int>()));
        prompt = new Game.Prompt("RunList", 1, 6, 0);
        Game.Choice? Multi(params int[] indices) => Exchange.Match(
            new Exchange.Command(2, "RunList", 1, 6, 0, new Game.Choice("multi", indices)), prompt, list);
        Check(Multi(0, 2) != null);
        Check(Multi(0, 0) == null && Multi(1) == null && Multi() == null);
        Fake.CachedGameMode = "Room";
        Fake.ListIds = Array.Empty<int>();
        Fake.Bounds = (1, 0);
        Fake.Multi = false;
        worker.IsActive = true;
        var names = new List<Game.Choice>();
        Check(game.MonsterOptions(145, names) == null);
        var selection = game.MonsterOptions(143, names);
        Check(selection is { declaration: "monster", multi: false } && selection.count == names.Count);
        Check(names.Count > 256 && names.Select(x => x.card_id).SequenceEqual(names.Select(x => x.card_id).Distinct().OrderBy(x => x)));
        var chosen = names[^1];
        Fake.Expected = (uint)chosen.card_id;
        var before = Fake.Calls;
        game.Submit(chosen, worker, "RunList", 143);
        Check(Fake.Calls == before + 1);
        try
        {
            game.Submit(chosen with { args = new[] { 0 } }, worker, "RunList", 143);
            throw new Exception("different declaration row was accepted");
        }
        catch (InvalidOperationException) { }
        Check(Fake.Calls == before + 1);
        Fake.Bounds = (1, 1);
        Check(game.MonsterOptions(143, new List<Game.Choice>()) == null);
        Console.WriteLine($"{checkedCount} desktop plugin checks passed");
    }
}
