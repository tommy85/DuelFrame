using System.Text.Json;
using MirrorForce.MD;

internal static class PublicEvents
{
    static int checks;

    static void Require(bool passes)
    {
        if (!passes) throw new InvalidDataException($"Public event check {checks + 1} failed");
        checks++;
    }

    static void Set(int value, params object[] args) =>
        Traced.Calls[JsonSerializer.Serialize(args)] = JsonSerializer.SerializeToElement(value);

    static int Slot(int zone, int index = 0, bool up = true) =>
        zone << 1 | index << 6 | (up ? 1 << 14 : 0);

    static void At(int zone, int index, int handle, bool face)
    {
        Set(index + 1, "DuelGetCardNum", 0, zone);
        Set(handle, "DuelGetCardUniqueID", 0, zone, index);
        Set(face ? 1 : 0, "DuelGetCardFace", 0, zone, index);
    }

    static JsonElement Tail(Told told) => JsonSerializer.SerializeToElement(told.Tail());

    static void SingleHandDisplay()
    {
        var game = new Game(typeof(Traced));
        var t = new Told(game, 1);
        game.ObserveHand("HandOpen", 0, 3, 0, 1);
        Require(!game.HasOpenHand);
        t.Event("HandOpen", 0, 3, 0, null);
        t.Event("HandOpen", 2, 3, 100, null);
        Set(2, "DuelGetCardNum", 0, 13);
        Set(0, "DuelGetHandCardOpen", 0, 0);
        Set(1, "DuelGetHandCardOpen", 0, 1);
        Set(0, "DuelGetCardFace", 0, 13, 1);
        t.Event("HandOpen", 0, 3, 100, null);
        At(13, 1, 102, true);
        t.Event("HandOpen", 0, 3, 100, null);
        Set(1, "DuelGetHandCardOpen", 0, 0);
        Set(1, "DuelGetCardFace", 0, 13, 0);
        Set(102, "DuelGetCardUniqueID", 0, 13, 0);
        t.Event("HandOpen", 0, 3, 102, null);
        Require(Traced.Missed.Count == 0);
        Require(Tail(t).GetProperty("log").GetArrayLength() == 0);
        Set(0, "DuelGetHandCardOpen", 0, 0);
        Set(71, "DuelGetCardIDByUniqueID2", 102);
        t.Event("HandOpen", 0, 3, 102, null);
        Require(Traced.Missed.Count == 0);
        Require(Tail(t).GetProperty("log").GetRawText() == "[[\"CardLockon\",0,269,2,71]]");
        Set(100, "DuelGetCardUniqueID", 0, 13, 0);
        t.Event("CardLockon", 0, 269, 2, null);
        t.Event("RunDialog", 2, 590, 102, null);
        Require(Tail(t).GetProperty("log").GetArrayLength() == 1);
        t.Event("CardLockon", 0, 269, 2, null);
        t.Event("RunDialog", 2, 590, 102, null);
        Require(Tail(t).GetProperty("log").GetArrayLength() == 2);
        t.Event("HandOpen", 0, 3, 102, null);
        t.Event("CardUpdate", 0, 0, 0, null);
        t.Event("CardLockon", 0, 269, 2, null);
        t.Event("RunDialog", 2, 590, 102, null);
        Require(Tail(t).GetProperty("log").GetArrayLength() == 4);
        t.Event("HandOpen", 0, 3, 102, null);
        t.Event("CardLockon", 0, 269, 2, null);
        t.Event("RunDialog", 2, 590, 1 << 16 | 102, null);
        Require(Tail(t).GetProperty("log").GetArrayLength() == 6);
        t.Event("HandOpen", 0, 3, 102, null);
        t.Event("CardLockon", 0, 269, 2, null);
        t.Event("RunDialog", 2, 1, 102, null);
        Require(Tail(t).GetProperty("log").GetArrayLength() == 8);
        Require(Traced.Missed.Count == 0);
        Traced.Calls.Clear();
    }

