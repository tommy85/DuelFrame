namespace MirrorForce.MD;

// Local handles connect the callbacks. Only public log positions and
// movement ordinals are included in a request or terminal observation.
internal sealed partial class Told
{
    readonly record struct Stay(long number, int owner, int zone, int printed);
    readonly Dictionary<int, Stay> stays = new();
    readonly Dictionary<int, (long number, int owner)> backs = new();
    readonly List<long[]> pileRefs = new(), backRefs = new();
    readonly List<long[]> graveMarks = new();
    (int owner, int uid)? graveTop;
    readonly List<long[]> coinMarks = new(), levelChanges = new(), raceChanges = new();
    readonly record struct Marker(long at, int player, int zone, int number, int uid, int card, int fieldUid, int fieldCard);
    readonly record struct FieldState(long at, int player, int zone, int number, int uid, int card, int level, int race);
    Marker? startingCoin, pendingCoin;
    FieldState? pendingField;
    long? fieldSnapshot;
    readonly List<object[]> inspections = new();
    int sentInspections;
    internal (int zone, int link, int[] cards, long at)? Display { get; private set; }
    long staySerial;
    internal (long at, int entry)? Departure { get; private set; }

    // The display callback can precede the board's visible face by one
    // render. Match it inside this game process before publishing a row.
    (long end, int uid, long callback)? pendingHand;
    long handCallback;

    void ObserveHandDisplay(string view, int a, int b, int c)
    {
        handCallback++;
        if (view == "HandOpen")
            pendingHand = a == Me && b == 3 && c > 0 && told.Count == 0
                ? (logAt + log.Count, c, handCallback) : null;
        else if (view is "RunList" or "RunDialog" or "WaitInput" or "HandShuffle"
                 || pendingHand is { } pending && pending.end != logAt + log.Count)
            pendingHand = null;
    }

    void ReadPendingHand(Dictionary<int, Game.Card> now)
    {
        if (pendingHand is not { } pending || pending.end != logAt + log.Count
            || !now.TryGetValue(pending.uid, out var card) || card.player != Me
            || card.locate != Hand || !card.face_up || card.card_id <= 0
            || card.index is < 0 or > 254) return;
        pendingHand = null;
        // A rendered snapshot is not a callback. The lock and its notice
        // deduplicate only when both immediately follow the original open.
        var shown = (Me, Hand, card.index, pending.uid, card.card_id);
        if (handCallback == pending.callback) singleHand = shown;
        if (handCallback == pending.callback + 1 && showing == (Me, Hand, card.index)) handNotice = shown;
        log.Add(new object[] { "CardLockon", Me, card.index << 8 | Hand, 2, card.card_id });
    }

    static bool PublicPile(int zone, int up) =>
        zone == Grave || (zone is Banished or Extra && up != 0);

    int ObservedUid(int p, int z, int i)
    {
        if (z is Grave or Banished or Extra && (i < 0 || i >= game.Number("GetCardNum", p, z))) return 0;
        return Uid(p, z, i);
    }

