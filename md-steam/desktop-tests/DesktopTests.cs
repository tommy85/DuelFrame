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

    static void CheckMaterials(Game game)
    {
        Fake.Materials = new[] { 25, 26, 26 };
        Fake.ListIds = new[] { 26, 25, 26 };
        Fake.ListUids = new[] { 9103, 9101, 9102 };
        Fake.Bounds = (1,1);
        Fake.Multi = false;
        var worker = new Worker { currentViewType="RunList", IsActive=true };
        var prompt = new Game.Prompt("RunList",1,39);
        var first = new[] { 0,1,0,3,26 };
        var last = new[] { 2,1,0,2,26 };
        var select = new Game.Choice("list",new[] {2},26,material_slot:new[] {1,0,2});
        var command = new Exchange.Command(1,"RunList",1,39,0,select,materials:new[] {last});
        var current = game.CaptureOrder(worker,prompt,command)!;
        var frame = current.Frame;
        Check(frame.choices.Count(c=>c.api=="list")==3 && frame.selection!.copies==null);
        Check(Exchange.Match(command,prompt,frame)?.args[0]==2 && game.CurrentMaterials(command,current));
        Check(!JsonSerializer.Serialize(frame).Contains("9103"));
        Check(Exchange.Match(command with { materials=null },prompt,frame)==null);
        Check(Exchange.Match(command with { materials=new[] {first} },prompt,frame)==null);
        Check(Exchange.Match(command with { row=select with {material_slot=new[] {1,0,3}} },prompt,frame)==null);
        var binding = new Exchange.MaterialBinding();
        Check(binding.Same(command,prompt,current));
        Check(binding.Same(command,prompt,current));
        Fake.ListUids = new[] {9102,9101,9103};
        Check(!game.CurrentMaterials(command,current));
        Fake.Swapped=true;
        Check(!game.CurrentMaterials(command,current)); // list and board both changed after capture
        var refreshed=game.CaptureOrder(worker,prompt,command)!;
        Check(game.CurrentMaterials(command,refreshed));
        Check(!binding.Same(command,prompt,refreshed));
        Check(!binding.Same(command,prompt,current));
        var again=command with { seq=2 };
        Check(binding.Same(again,prompt,current));
        Check(!binding.Same(again,new Game.Prompt("RunList",1,39),current));
        Fake.Swapped=false;
        Check(Exchange.Match(command,prompt,game.CaptureOrder(worker,prompt,command)!.Frame)==null);
        Fake.ListUids = new[] {9103,9101,9102};
        Fake.Bounds=(2,2);
        Fake.Multi=true;
        var many = command with {row = new Game.Choice("multi",new[] {2,0}), materials=new[]{last,first}};
        var packet = JsonSerializer.Deserialize<Exchange.Command>(JsonSerializer.Serialize(many))!;
        current=game.CaptureOrder(worker,prompt,packet)!;
        frame=current.Frame;
        Check(game.CurrentMaterials(packet,current) && Exchange.Match(packet,prompt,frame)!.args.SequenceEqual(new[]{2,0}));
        Check(Exchange.Match(packet with {materials=new[]{last}},prompt,frame)==null);
        Check(Exchange.Match(packet with {materials=new[]{first,last}},prompt,frame)==null);
        Check(Exchange.Match(packet with {materials=new[]{first,first}},prompt,frame)==null);
        Check(!game.CurrentMaterials(packet with {materials=new[]{new[] {2,0,0,2,26}}},current));
        Check(!game.CurrentMaterials(packet with {materials=new[]{new[] {2,1,0,4,26}}},current));
        Check(Fake.Submitted == null);
        game.Submit(Exchange.Match(packet,prompt,frame)!,worker,"RunList",39);
        Check(Fake.Submitted!.SequenceEqual(new[]{2,0}));
        Fake.Submitted=null;
        Fake.Materials=Array.Empty<int>();
        Fake.ListIds=Fake.ListUids=null;
        Fake.Bounds=null;
        Fake.Multi=false;
    }

    static void Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "public-events")
        {
            PublicEvents.Run();
            return;
        }
        if (args.Length > 0)
        {
            if (args.Length < 2 || args[0] != "room")
                throw new ArgumentException("expected room and one or more engine traces");
            Traced.Room = true;
            Environment.ExitCode = Replay.Run(args[1..], false);
            return;
        }
        int pid = Environment.ProcessId;
        var config = new Lease(pid, Guid.NewGuid().ToString("N"), "room", "engine", channel: 2);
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
        Check(!(config with { mode = "solo", output = "mouse" }).Valid(pid));
        Check(!(config with { mode = "solo", output = "engine" }).Valid(pid));
        var game = new Game(typeof(Fake));
        var told = new Told(game, 1);
        var fieldReader = new Told(new Game(typeof(Traced)), 1);
        var unit = new Game.Card(1, 3, 0, true, 40);
        var basic = new Traced.BasicVal { CardID = 55, OrgAtk = 1400, OrgDef = 700 };
        var fieldRow = new Dictionary<string, object?>();
        fieldReader.FieldIdentity(fieldRow, unit with { face_up = false }, basic);
        fieldReader.FieldIdentity(fieldRow, unit with { index = 1 }, basic);
        Check(fieldRow.Count == 0 && Traced.Missed.Count == 0);
        fieldReader.FieldIdentity(fieldRow, unit with { locate = 8 }, basic);
        Check((int)fieldRow["current_id"]! == 55 && !fieldRow.ContainsKey("trap_form") && Traced.Missed.Count == 0);
        foreach (var method in new[] { "TrapMonster", "Trap", "NormalMonster", "TunerMonster" })
            Traced.Calls[JsonSerializer.Serialize(new object[] { "DuelIsThis" + method, 1, 3 })] =
                JsonSerializer.SerializeToElement(method == "Trap" ? 0 : 1);
        fieldReader.FieldIdentity(fieldRow, unit, basic);
        var form = JsonSerializer.SerializeToElement(fieldRow["trap_form"]);
        Check(!form.GetProperty("trap").GetBoolean() && form.GetProperty("normal").GetBoolean()
              && form.GetProperty("tuner").GetBoolean());
        Check(form.GetProperty("base_attack").GetInt32() == 1400 && form.GetProperty("base_defense").GetInt32() == 700);
        Check(Traced.Missed.Count == 0);
        Traced.Calls.Clear();
        var oldField = JsonSerializer.SerializeToElement(new { at = new[] { 1, 3 } });
        var modernField = JsonSerializer.SerializeToElement(new { at = new[] { 1, 3 }, current_id = 40, trap_form = (object?)null });
        void Expect(JsonElement row) => Traced.ExpectedFields(JsonSerializer.SerializeToElement(
            new { facts = new { field = new[] { row } } }));
        Expect(oldField);
        Check(Traced.IsThisTrapMonster(1, 3) == 0 && Traced.Missed.Count == 0);
        Traced.Calls["[\"DuelIsThisTrapMonster\",1,3]"] = JsonSerializer.SerializeToElement(1);
        Check(Traced.IsThisTrapMonster(1, 3) == 1);
        Traced.Calls.Clear();
        Check(Replay.LegacyField("facts.field[0]", "current_id", oldField)
              && !Replay.LegacyField("frame.board", "current_id", oldField));
        Check(!Replay.LegacyField("facts.field[0]", "current_id", modernField)
              && !Replay.LegacyField("facts.field[0]", "trap_form", modernField));
        var noForm = JsonSerializer.SerializeToElement(new { at = new[] { 1, 3 }, current_id = 40 });
        Check(Replay.Same("asked", modernField, oldField, "facts.field[0]"));
        Check(Replay.Same("asked", modernField, modernField, "facts.field[0]"));
        Check(!Replay.Same("asked", noForm, modernField, "facts.field[0]"));
        var falseForm = JsonSerializer.SerializeToElement(new { at = new[] { 1, 3 }, current_id = 40, trap_form = false });
        Check(!Replay.Same("asked", falseForm, modernField, "facts.field[0]"));
        Check(!Replay.Same("asked", null, JsonSerializer.SerializeToElement(false), "facts.field[0].trap_form.tuner"));
        Expect(modernField);
        Check(Traced.IsThisTrapMonster(1, 3) == 0 && Traced.Missed["DuelIsThisTrapMonster"] == 1);
        Traced.Missed.Clear();
        Traced.Calls["[\"basic\",1,16,2]"] = JsonSerializer.SerializeToElement(
            new int[] { 54, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 });
        Traced.Calls["[\"DuelGetCardUniqueID\",1,16,2]"] = JsonSerializer.SerializeToElement(876);
        var visiblePile = fieldReader.PublicPileNames(new[] {
            unit with { locate = 16, index = 2 }, unit with { locate = 17, face_up = false },
            unit with { locate = 13 }, unit with { locate = 15 }, unit with { locate = 16, card_id = 0 }
        });
        Check(Traced.Missed.Count == 0 && visiblePile.Count == 1 &&
              visiblePile[0].SequenceEqual(new[] { 1, 16, 2, 40, 54 }));
        Traced.Calls["[\"DuelGetCardIDByUniqueID2\",876]"] = JsonSerializer.SerializeToElement(40);
        fieldReader.Event("CardMove", 876, 1 | 3 << 1 | 1 << 14, 1 | 16 << 1 | 2 << 6 | 1 << 14, null);
        Traced.Calls["[\"basic\",1,16,1]"] = JsonSerializer.SerializeToElement(
            new int[] { 40, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 });
        Traced.Calls["[\"DuelGetCardUniqueID\",1,16,1]"] = JsonSerializer.SerializeToElement(126);
        var twoCopies = fieldReader.PublicPileNames(new[] { unit with { locate = 16, index = 2 },
                                                          unit with { locate = 16, index = 1 } });
        Check(twoCopies[0].SequenceEqual(new[] { 1, 16, 2, 40, 54, 1 })
              && twoCopies[1].SequenceEqual(new[] { 1, 16, 1, 40, 40 }) && Traced.Missed.Count == 0);
        var traceOps = JsonSerializer.SerializeToElement(new object[][] {
            new object[] { "earlier", 0, false },
            new object[] { "request", 1, true, new { facts = new { pile_names = Array.Empty<int[]>() } } },
            new object[] { "request", 0, true, new { facts = new { } } },
            new object[] { "earlier", 0, false },
            new object[] { "request", 0, true, new { facts = new { pile_names = Array.Empty<int[]>() } } }
        });
        Check(!Replay.HasPileNames(traceOps, 0, 0) && Replay.HasPileNames(traceOps, 0, 1)
              && !Replay.HasPileNames(traceOps, 2, 0) && Replay.HasPileNames(traceOps, 3, 0));
        Traced.Calls.Clear();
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
        Check(!game.Allowed);
        game.DesktopMode = "solo";
        Check(!game.Allowed);
        try { game.Submit(summon, worker, "WaitInput", 2); throw new Exception("retired mode"); }
        catch (InvalidOperationException) { }
        Check(Fake.Calls == 0);
        game.DesktopMode = "";
        Fake.CachedGameMode = "Room";
        Fake.BothHuman = true;
        Check(!game.Allowed);
        game.DesktopMode = "room";
        Check(game.Allowed);
        game.Submit(summon, worker, "WaitInput", 2);
        Check(Fake.Calls == 1);
        game.DesktopMode = "ranked";
        foreach (string mode in new[] { "Room", "RankSingle", "DuelistCup", "RankEvent", "Rate", "SoloSingle", "Unknown" })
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
        Check(Fake.Calls == 2);
        game.DesktopMode = "rating";
        Check(!game.Allowed);
        Fake.CachedGameMode = "Rate";
        Check(game.Allowed);
        Fake.CachedGameMode = "SoloSingle";
        Check(!game.Allowed);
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
        game.DesktopMode = "room";
        CheckMaterials(game);
        Fake.ListIds = Array.Empty<int>();
        Fake.Bounds = (1, 0);
        Fake.Multi = false;
        worker.IsActive = true;
        var names = new List<Game.Choice>();
        Check(game.NameOptions(145, names) == null);
        var selection = game.NameOptions(143, names);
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
        foreach (var (type, kind) in new[] { (140, "card"), (141, "main"), (147, "normal") })
        {
            var typed = new List<Game.Choice>();
            var menu = game.NameOptions(type, typed);
            Check(menu?.declaration == kind && menu.count == typed.Count && typed.Count > 256);
            Check(typed.Select(row => row.card_id).SequenceEqual(typed.Select(row => row.card_id).Distinct().OrderBy(x => x)));
            var choice = typed[typed.Count / 2];
            Fake.Expected = (uint)choice.card_id;
            var start = Fake.Calls;
            game.Submit(choice, worker, "RunList", type);
            Check(Fake.Calls == start + 1);
        }
        Fake.Bounds = (1, 1);
        Check(game.NameOptions(145, new List<Game.Choice>()) == null);
        Fake.ListIds = new[] { 70, 71, 72 };
        foreach (var (type, kind) in new[] { (141, "main"), (143, "monster"), (147, "normal") })
        {
            var rows = new List<Game.Choice>();
            Check(game.NameOptions(type, rows)?.declaration == kind && rows.Count > 256);
            Check(!rows.Any(x => Fake.ListIds.Contains(x.card_id)));
            Fake.Expected = (uint)rows[0].card_id;
            int calls = Fake.Calls;
            game.Submit(rows[0], worker, "RunList", type);
            Check(Fake.Calls == calls + 1);
        }
        var unrestricted = new List<Game.Choice>();
        Check(game.NameOptions(140, unrestricted) is { declaration: "card", count: > 256 });
        var answer = unrestricted.First(x => !Fake.ListIds.Contains(x.card_id));
        Fake.Expected = (uint)answer.card_id;
        int callsBefore = Fake.Calls;
        game.Submit(answer, worker, "RunList", 140);
        Check(Fake.Calls == callsBefore + 1);
        try
        {
            game.Submit(answer with { card_id = Fake.ListIds[0] }, worker, "RunList", 140);
            throw new Exception("stale list card was accepted");
        }
        catch (InvalidOperationException) { }
        Check(Fake.Calls == callsBefore + 1);
        Console.WriteLine($"{checkedCount} desktop plugin checks passed");
    }
}