    static void HandDisplayAtSnapshot()
    {
        var game = new Game(typeof(Traced));
        foreach (int p in new[] { 0, 1 })
        {
            var t = new Told(game, p);
            Set(1, "DuelGetCardNum", p, 13);
            Set(0, "DuelGetHandCardOpen", p, 0);
            var current = new Game.Card(p, 13, 0, true, 71);
            t.Event("HandOpen", p, 3, 102, null);
            t.Seen(new() { [104] = current }, new());
            t.Seen(new() { [102] = current with { face_up = false } }, new());
            t.Seen(new() { [102] = current with { player = 1-p } }, new());
            Require(Tail(t).GetProperty("log").GetArrayLength() == 0);
            t.Seen(new() { [102] = current }, new());
            t.Seen(new() { [102] = current }, new());
            Require(Tail(t).GetProperty("log").GetRawText() == $"[[\"CardLockon\",{p},13,2,71]]");
            t.Event("HandOpen", p, 3, 104, null);
            t.Event("HandOpen", p, 0, 0, null);
            t.Seen(new() { [104] = current }, new());
            Require(Tail(t).GetProperty("log").GetArrayLength() == 1);
            Set(102, "DuelGetCardUniqueID", p, 13, 0);
            Set(71, "DuelGetCardIDByUniqueID2", 102);
            var late = new Told(game, p);
            late.Event("HandOpen", p, 3, 102, null);
            late.Event("CardLockon", p, 13, 2, null);
            late.Seen(new() { [102] = current }, new());
            late.Event("RunDialog", 2, 590, p << 16 | 102, null);
            Require(Tail(late).GetProperty("log").GetArrayLength() == 1);
            var spaced = new Told(game, p);
            spaced.Event("HandOpen", p, 3, 102, null);
            spaced.Event("CardUpdate", 0, 0, 0, null);
            spaced.Seen(new() { [102] = current }, new());
            spaced.Event("CardLockon", p, 13, 2, null);
            spaced.Event("RunDialog", 2, 590, p << 16 | 102, null);
            Require(Tail(spaced).GetProperty("log").GetArrayLength() == 2);
            Set(1, "DuelGetHandCardOpen", p, 0);
            Set(1, "DuelGetCardFace", p, 13, 0);
            Set(102, "DuelGetCardUniqueID", p, 13, 0);
            Set(71, "DuelGetCardIDByUniqueID2", 102);
            t.Event("HandOpen", p, 3, 102, null);
            t.Seen(new() { [102] = current }, new());
            Require(Tail(t).GetProperty("log").GetArrayLength() == 2);
            Require(Traced.Missed.Count == 0);
            Traced.Calls.Clear();
        }
    }

    static void Piles()
    {
        var t = new Told(new Game(typeof(Traced)), 1);
        // No name callback is installed for either concealed card.
        int deck = Slot(15, 0, false), back = Slot(17, 1, false);
        t.Event("CardMove", 802, deck, Slot(17, 0, false), null);
        t.Event("CardMove", 804, deck, back, null);
        At(17, 1, 802, false);
        t.Event("CardLockon", 0, 273, 0, null);
        t.Event("CardMove", 802, back, deck, null);
        Require(t.Departure == null);
        t.Event("CardMove", 802, deck, back, null);
        Require(Traced.Missed.Count == 0);
        var closed = Tail(t);
        Require(closed.GetProperty("back_refs").GetRawText() == "[[2,1],[3,1]]");
        Require(!closed.TryGetProperty("pile_refs", out _));
        Require(closed.GetProperty("log").EnumerateArray().All(row => row[4].GetInt32() == 0));
        Require(!closed.GetRawText().Contains("802") && !closed.GetRawText().Contains("804"));
        Set(70, "DuelGetCardIDByUniqueID2", 802);
        At(17, 1, 802, true);
        t.Event("CardFlipTurn", Slot(17, 1), 1, 0, null);
        t.Event("CardLockon", 0, 273, 0, null);
        At(17, 1, 802, false);
        t.Event("CardFlipTurn", back, 0, 0, null);
        t.Event("CardMove", 802, back, Slot(16), null);
        t.Event("CardMove", 802, Slot(16), Slot(14, 9), null);
        Require(t.Departure is (9, 1));
        Set(2, "DuelGetTurnNum");
        Set(2, "DuelGetCurrentPhase");
        t.Event("CardHappen", Slot(14, 9), 70, 12 << 16 | 802, null);
        t.Event("CardMove", 802, Slot(14, 9), Slot(13, 0, false), null);
        Require(t.Departure == null);
        var output = Tail(t);
        Require(output.GetProperty("pile_refs").GetRawText() == "[[6,1],[7,1],[9,2],[10,10],[11,10]]");
        Require(output.GetProperty("back_refs").GetRawText() == "[[2,1],[3,1],[5,5],[8,8]]");
        Require(output.GetProperty("log")[7][4].GetInt32() == 0);
        t.Heard(7);
        var partial = Tail(t);
        Require(partial.GetProperty("log_at").GetInt64() == 7);
        Require(partial.GetProperty("back_refs").GetRawText() == "[[8,8]]");
        Require(partial.GetProperty("pile_refs").GetRawText() == "[[7,1],[9,2],[10,10],[11,10]]");
        t.Heard(12);
        Require(!Tail(t).TryGetProperty("back_refs", out _) && !Tail(t).TryGetProperty("pile_refs", out _));
        Require(Traced.Missed.Count == 0 && t.Lost == 0);
    }