    void ObservePile(string view, int a, int b, int c, int uid, int mid)
    {
        long at = logAt + log.Count - 1;
        if (view == "CardLockon" && c == 0 && locked.Count != 0)
        {
            int p = a & 1, z = b & 255, i = b >> 8;
            var target = locked[^1];
            if (z is not (Grave or Banished or Extra) || i < 0 || target.uid <= 0
                || target.slot[0] != p || target.slot[1] != z || target.slot[2] != i) return;
            if (stays.TryGetValue(target.uid, out var active) && (active.owner, active.zone) == (p, z)
                && (z == Grave || game.Flag("GetCardFace", p, z, i)))
                pileRefs.Add(new long[] { at, active.number });
            else if (z == Banished && backs.TryGetValue(target.uid, out var back) && back.owner == p
                     && !game.Flag("GetCardFace", p, z, i))
                backRefs.Add(new long[] { at, back.number });
            return;
        }
        if (view == "CardHappen")
        {
            var slot = At(a);
            if (stays.TryGetValue(uid, out var active) && PublicPile(slot.z, slot.up)
                && (active.owner, active.zone, active.printed) == (slot.p, slot.z, mid))
                pileRefs.Add(new long[] { at, active.number });
            return;
        }

        bool moving = view == "CardMove";
        if (!moving && !(view == "CardFlipTurn" && At(a).z == Banished && c != 4)) return;
        var from = At(moving ? b : a);
        var to = At(moving ? c : a);
        if (stays.Remove(uid, out var old) && (old.owner, old.zone) == (from.p, from.z)
            && (moving ? PublicPile(from.z, from.up) && old.printed == mid : from.up == 0))
        {
            pileRefs.Add(new long[] { at, old.number });
            if (moving && pileEntry.TryGetValue(uid, out int entry))
                Departure = (at, entry);
        }
        if (backs.Remove(uid, out var closed) && from.p == closed.owner && from.z == Banished
            && (moving ? from.up == 0 : from.up != 0))
            backRefs.Add(new long[] { at, closed.number });
        if (moving || to.up == 0) pileEntry.Remove(uid);

        if (to.z == Grave || to.z == Banished && to.up != 0)
        {
            // The movement ordinal used by effective names and missed
            // effects counts moves only. Revealing a back begins a
            // new public stay without adding a movement.
            if (moving)
            {
                pileSerial++;
                if (uid > 0) pileEntry[uid] = pileSerial;
            }
            staySerial++;
            if (uid > 0 && mid > 0) stays[uid] = new Stay(staySerial, to.p, to.z, mid);
        }
        else if (uid > 0 && to.z == Banished && to.up == 0)
            backs[uid] = (at + 1, to.p);
        else if (uid > 0 && to.z == Extra && to.up != 0 && mid > 0)
            stays[uid] = new Stay(at + 1, to.p, to.z, mid);
    }

    void ObserveGraveMark(string view, int a, int b, int c)
    {
        // A highlight alone tells us only the resulting slot. Pair it
        // with the preceding promotion of a still-public instance.
        var previous = graveTop;
        graveTop = view == "GraveTop" && b == Grave && a is 0 or 1 ? (a, c) : null;
        if (view != "CardLockon" || c != 1 || (b & 255) != Grave
            || previous is not { } top || top.owner != a || top.uid <= 0 || (top.uid & 1) != a
            || !stays.TryGetValue(top.uid, out var stay) || stay.printed <= 0
            || (stay.owner, stay.zone) != (a, Grave)) return;
        int i = b >> 8;
        if (i >= 0 && i == game.Number("GetCardNum", a, Grave) - 1 && Uid(a, Grave, i) == top.uid
            && game.CardOf(top.uid) == stay.printed)
            graveMarks.Add(new long[] { logAt + log.Count - 1, stay.number });
    }

    (long at, int count, int link)? deckGroup;

    void ObserveDeckReveal()
    {
        long at = logAt + log.Count - told.Count;
        foreach (var row in told)
        {
            if (row[0] is "CardLockon" && (int)row[3] == 2)
            {
                var previous = deckGroup;
                deckGroup = null;
                int slot = (int)row[2], index = slot >> 8;
                if (resolving is int link && (int)row[1] == Me && (slot & 255) == Deck && (int)row[4] > 0
                    && (index == 0 || index is > 0 and < 255 && previous == (at-index,index,link)))
                    deckGroup = (at-index,index+1,link);
            }
            at++;
        }
    }

    internal (long at, int count, int link)? OfferedGroup()
    {
        // This seat offered the public group. Do not query the other
        // participant's menu, or record any private selection index.
        if (resolving is not int number || number < 1 || number > chain.Count
            || chain[number-1].number != number || chain[number-1].state != 1
            || chain[number-1].player != Me) return null;
        var seen = deckGroup;
        deckGroup = null;
        if (seen is not { } group || group.link != number || group.count < 2
            || group.at + group.count != logAt + log.Count) return null;
        return group;
    }

