namespace MirrorForce.MD;

// Local handles connect the callbacks. Only public log positions and
// movement ordinals are included in a request or terminal observation.
internal sealed partial class Told
{
    readonly record struct Stay(long number, int owner, int zone, int printed);
    readonly Dictionary<int, Stay> stays = new();
    readonly Dictionary<int, (long number, int owner)> backs = new();
    readonly List<long[]> pileRefs = new(), backRefs = new();
    readonly List<object[]> inspections = new();
    int sentInspections;
    internal (int zone, int link, int[] cards, long at)? Display { get; private set; }
    long staySerial;
    internal (long at, int entry)? Departure { get; private set; }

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

    void ObserveDisplay(int owner, int kind)
    {
        Display = DisplayedList(owner, kind);
        // A non-interactive frame may already have drained CardsShown.
        // The shadow still needs the displayed multiset, never its order.
        if (owner != Me && Display is { zone: Extra } seen)
            inspections.Add(new object[] { seen.at, owner, seen.link, seen.cards.ToArray() });
    }

    void AddPublicRows(Dictionary<string, object?> facts, long start, int acceptedDisplays = 0)
    {
        if (pileRefs.Count != 0 && pileRefs[^1][0] >= start)
            facts["pile_refs"] = pileRefs.Where(row => row[0] >= start).ToArray();
        if (backRefs.Count != 0 && backRefs[^1][0] >= start)
            facts["back_refs"] = backRefs.Where(row => row[0] >= start).ToArray();
        if (inspections.Count > acceptedDisplays)
            facts["inspections"] = inspections.Skip(acceptedDisplays).ToArray();
    }

    void AcknowledgePublicRows(long end)
    {
        pileRefs.RemoveAll(row => row[0] < end);
        backRefs.RemoveAll(row => row[0] < end);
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