    static void GravePromotion()
    {
        var t = new Told(new Game(typeof(Traced)), 1);
        Set(99, "DuelGetCardIDByUniqueID2", 902);
        Set(99, "DuelGetCardIDByUniqueID2", 904);
        t.Event("CardMove", 902, Slot(3), Slot(16), null);
        t.Event("CardMove", 904, Slot(4), Slot(16, 1), null);
        At(16, 1, 902, true);
        t.Event("GraveTop", 0, 16, 902, null);
        t.Event("CardLockon", 0, 272, 1, null);
        t.Event("CardLockon", 0, 272, 1, null);
        t.Event("GraveTop", 0, 16, 904, null);
        t.Event("CardLockon", 0, 272, 1, null); // table still names the other copy
        Set(100, "DuelGetCardIDByUniqueID2", 902);
        t.Event("GraveTop", 0, 16, 902, null);
        t.Event("CardLockon", 0, 272, 1, null); // recycled handle with a different print
        var tail = Tail(t);
        Require(tail.GetProperty("grave_marks").GetRawText() == "[[2,1]]");
        Require(!tail.TryGetProperty("pile_refs", out _) && tail.GetProperty("log").GetArrayLength() == 6);
        Require(!tail.GetRawText().Contains("902") && !tail.GetRawText().Contains("904"));
        t.Heard(3);
        Require(!Tail(t).TryGetProperty("grave_marks", out _));
        Require(Traced.Missed.Count == 0 && t.Lost == 0);
    }

    static void Receipt()
    {
        var t = new Told(new Game(typeof(Traced)), 1);
        Bridge.Request? captured = null;
        var bridge = new Bridge(_ => { }, send: frame =>
        {
            captured = frame;
            return Task.FromResult<Bridge.Reply?>(null);
        }, told: t);
        int grave = Slot(16), end = Slot(16, 1);
        Set(99, "DuelGetCardIDByUniqueID2", 902);
        Set(99, "DuelGetCardIDByUniqueID2", 904);
        bridge.Effect("CardMove", 902, Slot(3), grave);
        bridge.Effect("CardMove", 904, Slot(4), end);
        At(16, 1, 902, true);
        bridge.Effect("CardLockon", 0, 272, 0);
        bridge.Effect("CardMove", 902, end, Slot(15, 0, false));
        bridge.Effect("DuelEnd", 1, 1);
        bridge.End("Win", 1, new Game.Board(1, 3, 0, 5, new[] { 0, 8000 }, new[] { new int[18], new int[18] }, new()));
        bridge.Close();
        Require(captured?.terminal != null);
        var receipt = captured!.events.Single(x => x.name == "CardMove" && x.entry.HasValue);
        Require(receipt.entry == 1 && receipt.log_at == 3);
        var tail = JsonSerializer.SerializeToElement(captured.terminal);
        Require(tail.GetProperty("pile_refs").GetRawText() == "[[2,1],[3,1]]");
        Require(!tail.GetRawText().Contains("902") && !tail.GetRawText().Contains("904"));
        Require(Traced.Missed.Count == 0 && t.Lost == 0);
    }

    static void LongInterval()
    {
        var t = new Told(new Game(typeof(Traced)), 1);
        for (int i = 0; i < 8200; i++) t.Event("DeckShuffle", 0, 0, 0, null);
        Require(t.Lost == 0 && Tail(t).GetProperty("log").GetArrayLength() == 8200);
        t.Heard(8200);
        Require(Tail(t).GetProperty("log").GetArrayLength() == 0);
    }

    static void MissingPosition()
    {
        foreach (var z in new[] { 14, 16, 17 })
        {
            Traced.Calls.Clear();
            var t = new Told(new Game(typeof(Traced)), 1);
            Set(99, "DuelGetCardIDByUniqueID2", 902);
            t.Event("CardMove", 902, Slot(0), Slot(z, 1), null);
            Set(1, "DuelGetCardNum", 0, z);
            t.Event("CardLockon", 0, 256 | z, 0, null);
            if (z == 17) t.Event("CardFlipTurn", Slot(z, 1, false), 0, 0, null);
            Require(!Tail(t).TryGetProperty("pile_refs", out _));
            Require(Traced.Missed.Count == 0);
            At(z, 1, 902, true);
            t.Event("CardLockon", 0, 256 | z, 0, null);
            Require(Tail(t).GetProperty("pile_refs").GetArrayLength() == 1);
            Set(1, "DuelGetCardNum", 0, z);
            t.Event("CardLockon", 0, 256 | z, 0, null);
            Require(Tail(t).GetProperty("pile_refs").GetArrayLength() == 1);
        }
    }