    void ObserveDisplay(int owner, int kind)
    {
        Display = DisplayedList(owner, kind);
        // A non-interactive frame may already have drained CardsShown.
        // The shadow still needs the displayed multiset, never its order.
        if (owner != Me && Display is { zone: Extra } seen)
            inspections.Add(new object[] { seen.at, owner, seen.link, seen.cards.ToArray() });
    }

    static Game.Card? VisibleMonster(Dictionary<int, Game.Card> cards, int uid, int p, int z, int mid) =>
        cards.TryGetValue(uid, out var x) && x.face_up && x.card_id == mid && x.index == 0
        && x.player == p && x.locate == z ? x : null;

    static int Level(Game.Card x) => x.rank is null or 0 && x.level is > 0 and <= 255 ? x.level.Value : 0;

    void ReadPendingField(Dictionary<int, Game.Card> now)
    {
        fieldSnapshot = logAt + log.Count;
        var previous = pendingField;
        pendingField = null;
        if (previous is not { } old || old.at < logAt || old.at >= fieldSnapshot.Value
            || VisibleMonster(now, old.uid, old.player, old.zone, old.card) is not { } current
            || log.Skip((int)(old.at - logAt + 1)).Any(row => row[0] is not ("HandShuffle" or "DeckShuffle"))) return;
        int level = Level(current);
        if (old.level != 0 && level != 0 && level != old.level)
            levelChanges.Add(new long[] { old.at, old.player, old.zone, old.number, old.card, old.level, level });
        if (old.race is >= 1 and <= 25 && current.localRace is >= 1 and <= 25 && old.race != current.localRace)
            raceChanges.Add(new long[] { old.at, old.player, old.zone, old.number, old.card, old.race, current.localRace });
    }

    bool SameFace(int p, int z, int uid, int card)
    {
        int count = game.Number("GetCardNum", p, z);
        return count > 0 && (z != 12 || count == 1) && uid > 0 && card > 0
            && Uid(p, z, 0) == uid && game.Flag("GetCardFace", p, z, 0) && game.CardOf(uid) == card;
    }

    (int flags, int param)? CoinStatus(Marker m, bool initial = false)
    {
        if (m.uid == m.fieldUid || !SameFace(m.player, m.zone, m.uid, m.card)
            || !SameFace(m.player, 12, m.fieldUid, m.fieldCard)) return null;
        try
        {
            int flags = game.Number("GetThisCardEffectFlags", m.player, m.zone) & 255;
            if (initial && flags != 0) return null;
            return (flags, game.Number("GetThisCardParameter", m.player, m.zone));
        }
        catch (MissingMethodException)
        {
            // Older managed clients may not expose these two fields.
            // No status evidence is emitted for such a client.
            return null;
        }
    }

    void ReadPendingCoin()
    {
        if (pendingCoin is not { } m) return;
        if (m.at != logAt + log.Count - 1 || CoinStatus(m) is not { } state)
        {
            pendingCoin = null;
            return;
        }
        if (state is (1, 2) or (2, 1))
        {
            coinMarks.Add(new long[] { m.at, m.player, m.zone, m.number, m.card, state.flags, state.param });
            pendingCoin = null;
        }
    }

    void ObserveStatus(string view, int a, int b, int c, int uid, int mid)
    {
        if (view is not ("DeckShuffle" or "HandShuffle")) pendingField = null;
        int p = 1 - Me;
        long at = logAt + log.Count - 1;
        if (view == "CardHappen")
        {
            startingCoin = null;
            if (log.Count < 2 || a != (p | 12 << 1) || mid == 0 || mid != b || c >> 16 != 0
                || resolving is not int k || k < 1 || k > chain.Count) return;
            Link active = chain[k - 1];
            if (active.state != 1 || active.player != p || active.number != k || active.zone is < 0 or >= 7
                || !log[^2].SequenceEqual(new object[] { "ChainStep", p * 257, active.zone, 0, active.card })) return;
            var marker = new Marker(at + 1, p, active.zone, k, active.uid, active.card, uid, mid);
            if (CoinStatus(marker, initial: true) is (0, 0)) startingCoin = marker;
        }
        else if (view == "ChainEnd")
        {
            var before = startingCoin;
            startingCoin = null;
            int number = c & 0xffff;
            if (uid <= 0 || mid <= 0 || a != p * 257 || b is < 0 or >= 7 || number == 0) return;
            if (fieldSnapshot == at && VisibleMonster(visible, uid, p, b, mid) is { } card)
                pendingField = new FieldState(at, p, b, number, uid, mid, Level(card), card.localRace);
            // A real toss or dice roll is reported between log entries.
            // Either gap in this triple disqualifies a replacement.
            if (before is { } m && m.at == at && m.zone == b && m.number == number && m.uid == uid && m.card == mid
                && (rolls.Count == 0 || (long)rolls[^1][0] < at - 1))
            {
                pendingCoin = m;
                ReadPendingCoin();
            }
        }
    }