    static void PendingClose(string result)
    {
        var t = new Told(new Game(typeof(Traced)), 1);
        var response = new TaskCompletionSource<Bridge.Reply?>();
        var sent = new TaskCompletionSource<Bridge.Request>();
        Bridge.Request? previous = null;
        var bridge = new Bridge(_ => { }, send: frame =>
        {
            if (frame.terminal != null)
            {
                sent.SetResult(frame);
                return Task.FromResult<Bridge.Reply?>(null);
            }
            previous = frame;
            return response.Task;
        }, told: t);
        var board = new Game.Board(1, 3, 0, 5, new[] { 0, 8000 }, new[] { new int[18], new int[18] }, new());
        At(16, 0, 902, true);
        At(17, 0, 904, false);
        Set(99, "DuelGetCardIDByUniqueID2", 902);
        bridge.Effect("CardMove", 902, Slot(2), Slot(16));
        bridge.Effect("CardLockon", 0, 16, 0);
        bridge.Effect("CardMove", 904, Slot(15, up: false), Slot(17, up: false));
        bridge.Effect("CardLockon", 0, 17, 0);
        var request = new Game.Frame(board, "", 0, new());
        var facts = JsonSerializer.Deserialize<Dictionary<string, object?>>(Tail(t).GetRawText())!;
        typeof(Bridge).GetMethod("Send", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!
            .Invoke(bridge, new object[] { request, "", Array.Empty<int>(), false, facts, 4L, 0L });
        bridge.Effect("CardMove", 902, Slot(16), Slot(15, up: false));
        bridge.Effect("CardMove", 904, Slot(17, up: false), Slot(15, up: false));
        for (int i = 0; i < 520; i++) bridge.Effect("DeckShuffle", 0, 0);
        bridge.Effect("DuelEnd", 1, 1);
        bridge.End("Win", 1, board);
        bridge.Close();
        Require(!sent.Task.IsCompleted && previous != null);
        if (result == "failure") response.SetException(new IOException("reply failed"));
        else if (result == "missing") response.SetResult(null);
        else response.SetResult(new(result == "duel" ? "other" : previous!.duel,
                                   previous!.seq + (result == "seq" ? 1 : 0), null));
        var end = sent.Task.GetAwaiter().GetResult();
        var tail = JsonSerializer.SerializeToElement(end.terminal);
        bool confirmed = result == "matching";
        Require(tail.GetProperty("log_at").GetInt64() == (confirmed ? 4 : 0));
        Require(tail.GetProperty("lost").GetInt32() == (confirmed ? 0 : 1));
        Require(tail.GetProperty("log").GetArrayLength() == (confirmed ? 523 : 527));
        Require(tail.GetProperty("pile_refs").GetRawText() == (confirmed ? "[[4,1]]" : "[[1,1],[4,1]]"));
        Require(tail.GetProperty("back_refs").GetRawText() == (confirmed ? "[[5,3]]" : "[[3,3],[5,3]]"));
        Require(end.events.Count(x => x.entry == 1 && x.log_at == 4) == 1);
        Require(end.events.Count(x => x.name == "DeckShuffle") == 520);
        Require(Traced.Missed.Count == 0);
    }

    static void BlindGroup()
    {
        Traced.Calls.Clear();
        var t = new Told(new Game(typeof(Traced)), 1);
        Set(77, "DuelGetCardIDByUniqueID2", 901);
        t.Event("ChainSet", 257, 1, 901 << 16 | 1, null);
        t.Event("ChainRun", 257, 1, 901 << 16 | 1, null);
        Set(40, "DuelGetCardNum", 1, 15);
        for (int i = 0; i < 3; i++)
        {
            Set(i == 0 ? 66 : 88, "DuelGetCardIDByUniqueID2", 101 + i * 2);
            t.Event("CardLockon", 1, 15, 2, null);
            t.Event("RunDialog", 2, 0, 101 + i * 2, null);
            t.Heard(3+i);
        }
        Require(t.OfferedGroup() is (2,3,1));
        Require(t.OfferedGroup() == null);
        t.Event("DeckShuffle", 1, 0, 0, null);
        Require(t.OfferedGroup() == null);
        Require(Traced.Missed.Count == 0);
    }

    static void Inspections()
    {
        Traced.Calls.Clear();
        var game = new Game(typeof(Traced));
        var t = new Told(game, 1);
        Set(77, "DuelGetCardIDByUniqueID2", 901);
        t.Event("ChainSet", 257, 1, 901 << 16 | 1, null);
        t.Event("ChainRun", 257, 1, 901 << 16 | 1, null);
        Set(3, "DuelListGetItemMax");
        Set(3, "DuelGetCardNum", 0, 14);
        Set(0, "DuelListGetSelectMin");
        Set(0, "DuelListGetSelectMax");
        Set(0, "DuelListIsMultiMode");
        for (int i = 0; i < 3; i++)
        {
            Set(800 + 2 * i, "DuelListGetItemUniqueID", i);
            Set(14, "DuelListGetItemFrom", i);
            Set(0x8010, "DuelListGetItemAttribute", i);
            Set(i == 1 ? 72 : 82, "DuelListGetItemID", i);
            Set(0, "DuelGetCardFace", 0, 14, i);
        }
        t.Event("RunList", 0, 1, 0, null);
        Require(t.Display is { } x && x.cards.SequenceEqual(new[] { 72, 82, 82 }));
        t.Event("CardUpdate", 0, 0, 0, null);
        Require(t.Display == null);
        int[][] counts = { new int[18], new int[18] };
        counts[0][14] = 3;
        var board = new Game.Board(1, 0, 1, 2, new[] { 8000, 8000 }, counts, new());
        for (int p = 0; p <= 1; p++)
            for (int z = 0; z < 12; z++) Set(1, "DuelIsThisZoneAvailable2", p, z, 1);
        Traced.Calls["[\"DuelGetAttachedEffectList\",null]"] = JsonSerializer.SerializeToElement(0);
        var (facts,end) = t.Facts(board, new());
        Require(JsonSerializer.Serialize(facts["inspections"]) == "[[2,0,1,[72,82,82]]]");
        Set(71, "DuelListGetItemID", 2);
        t.Event("RunList", 0, 1, 0, null);
        Require(Tail(t).GetProperty("inspections").GetArrayLength() == 2);
        Require(JsonSerializer.SerializeToElement(t.Tail(end)).GetProperty("inspections").GetRawText()
                == "[[2,0,1,[71,72,82]]]");
        t.Heard(end);
        Require(Tail(t).GetProperty("inspections").GetRawText() == "[[2,0,1,[71,72,82]]]");
        (_, end) = t.Facts(board, new());
        t.Heard(end);
        Set(1, "DuelListGetSelectMax");
        t.Event("RunList", 0, 1, 0, null);
        Require(!Tail(t).TryGetProperty("inspections", out _));
        Require(Traced.Missed.Count == 0);
    }

    static void CoinStatus()
    {
        foreach (string kind in new[] { "heads", "tails", "delayed", "replaced", "stale", "empty",
                                        "different", "hidden", "unconfirmed", "other",
                                        "splitStart", "splitPending", "splitEnd", "atStart",
                                        "tossBefore", "tossAfter", "diceBefore", "diceAfter", "earlierRoll" })
        {
            Traced.Calls.Clear();
            var t = new Told(new Game(typeof(Traced)), 1);
            Set(71, "DuelGetCardIDByUniqueID2", 902);
            Set(72, "DuelGetCardIDByUniqueID2", 904);
            Set(2, "DuelGetCurrentPhase");
            Set(3, "DuelGetTurnNum");
            At(3, 0, 902, true);
            At(12, 0, 904, true);
            void Status(int flags, int param)
            {
                Set(flags, "DuelGetThisCardEffectFlags", 0, 3);
                Set(param, "DuelGetThisCardParameter", 0, 3);
            }
            // Nonzero starting flags rule out a replacement on their own.
            if (kind == "stale") Set(255, "DuelGetThisCardEffectFlags", 0, 3);
            else Status(0, 0);
            t.Event("ChainSet", 0, 3, 902 << 16 | 1, null);
            t.Event("ChainRun", 0, 3, 902 << 16 | 1, null);
            if (kind == "earlierRoll") t.Event("RunCoin", 0, 0, 1, null);
            t.Event("ChainStep", 0, 3, 71, null);
            if (kind == "tossBefore") t.Event("RunCoin", 0, 0, 1, null);
            if (kind == "diceBefore") t.Event("RunDice", 0, 0, 1, null);
            t.Event("CardHappen", 24, 72, 904, null);
            if (kind == "tossAfter") t.Event("RunCoin", 0, 0, 1, null);
            if (kind == "diceAfter") t.Event("RunDice", 0, 0, 1, null);
            if (kind == "atStart") t.Heard(2);
            if (kind == "splitStart") t.Heard(3);
            if (kind == "other") t.Event("CardSet", 0, 0, 0, null);
            if (kind == "replaced") At(12, 0, 906, true);
            if (kind == "empty") Set(0, "DuelGetCardNum", 0, 3);
            if (kind == "hidden") At(3, 0, 902, false);
            if (kind == "different") At(3, 0, 908, true);
            if (kind == "tails") Status(2, 1);
            else if (kind == "unconfirmed") Status(1, 0);
            else if (kind is not ("delayed" or "splitPending")) Status(1, 2);
            t.Event("ChainEnd", 0, 3, 902 << 16 | 1, null);
            if (kind == "splitEnd") t.Heard(4);
            if (kind is "delayed" or "splitPending")
            {
                Require(!Tail(t).TryGetProperty("coin_marks", out _));
                if (kind == "splitPending") t.Heard(3);
                Status(1, 2);
                t.Event("CardUpdate", 0, 0, 0, null);
            }
            if (kind is "heads" or "tails" or "delayed" or "atStart" or "earlierRoll")
            {
                var marks = Tail(t).GetProperty("coin_marks");
                Require(marks.GetRawText() == (kind == "tails" ? "[[4,0,3,1,71,2,1]]" : "[[4,0,3,1,71,1,2]]"));
                Require(JsonSerializer.SerializeToElement(t.Tail(2)).GetProperty("coin_marks").GetRawText() == marks.GetRawText());
                Require(!JsonSerializer.SerializeToElement(t.Tail(3)).TryGetProperty("coin_marks", out _));
                Require(!JsonSerializer.SerializeToElement(t.Tail(4)).TryGetProperty("coin_marks", out _));
                t.Heard(3);
                Require(!Tail(t).TryGetProperty("coin_marks", out _));
                t.Heard(5);
            }
            Require(!Tail(t).TryGetProperty("coin_marks", out _));
            Require(Traced.Missed.Count == 0);
        }
    }

    static void LevelChanges()
    {
        foreach (string variant in new[] { "same", "replaced", "shuffle", "gone", "hidden", "other", "earlier" })
        {
            var t = new Told(new Game(typeof(Traced)), 1);
            Set(71, "DuelGetCardIDByUniqueID2", 902);
            var card = new Game.Card(0, 3, 0, true, 71, level: 8, rank: 0);
            t.Seen(new() { [902] = card }, new());
            if (variant == "earlier") t.Event("TurnChange", 1, 0, 0, null);
            t.Event("ChainEnd", 0, 3, 902 << 16 | 1, null);
            if (variant == "shuffle") t.Event("HandShuffle", 0, 0, 0, null);
            if (variant == "other") t.Event("ChainStep", 0, 3, 71, null);
            var now = new Dictionary<int, Game.Card>();
            if (variant != "gone")
                now[variant == "replaced" ? 904 : 902] = card with { face_up = variant != "hidden", level = 4 };
            t.Seen(now, new());
            t.Seen(now, new());
            if (variant is "same" or "shuffle")
            {
                Require(Tail(t).GetProperty("level_changes").GetRawText() == "[[0,0,3,1,71,8,4]]");
                t.Heard(1);
            }
            Require(!Tail(t).TryGetProperty("level_changes", out _));
            Require(Traced.Missed.Count == 0);
        }
    }

    static void ObservedChanges()
    {
        bool room = Traced.Room;
        int seat = Traced.Me;
        Traced.Room = true;
        Traced.Me = 1;
        Traced.Calls.Clear();
        var game = new Game(typeof(Traced)) { DesktopMode = "room" };
        var t = new Told(game, 1);
        for (int p = 0; p < 2; ++p)
        {
            Set(8000, "DuelGetLP", p);
            for (int z = 0; z < 18; ++z) Set(0, "DuelGetCardNum", p, z);
        }
        Set(3, "DuelGetTurnNum");
        Set(0, "DuelWhichTurnNow");
        Set(2, "DuelGetCurrentPhase");
        At(3, 0, 902, true);
        Set(71, "DuelGetCardIDByUniqueID2", 902);
        Set(0, "DuelGetThisCardOverlayNum", 0, 3);
        Set(0, "DuelGetCardTurn", 0, 3, 0);
        void Snapshot(int race, int level)
        {
            var basic = new int[14];
            basic[0] = 71;
            basic[6] = race;
            basic[9] = level;
            Traced.Calls[JsonSerializer.Serialize(new object[] { "basic", 0, 3, 0 })] =
                JsonSerializer.SerializeToElement(basic);
            var sample = game.Capture(new Bench(), null, t);
            Require(!JsonSerializer.Serialize(sample.Frame).Contains("localRace"));
        }
        Snapshot(25, 4);
        t.Event("ChainEnd", 0, 3, 902 << 16 | 1, null);
        Snapshot(18, 8);
        Snapshot(18, 8);
        Require(Tail(t).GetProperty("level_changes").GetRawText() == "[[0,0,3,1,71,4,8]]");
        Require(Tail(t).GetProperty("race_changes").GetRawText() == "[[0,0,3,1,71,25,18]]");
        t.Heard(1);
        Require(!Tail(t).TryGetProperty("race_changes", out _));
        t.Event("ChainEnd", 0, 3, 902 << 16 | 1, null);
        At(3, 0, 904, true);
        Set(71, "DuelGetCardIDByUniqueID2", 904);
        Snapshot(1, 4);
        Require(!Tail(t).TryGetProperty("race_changes", out _));
        Require(!Tail(t).TryGetProperty("level_changes", out _));
        Require(Traced.Missed.Count == 0);
        Traced.Room = room;
        Traced.Me = seat;
        Traced.Calls.Clear();
    }

    sealed class DisplayedHand
    {
        public DisplayedHand duelHUD => this;
        public DisplayedHand cardSelectionList => this;
        public string currentViewType => "CardUpdate";
        public int currentActType { get; set; } = 8;
        public bool inputAvailable => true;
        public bool isInputViewType => false;
        public bool IsActive { get; set; } = true;
    }

    static void OpenHand()
    {
        // Leave the local hand flag unavailable. Online input needs
        // the observed reveal and the same public, currently legal UID.
        var previous = Traced.Room;
        var seat = Traced.Me;
        Traced.Room = true;
        Traced.Me = 0;
        Traced.Calls.Clear();
        Traced.Missed.Clear();
        Traced.Done.Clear();
        var game = new Game(typeof(Traced)) { DesktopMode = "room" };
        var prompt = new Game.Prompt("WaitInput", 8, 6, 0);
        var ui = new Bench();
        ui.Show(prompt);
        var row = new Game.Choice("target", new[] { 1, 13, 2, 12 }, 310);
        var order = new Exchange.Command(7, "WaitInput", 8, 6, 0, row, 73);
        for (int p = 0; p < 2; ++p)
        {
            Set(8000, "DuelGetLP", p);
            for (int z = 0; z < 18; ++z)
            {
                Set(p == 1 && z == 13 ? 3 : 0, "DuelGetCardNum", p, z);
                if (z < 13) Set(0, "DuelComGetCommandMask", p, z, 0);
            }
        }
        Set(2, "DuelGetTurnNum");
        Set(0, "DuelWhichTurnNow");
        Set(2, "DuelGetCurrentPhase");
        Game.Choice? Match(Exchange.Command command)
        {
            var sample = game.CaptureOrder(ui, prompt, command);
            return sample is { Ready: true } ? Exchange.Match(command, prompt, sample.Frame) : null;
        }
        Require(Match(order) == null);
        game.ObserveHand("HandOpen", 1, 1, 0, 0);
        Require(Match(order with { hand_uid = 0 }) == null);
        ui.currentViewType = "CardUpdate";
        Require(game.CaptureOrder(ui, prompt, order with { b = 12 }) == null);
        Require(game.CaptureOrder(ui, prompt, order with { c = 5 }) == null);
        Require(game.CaptureOrder(ui, prompt, order with { row = row with { args = new[] { 1, 16, 2, 12 } } }) == null);
        Require(game.CaptureOrder(ui, prompt, order with { row = row with { args = new[] { 0, 13, 2, 12 } } }) == null);
        ui.Show(prompt);
        Set(77, "DuelGetCardUniqueID", 1, 13, 2);
        Require(Match(order) == null);
        Set(73, "DuelGetCardUniqueID", 1, 13, 2);
        Set(0, "DuelComGetCommandMask", 1, 13, 2);
        Require(Match(order) == null);
        Set(1 << 12, "DuelComGetCommandMask", 1, 13, 2);
        Set(310, "DuelGetCardIDByUniqueID2", 73);
        var panel = new DisplayedHand();
        var visible = game.CaptureOrder(panel, prompt, order);
        Require(visible is { Ready: true } && Exchange.Match(order, prompt, visible.Frame) != null);
        panel.IsActive = false;
        Require(game.CaptureOrder(panel, prompt, order) is { Ready: false });
        panel.IsActive = true;
        panel.currentActType = 9;
        Require(game.CaptureOrder(panel, prompt, order) is { Ready: false });
        Require(Match(order with { row = row with { card_id = 311 } }) == null);
        var allowed = Match(order);
        Require(allowed?.args.SequenceEqual(row.args) == true && allowed.card_id == row.card_id);
        Set(75, "DuelGetCardUniqueID", 1, 13, 2);
        Require(!game.CurrentHandOrder(order, prompt) && Match(order) == null);
        Set(73, "DuelGetCardUniqueID", 1, 13, 2);
        Set(0, "DuelComGetCommandMask", 1, 13, 2);
        Require(!game.CurrentHandOrder(order, prompt));
        Set(1 << 12, "DuelComGetCommandMask", 1, 13, 2);
        Require(game.CurrentHandOrder(order, prompt));
        Require(Traced.Done.Count == 0);
        game.Submit(allowed!, ui, "WaitInput", 8);
        Require(Traced.Done.Count == 1 && Traced.Done[0].Skip(1).SequenceEqual(row.args.Cast<object>()));
        foreach (string change in new[] { "ChainEnd", "HandOpen", "HandShuffle", "CardMove", "TurnChange" })
        {
            game.ObserveHand("HandOpen", 1, 1, 0, 0);
            game.ObserveHand(change, 1, change == "CardMove" ? 27 : 0, 0, 0);
            Require(Match(order) == null);
        }
        Require(Traced.Missed.Count == 0);
        Traced.Done.Clear();
        Traced.Calls.Clear();
        Traced.Room = previous;
        Traced.Me = seat;
    }

    sealed class ConfirmPanel
    {
        public enum Result { Right = 4, Left = 9 }
        public bool isShowing { get; set; } = true;
        public List<Result> Answers = new();
        void OnDecide(Result result)
        {
            Answers.Add(result);
            isShowing = false;
        }
    }

    static void BinaryConfirmation()
    {
        var worker = new { currentViewType = "RunDialog", confirmDialog = new {
            isShowing = true, textMessage = new { text="Continue <i>with</i>  the effect?" },
            textLeftButton = new { text="No" }, textRightButton = new { text="Yes" } } };
        var proof = Game.ReadConfirmation(worker)!;
        string? message = proof.Message;
        Require(message == "Continue with the effect?");
        Require(Game.ReadConfirmation(new { currentViewType = "RunDialog", confirmDialog = new { isShowing=false } }) == null);
        var board = new Game.Board(0,1,0,2,new[] {8000,8000},new[] {new int[18],new int[18]},
            new() {new Game.Card(0,16,5,true,71)});
        var rows = new List<Game.Choice> {new("dialog",new[] {1},0,1),new("dialog",new[] {0},0,1)};
        var frame = new Game.Frame(board,"RunDialog",3,rows);
        var prompt = new Game.Prompt("RunDialog",3,1,52);
        var question = new Exchange.Command(4,"RunDialog",3,1,52,rows[0],question:message);
        var binding = new Exchange.ConfirmationBinding();
        Require(binding.Same(question, null));
        Require(binding.Same(question, prompt with { C=51 }));
        Require(binding.Same(question, prompt));
        Require(binding.Same(question, prompt));
        var replacement = prompt with { };
        Require(!binding.Same(question, replacement));
        Require(!binding.Same(question, null));
        Require(binding.Same(question with {seq=5}, replacement));
        Require(!binding.Same(question, prompt));
        Require(Exchange.Match(question,prompt,frame,message) == rows[0]);
        Require(Exchange.Match(question,prompt,frame,"Another question") == null);
        Require(Exchange.Match(question with { question=null },prompt,frame,message) == null);
        Require(Exchange.Match(question,prompt,frame with { choices=new() {rows[0] with {card_id=71},rows[1]} },message) == null);
        var panel = new ConfirmPanel();
        var current = proof with { Panel = panel };
        var game = new Game(typeof(Traced)) { DesktopMode = "room" };
        bool previous = Traced.Room;
        Traced.Room = true;
        int sent = Traced.Done.Count;
        void Reject(Game.Choice row)
        {
            try { game.DecideConfirmation(current, row); }
            catch (InvalidOperationException) { return; }
            throw new InvalidDataException("Unexpected confirmation");
        }
        Reject(rows[0] with { args = new[] {2} });
        Reject(rows[0] with { value = 1 });
        game.DecideConfirmation(current, rows[1]);
        Reject(rows[0]);
        panel.isShowing = true;
        game.DecideConfirmation(current, rows[0]);
        Require(panel.Answers.SequenceEqual(new[] {ConfirmPanel.Result.Left, ConfirmPanel.Result.Right}));
        Require(Traced.Done.Count == sent && !panel.isShowing);
        Traced.Room = previous;
        Require(Game.StillAsking(worker,proof,prompt,prompt));
        Require(!Game.StillAsking(worker,proof,prompt,prompt with { C=53 }));
        Require(!Game.StillAsking(worker,proof,prompt,prompt with { }));
        Require(!Game.StillAsking(worker,proof with { Panel=new object() },prompt,prompt));
        Require(!Game.StillAsking(worker,proof with { Left=new object() },prompt,prompt));
        Require(!Game.StillAsking(new { currentViewType="WaitInput",worker.confirmDialog },proof,prompt,prompt));
        foreach (var answer in rows)
        {
            var order = new Exchange.Command(12,"RunDialog",3,1,52,answer with { card_id=71 },question:message);
            Require(Exchange.Match(order,prompt,frame,message) == answer);
            Require(Exchange.Match(order,prompt,frame,null) == null);
            Require(Exchange.Match(order,prompt,frame,"A different question") == null);
            Require(Exchange.Match(order,prompt with { C=54 },frame,message) == null);
            Require(Exchange.Match(order with { question=null },prompt,frame) == null);
            Require(Exchange.Match(order,prompt,frame with { choices=new() {rows[0],rows[0]} },message) == null);
            Require(Exchange.Match(order,prompt,frame with { choices=new() {rows[0] with {card_id=77},rows[1]} },message) == null);
            Require(Exchange.Match(order,prompt,frame with { board=board with {cards=new()} },message) == null);
        }
    }

    static void ExternalDeclarations()
    {
        var game = new Game(typeof(Traced));
        foreach (int first in new[] { 210, 321 })
        {
            var menus = new Dictionary<string,object>();
            foreach (var (id,kind) in new[] { (140,"card"), (141,"main"), (143,"monster"), (147,"normal") })
                menus[id.ToString()] = new { kind, ids = new[] { first, first+1 } };
            var bytes = JsonSerializer.SerializeToUtf8Bytes(new { schema="duelframe.declarations/1", menus });
            var digest = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)).ToLowerInvariant();
            game.LoadDeclarations(bytes,digest);
            var rows = new List<Game.Choice>();
            Require(game.NameOptions(140,rows) != null && rows.Count==2 && rows[0].card_id==first);
            bytes[0] ^= 1;
            try { game.LoadDeclarations(bytes,digest); Require(false); }
            catch (InvalidDataException) { }
        }
    }

    internal static void Run()
    {
        int pid = Environment.ProcessId;
        string session = Guid.NewGuid().ToString("N");
        var legacy = JsonSerializer.Serialize(new { pid, session, mode = "room", output = "engine" });
        Require(!JsonSerializer.Deserialize<Lease>(legacy)!.Valid(pid));
        var current = new Lease(pid, session, "room", "engine", channel: 2);
        Require(JsonSerializer.Deserialize<Lease>(JsonSerializer.Serialize(current))!.Valid(pid));
        Require(!Exchange.Connected(current));
        Traced.Strict = true;
        Traced.Missed.Clear();
        Traced.Calls.Clear();
        ExternalDeclarations();
        SingleHandDisplay();
        HandDisplayAtSnapshot();
        Piles();
        GravePromotion();
        Receipt();
        LongInterval();
        MissingPosition();
        foreach (string result in new[] { "matching", "seq", "duel", "failure", "missing" }) PendingClose(result);
        BlindGroup();
        Inspections();
        CoinStatus();
        LevelChanges();
        ObservedChanges();
        OpenHand();
        DrawEvents.Run(Require);
        BinaryConfirmation();
        Console.WriteLine($"Passed {checks} public event checks");
    }
}