    void AddPublicRows(Dictionary<string, object?> facts, long start, int acceptedDisplays = 0)
    {
        if (pileRefs.Count != 0 && pileRefs[^1][0] >= start)
            facts["pile_refs"] = pileRefs.Where(row => row[0] >= start).ToArray();
        if (backRefs.Count != 0 && backRefs[^1][0] >= start)
            facts["back_refs"] = backRefs.Where(row => row[0] >= start).ToArray();
        if (graveMarks.Count != 0 && graveMarks[^1][0] >= start)
            facts["grave_marks"] = graveMarks.Where(row => row[0] >= start).ToArray();
        if (inspections.Count > acceptedDisplays)
            facts["inspections"] = inspections.Skip(acceptedDisplays).ToArray();
        // A coin mark needs ChainStep, CardHappen and ChainEnd in the same
        // interval. A delayed receipt can split them after observation.
        if (coinMarks.Count != 0 && coinMarks[^1][0] - 2 >= start)
            facts["coin_marks"] = coinMarks.Where(row => row[0] - 2 >= start).ToArray();
        if (levelChanges.Count != 0 && levelChanges[^1][0] >= start)
            facts["level_changes"] = levelChanges.Where(row => row[0] >= start).ToArray();
        if (raceChanges.Count != 0 && raceChanges[^1][0] >= start)
            facts["race_changes"] = raceChanges.Where(row => row[0] >= start).ToArray();
    }

    void AcknowledgePublicRows(long end)
    {
        pileRefs.RemoveAll(row => row[0] < end);
        backRefs.RemoveAll(row => row[0] < end);
        graveMarks.RemoveAll(row => row[0] < end);
        levelChanges.RemoveAll(row => row[0] < end);
        raceChanges.RemoveAll(row => row[0] < end);
        coinMarks.RemoveAll(row => row[0] - 2 < end);
        if (pendingField?.at < end) pendingField = null;
        if (pendingCoin?.at - 2 < end) pendingCoin = null;
        if (startingCoin?.at - 2 < end) startingCoin = null;
        // A display occurs between log rows. Two consecutive displays
        // can have the same log offset on opposite sides of a receipt.
        if (end >= logAt && sentInspections != 0)
        {
            inspections.RemoveRange(0, sentInspections);
            sentInspections = 0;
        }
    }

    // The final packet can include callbacks after the last input.
    // Never read the HUD again while flushing the detached bridge.
    internal object Tail(long? acknowledged = null, bool unconfirmed = false)
    {
        long start = acknowledged ?? logAt;
        if (start < logAt || start > logAt + log.Count)
            throw new InvalidOperationException("Invalid desktop receipt boundary");
        var tail = new Dictionary<string, object?>
        {
            ["log_at"] = start, ["log"] = log.Skip((int)(start - logAt)).ToArray(),
            ["throws"] = rolls.Skip(acknowledged.HasValue ? sentRolls : 0).ToArray(),
            ["battle_steps"] = battleSteps.Where(mark => mark[0] >= start).ToArray(),
            ["lost"] = Lost + (unconfirmed ? 1 : 0)
        };
        AddPublicRows(tail, start, acknowledged.HasValue ? sentInspections : 0);
        return tail;
    }
}
