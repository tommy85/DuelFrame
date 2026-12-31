using System.Collections;

namespace MirrorForce.MD;

// What a seat is told beyond its frame: the port of Public and Seat of tools/mf_runtime_md_engine.py, the offline
// driver the conversion to the unified view (duelframe/md/view.py, request.py) was written against. A request
// that asks the seat carries it as "facts": what the engine's public calls say of cards the seat can see, the chain
// with its targets, and "log", what happened since the seat was last asked, with a card's number only where the seat
// was shown the card. It also keeps the order of the questions: whether to activate before which effect or line, and
// the zone of a monster before its position (Open, Answer). solo-tests replays the driver's recorded duels through
// this code and compares what is sent, request for request.
internal sealed partial class Told : IMenuTrace
{
    // What "facts" hold, and the order of the questions (the driver's FACTS).
#if DUELFRAME_DESKTOP
    internal const int Version = 9;
    readonly List<object[]> rolls = new();
    readonly List<long[]> battleSteps = new();
    int sentRolls;
#else
    internal const int Version = 8;
#endif
    const int Hand = 13, Extra = 14, Deck = 15, Grave = 16, Banished = 17;
    const int Counters = 80, InsCard = 5, Disable = 7, Chosen = 264, UnusedText = 428, MaxLog = 8192;
    const uint Target = 1u << 12;

    // The views of the log and where each holds a card's unique id: an argument, its low ('l') or its high ('h') half.
    // The id is the engine's own and goes out as 0, with the card's number beside it where the seat knows it.
    static readonly Dictionary<string, (int at, char half)?> Logged = new()
    {
        ["DuelStart"] = null, ["DuelEnd"] = null, ["TurnChange"] = null, ["PhaseChange"] = null, ["CardMove"] = (0, 'l'),
        ["CardFlipTurn"] = null, ["CardSet"] = null, ["RunSummon"] = (1, ' '), ["RunSpSummon"] = (1, ' '),
        ["CutinSuccess"] = (1, ' '), ["CardHappen"] = (2, 'l'), ["ChainSet"] = (2, 'h'), ["ChainRun"] = (2, 'h'),
        ["ChainEnd"] = (2, 'h'), ["CardLockon"] = null, ["CardEquip"] = (2, ' '),
        ["BattleAttack"] = null, ["BattleRun"] = null, ["LifeDamage"] = null, ["LifeSet"] = null,
#if DUELFRAME_DESKTOP
        ["MonstShuffle"] = null, ["CardSwap"] = null, ["ManaSet"] = null,
#else
        ["ManaSet"] = (2, ' '),
#endif
        ["DeckShuffle"] = null, ["HandShuffle"] = null
    };
    static readonly HashSet<string> Named = new() { "CutinSuccess", "CardHappen", "ChainSet", "ChainRun", "ChainEnd" };
    // The kinds of RunDialog that ask nothing: the client shows them and goes on (the driver's NOTICES).
    internal static readonly HashSet<int> Notices = new() { 0, 1, 5, 14, 15, 16, 17, 18, 19 };

    sealed record Lock(int[] slot, int uid);
    sealed record Act(int turn, int player, int zone, int card, int effect, int uid);
    sealed class Link
    {
        public int player, zone, uid, number, card, effect, state;
        public List<Lock> targets = new();
    }

    readonly Game game;
    internal const int AutoSelect = 139;
    internal readonly int Me;

    // What both players are told as the duel runs.
    List<Link> chain = new();
    List<Lock> locked = new();
    readonly List<Act> happened = new();
    Dictionary<string, object?>? said;
    int[]? notice;
    int? resolving;
    Act? activating;
    (int p, int z, int at)? showing;
    (int p, int z, int at, int uid, int mid)? singleHand, handNotice;
    int? put;  // the place where the row of the log before this one put a card or turned it up
    List<object[]> told = new();  // the rows of the log that an event tells both seats
    readonly List<(int equip, int host)> equips = new();  // the card an equip is on, by unique id
    // By pile and player, the cards shown there until it changes: unique id -> its number among them.
    readonly Dictionary<int, Dictionary<int, int>[]> shown = new()
    {
        [Deck] = new[] { new Dictionary<int, int>(), new Dictionary<int, int>() },
        [Extra] = new[] { new Dictionary<int, int>(), new Dictionary<int, int>() }
    };

    // What this seat was shown.
    readonly List<object[]> log = new();
    long logAt;
    readonly HashSet<int> met = new();  // cards it has seen or a list has named to it since its last free choice
    Dictionary<int, Game.Card> visible = new();
    Dictionary<int, int> under = new();
    (int uid, Game.Choice row)? placed;  // the card a zone was chosen for before Master Duel asked for it, and the row

    // Each deck's size: cards have the unique ids 2, 4 ... and 3, 5 ...; the ones after these are Tokens'.
    internal int[]? Dealt;
    internal int Commanded;  // the unique id of the card the seat has just commanded to activate
    public uint Zones { get; private set; }  // the zones offered for a monster whose position Master Duel asks for, while they are asked
    internal Game.Prompt? Asked;  // what the seat is asked: the client's prompt, or the question before it (Real set)
    internal int Lost;  // events that could not be read: the facts are not whole

    internal Told(Game game, int me)
    {
        this.game = game;
        Me = me;
    }

    static (int p, int z, int i, int up) At(int v) => (v & 1, v >> 1 & 31, v >> 6 & 255, v >> 14 & 1);
    static bool Pile(int z) => z is Grave or Extra;
    int Uid(int p, int z, int i) => game.Number("GetCardUniqueID", p, z, i);
    int[]? Where(int uid) => visible.TryGetValue(uid, out var c) ? new[] { c.player, c.locate, c.index } : null;

    // An event of the duel, in the order the client shows them. asked: the prompt, when it asks this seat.
    internal void Event(string view, int a, int b, int c, Game.Prompt? asked)
    {
#if DUELFRAME_DESKTOP
        Departure = null;
        Display = null;
        ReadPendingCoin();
#endif
        Tell(view, a, b, c);
        Hear(view, a, b, c);
        log.AddRange(told);
#if DUELFRAME_DESKTOP
        ObserveDeckReveal();
        if (view is "RunCoin" or "RunDice") rolls.Add(new object[] { logAt + log.Count, view, c });
        if (view == "CardHappen" && game.Number("GetCurrentPhase") == 3)
        {
            int step = game.Number("GetCurrentStep");
            int damage = step == 3 ? game.Number("GetCurrentDmgStep") : 0;
            if (step != 0 && (step != 3 || damage != 0)) battleSteps.Add(new long[] { logAt + log.Count, step, damage });
        }
#endif
        if (Logged.ContainsKey(view) && !(view == "CardLockon" && c == 2)) Note(view, a, b, c);
#if DUELFRAME_DESKTOP
        ObserveGraveMark(view, a, b, c);
        if (view == "RunList" && b is 1 or 5) ObserveDisplay(a, b);
#endif
        // 0.1.18: a list of copies of one card (ListType AutoSelect, 139) is answered by the client itself
        // (EffectTaskRunList.RunList sends the index) and asks nobody. The seat is told that a choice of the
        // effect's was made, so that the hints of the effect's later choices are counted from the right one.
        if (view == "RunList" && b == AutoSelect && asked != null) log.Add(new object[] { view, a, b, 0, 0 });
#if DUELFRAME_DESKTOP
        ObserveHandDisplay(view, a, b, c);
#endif
#if !DUELFRAME_DESKTOP
        if (log.Count > MaxLog)
        {
            Lost += log.Count - MaxLog;
            logAt += log.Count - MaxLog;
            log.RemoveRange(0, log.Count - MaxLog);
        }
#endif
        if (view == "CardHappen") Commanded = 0;
        if (asked != null) Asked = asked;
    }

    // The rows both seats' logs get: each card a player shows (CardLockon, 2) with its place; a choice made as an
    // effect is activated or resolves (RunDialog: the player, the kind of thing chosen, it); a link that takes effect
    // (ChainStep), and each open link whose card has its effects negated (CardDisable).
    void Tell(string view, int a, int b, int c)
    {
        var showed = showing;
        told = new();
        showing = view == "CardLockon" && c == 2 ? (a & 1, b & 255, b >> 8) : null;
        var notice = handNotice;
        handNotice = singleHand is { } open && showing == (open.p, open.z, open.at) ? open : null;
        singleHand = null;
        void Shown(int p, int z, int i, int uid) =>
            told.Add(new object[] { "CardLockon", p, i << 8 | z, 2, game.CardOf(uid) });
        if (view == "RunDialog" && a == 2 && showed is var (sp, sz, sat))
        {
            // The notice names the card: in a deck its place is not its index.
            int uid = c & 0xffff, n = sz >= Hand ? game.Number("GetCardNum", sp, sz) : 0;
            if (shown.TryGetValue(sz, out var piles))
            {
                // Each card is put on top as it is shown: its number among those shown stands for its place.
                if (!piles[sp].TryGetValue(uid, out sat)) piles[sp][uid] = sat = piles[sp].Count;
                n = 0;
            }
            int at = sat;
            bool located = false;
            for (int i = 0; i < n; i++)
                if (Uid(sp, sz, i) == uid) { at = i; located = true; break; }
            if (located && notice.HasValue && b == 590 && c >> 16 == sp
                    && notice.Value == (sp, sz, at, uid, game.CardOf(uid))) return;
            Shown(sp, sz, at, uid);
        }
        else if (view == "HandOpen" && b == 3)
        {
            // A single card is shown without a separate confirmation dialog.
            // Match the local handle to an explicitly open, face-up slot first.
            if (a is 0 or 1 && c > 0)
            {
                int index = -1, count = game.Number("GetCardNum", a, Hand);
                for (int i = 0; i < count; i++)
                {
                    if (!game.HandOpen(a, i) || (game.Number("GetCardFace", a, Hand, i) & 255) == 0
                            || Uid(a, Hand, i) != c) continue;
                    if (index >= 0) return;
                    index = i;
                }
                if (index < 0) return;
                int card = game.CardOf(c);
                if (card > 0)
                {
                    singleHand = (a, Hand, index, c, card);
                    told.Add(new object[] { "CardLockon", a, index << 8 | Hand, 2, card });
                }
            }
        }
        else if (view == "HandOpen" && b > 0 && c == 0)  // a whole hand
        {
            int n = game.Number("GetCardNum", a & 1, Hand);
            for (int i = 0; i < n; i++) Shown(a & 1, Hand, i, Uid(a & 1, Hand, i));
        }
        else if (view == "RunDialog" && a == 1)
        {
            // A text (a card's line: its number << 16 | the card's), a card, Type, Attribute, number.
            var mix = game.Mix(b);
            if (mix.Any(m => m[0] == 1 && m[1] == Chosen))
                foreach (var m in mix)
                    if (m[0] is >= 4 and <= 8)
                        told.Add(m[0] == InsCard ? new object[] { view, c, m[0], 0, m[1] } : new object[] { view, c, m[0], m[1], 0 });
        }
        else if (view == "CardMove")
        {
            foreach (int v in new[] { b, c })
                if (shown.TryGetValue(v >> 1 & 31, out var piles)) piles[v & 1].Clear();
        }
        else if (view == "DeckShuffle") shown[Deck][a & 1].Clear();
        else if (view == "ChainStep") told.Add(new object[] { view, a, b, 0, c });
        else if (view == "CardDisable")
            foreach (var x in chain)
                if (x.uid == c && x.state != 2) told.Add(new object[] { view, 0, 0, x.number, x.card });
    }

    void Hear(string view, int a, int b, int c)
    {
        int? before = put;
        if (Logged.ContainsKey(view))
            put = view == "CardMove" ? c : view == "CardFlipTurn" && b == 1 ? a : null;
        int zone = a >> 1 & 31;
        if (view == "DuelStart" && Dealt == null)
            Dealt = new[] { 0, 1 }.Select(p => Enumerable.Range(0, 18).Sum(z => game.Number("GetCardNum", p, z))).ToArray();
        if (view == "CardHappen")
        {
            var act = new Act(game.Number("GetTurnNum"), a & 1, zone, b, c >> 16, c & 0xffff);
            happened.Add(act);
            locked = new();
            said = null;
            notice = null;
            // Until its link is set. Without an effect's number it is a spell or trap card's own activation only right
            // after the card came to its place or was turned up there; else a lasting effect applies, which activates
            // nothing.
            if (c >> 16 != 0 || (zone >= 7 && zone < Hand && before == a)) activating = act;
        }
        else if (view == "CardEquip")
        {
            int equip = Uid(a & 255, a >> 8, 0), host = Uid(b & 255, b >> 8, 0);
            int k = equips.FindIndex(x => x.equip == equip);
            if (k < 0) equips.Add((equip, host));
            else equips[k] = (equip, host);
        }
        else if (view == "CardMove")
        {
            // Of the field: monsters, spells and traps.
            static int? Half(int v) => (v >> 1 & 31) < Hand ? (v >> 1 & 31) / 7 : null;
            if (Half(b) == null || Half(b) != Half(c))
                equips.RemoveAll(x => x.equip == (a & 0xffff) || x.host == (a & 0xffff));
        }
        else if (view == "WaitInput" && a is >= 1 and <= 6) activating = null;
        else if (view == "CardLockon" && c == 0)
        {
            var slot = new[] { a & 1, b & 255, b >> 8 };
#if DUELFRAME_DESKTOP
            locked.Add(new Lock(slot, ObservedUid(slot[0], slot[1], slot[2])));
#else
            locked.Add(new Lock(slot, Uid(slot[0], slot[1], slot[2])));
#endif
        }
        else if (view == "ChainSet")
        {
            int uid = c >> 16;
            activating = null;
            var last = happened.LastOrDefault(h => h.uid == uid);
            chain.Add(new Link
            {
                player = a & 1, zone = b, uid = uid, number = c & 0xffff, card = game.CardOf(uid),
                effect = last?.effect ?? 0, targets = locked
            });
            locked = new();
        }
        else if (view is "ChainRun" or "ChainEnd")  // a resolved link stays until the first one has resolved
        {
            int number = c & 0xffff;
            bool done = view == "ChainEnd";
            resolving = done ? null : number;
            foreach (var x in chain)
                if (x.number == number) x.state = done ? 2 : 1;
            if (done && number == 1) chain = new();
        }
        else if (view == "RunDialog" && a is 0 or 1)
        {
            said = new() { ["text"] = b, ["mix"] = game.Mix(b) };
            notice = null;
        }
        else if (view == "RunDialog" && a is 16 or 17)
        {
            said = null;
            notice = new[] { a, b, c };
        }
        else if (view is "TurnChange" or "PhaseChange")
        {
            chain = new();
            locked = new();
            resolving = null;
            activating = null;
        }
    }

    // A row of the log: the view, its arguments and the card, 0 for one this seat has not been shown.
    void Note(string view, int a, int b, int c)
    {
        var args = new[] { a, b, c };
        int uid = 0;
        bool Own(int v) => At(v).p == Me && At(v).z != Deck;  // its own face-down banished cards too
        static bool Seen(int v) => At(v).z == Grave || (At(v).z is not (Hand or Deck or Extra) && At(v).up == 1);
        if (Logged[view] is var (k, half))
        {
            uid = half == 'l' ? args[k] & 0xffff : half == 'h' ? args[k] >> 16 : args[k];
            args[k] = half == 'l' ? args[k] & ~0xffff : half == 'h' ? args[k] & 0xffff : 0;
        }
        bool known;
        if (view == "CardMove")
        {
            known = Own(b) || Own(c) || Seen(b) || Seen(c);
            // Not where in a pile it cannot look into.
            int Blind(int v) => At(v).z == Deck || (At(v).z == Extra && At(v).p != Me && At(v).up == 0) ? v & ~(255 << 6) : v;
            args[1] = Blind(b);
            args[2] = Blind(c);
            if (At(c).z <= Banished && !(Own(c) || Seen(c))) met.Remove(uid);
            // Face-up there, or turned up to be shown.
            known = known || (At(b).z == Extra && At(b).up == 1) || (At(c).z == Extra && At(c).up == 1);
        }
        else if (view == "CardFlipTurn")
        {
            known = Own(a) || Seen(a);
#if DUELFRAME_DESKTOP
            uid = ObservedUid(At(a).p, At(a).z, At(a).i);
#else
            uid = Uid(At(a).p, At(a).z, At(a).i);
#endif
            if (!known) met.Remove(uid);
        }
        else if (view is "RunSummon" or "RunSpSummon") known = Own(a) || Seen(a);
#if DUELFRAME_DESKTOP
        else if (view == "CutinSuccess")
        {
            // The presentation of a successful Set carries a local UID.
            // It does not disclose the identity of a face-down opponent.
            bool found = known = visible.ContainsKey(uid);
            for (int p = 0; p < 2 && !found; p++)
                for (int z = 0; z < 7; z++)
                    if (game.Number("GetCardNum", p, z) != 0 && Uid(p, z, 0) == uid)
                    {
                        found = true;
                        known = p == Me || game.Flag("GetCardFace", p, z, 0);
                        break;
                    }
        }
        else if (view == "CardEquip") known = true;
#endif
        else known = Named.Contains(view) || visible.ContainsKey(uid);
        int mid = known && uid != 0 ? game.CardOf(uid) : 0;
        log.Add(new object[] { view, args[0], args[1], args[2], mid });
#if DUELFRAME_DESKTOP
        ObservePile(view, a, b, c, uid, mid);
        ObserveStatus(view, a, b, c, uid, mid);
#endif
    }

    // The cards of the board just read: what the seat sees now.
    public void Seen(Dictionary<int, Game.Card> visible, Dictionary<int, int> under)
    {
#if DUELFRAME_DESKTOP
        ReadPendingCoin();
        ReadPendingField(visible);
        ReadPendingHand(visible);
#endif
        this.visible = visible;
        this.under = under;
        if (Asked is { Name: "WaitInput", A: >= 1 and <= 6 }) met.Clear();
        met.UnionWith(visible.Keys);
        met.UnionWith(under.Keys);
    }

    // A card a list has named to the seat.
    public void Met(int uid) => met.Add(uid);

    // The number of a card the seat places, only where it can tell: it sees the card, saw it or had it named in this
    // choice, or it is a Token, which the effect that makes it names.
    int NamedCard(int uid) =>
        met.Contains(uid) || (Dealt != null && uid > 0 && uid >> 1 > Dealt[uid & 1]) ? game.CardOf(uid) : 0;

    // The order of the questions ------------------------------------------------------------------------------------

    // The item "Do not activate effect" of an open choice of which effect, or which line of one: null without it.
    // It is there until the effect is activated. Right after the seat's own command it only takes that back, which
    // YGOPro has no word for. For an effect that is triggered nothing else asks whether to activate it: YGOPro does
    // that first.
    internal int? Unused(Game.Prompt prompt)
    {
        if (prompt.Name != "RunDialog" || prompt.A != 6 || (prompt.C & 0xffff) == Commanded) return null;
        int n = game.Number("DialogGetSelectItemNum");
        for (int i = 0; i < n; i++)
            if (game.Flag("DialogGetSelectItemDefault", i)) return i;
        return null;
    }

    // The question the seat is asked before the one that is open, where that is YGOPro's order: whether to activate an
    // effect before which line of it, and the zone of a monster before its position. The mask of the zones comes with
    // the dialog, and Master Duel offers the same ones next.
    Game.Prompt? Earlier(Game.Prompt prompt)
    {
        if (Unused(prompt) != null) return new Game.Prompt("RunDialog", 3, UnusedText, prompt.C & 0xffff) { Real = prompt };
        Zones = prompt.Name == "RunDialog" && prompt.A == 10 ? game.Mask("DialogGetPosMaskOfThisSummon") : 0;
        return Zones != 0 ? new Game.Prompt("WaitInput", 7, prompt.C & 0xffff, -1) { Real = prompt } : null;
    }

    // Once for each prompt that asks the seat, before its menu is read: sets what it is asked first. The row returned
    // is the answer where there is one already: the zone chosen before the position, which Master Duel asks for now.
    internal Game.Choice? Open(Game.Prompt prompt)
    {
        var before = placed;
        placed = null;
        Asked = Earlier(prompt) ?? prompt;
        return before is var (uid, row) && prompt.Name == "WaitInput" && prompt.A == 7 && prompt.B == uid ? row : null;
    }

    // The row the seat chose of those it was asked: the row to submit for the client's prompt, or null while there is
    // more to ask (a card picked of several, the question before the prompt answered).
    internal Game.Choice? Answer(Game.Choice row)
    {
        var asked = Asked ?? throw new InvalidOperationException("nothing was asked");
        if (asked.Real is Game.Prompt real)
        {
            Asked = real;
            if (Zones != 0)
            {
                Zones = 0;
                placed = (real.C & 0xffff, row);
                return null;
            }
            if (row.args.Length == 1 && row.args[0] == 0)
                return new Game.Choice("dialog", new[] { Unused(real) ?? throw new InvalidOperationException("no item to leave the effect unused") });
            return null;
        }
        if (row.api == "pick")
        {
            asked.Picks.Add(row.args.Single());
            return null;
        }
        var a = row.args;
        Commanded = row.api == "command" && a[^1] == 3
            ? a[1] == 18 ? game.Number("ListGetItemUniqueID", a[2]) : Uid(a[0], a[1], a[2] - (Pile(a[1]) ? 1 : 0))
            : 0;
        return row;
    }

    // Beyond the frame ------------------------------------------------------------------------------------------------

#if DUELFRAME_DESKTOP
    // Counts visible entries only. A game UID never leaves this reader.
    readonly Dictionary<int, int> pileEntry = new();
    int pileSerial;

    // A list without a selection may still disclose an entire group.
    // Read only entries already printed by that display. No deck lookup.
    internal (int zone, int link, int[] cards, long at)? DisplayedList(int owner, int kind)
    {
        if (owner is not (0 or 1) || kind is not (1 or 5) || resolving is not int number || number <= 0)
            return null;
        int zone = kind == 1 ? Extra : Deck;
        int viewer = zone == Extra ? 1 - owner : owner;
        var active = chain.Where(x => x.number == number && x.state == 1).ToArray();
        if (active.Length != 1 || active[0].player != viewer || active[0].card <= 0 || (zone == Deck && owner != Me))
            return null;
        int count = game.Number("ListGetItemMax");
        if (count <= 0 || count > 255 || count != game.Number("GetCardNum", owner, zone)
            || game.Number("ListGetSelectMin") != 0 || game.Number("ListGetSelectMax") != 0 || game.Flag("ListIsMultiMode"))
            return null;
        var seen = new HashSet<int>();
        var cards = new int[count];
        for (int k = 0; k < count; k++)
        {
            int uid = game.Number("ListGetItemUniqueID", k);
            if (uid <= 0 || (uid & 1) != owner || !seen.Add(uid) || game.Number("ListGetItemFrom", k) != zone
                || (game.Number("ListGetItemAttribute", k) & 0x803f) != (zone == Extra ? 0x8010 : 4))
                return null;
            cards[k] = game.Number("ListGetItemID", k);
            if (cards[k] <= 0) return null;
        }
        Array.Sort(cards);
        return (zone, number, cards, logAt + log.Count);
    }

    internal (int card, int entry, long at)? MissedEffect()
    {
        if (said == null || said["mix"] is not List<int[]> mix || mix.Count != 2
            || mix[0][0] != 1 || mix[0][1] != 263 || mix[1][0] != InsCard || mix[1][1] <= 0)
            return null;
        int card = mix[1][1];
        int found = 0;
        for (int z = 0; z <= Banished; z++)
        {
            if (z >= Hand && z != Grave && z != Banished) continue;
            int count = game.Number("GetCardNum", Me, z);
            for (int i = 0; i < count; i++)
            {
                if (z != Grave && !game.Flag("GetCardFace", Me, z, i)) continue;
                int uid = Uid(Me, z, i);
                if (uid <= 0 || game.CardOf(uid) != card) continue;
                if (z < Hand || found != 0 || !pileEntry.TryGetValue(uid, out found)) return null;
            }
        }
        return found == 0 ? null : (card, found, logAt + log.Count);
    }
    // The trace player can mark a pre-refresh journal for this request.
    internal bool PileNames { get; set; } = true;

    internal List<int[]> PublicPileNames(IEnumerable<Game.Card> cards)
    {
        var result = new List<int[]>();
        foreach (var card in cards)
        {
            if (!card.face_up || card.card_id <= 0 || card.locate is not (Grave or Banished)) continue;
            var basic = game.Basic(card.player, card.locate, card.index);
            int current = game.Int(game.Read(basic, "CardID"));
            if (current <= 0) continue;
            var row = new[] { card.player, card.locate, card.index, card.card_id, current };
            if (current != card.card_id && pileEntry.TryGetValue(Uid(card.player, card.locate, card.index), out int order))
                row = row.Append(order).ToArray();
            result.Add(row);
        }
        return result;
    }

    internal void FieldIdentity(Dictionary<string, object?> row, Game.Card x, object v)
    {
        int p = x.player, z = x.locate;
        if (!x.face_up || x.card_id <= 0 || x.index != 0 || z < 0 || z >= Hand) return;
        int currentId = game.Int(game.Read(v, "CardID"));
        if (currentId > 0) row["current_id"] = currentId;
        if (z >= 7) return;
        row["trap_form"] = game.Flag("IsThisTrapMonster", p, z) ? new
        {
            trap = game.Flag("IsThisTrap", p, z),
            normal = game.Flag("IsThisNormalMonster", p, z),
            tuner = game.Flag("IsThisTunerMonster", p, z),
            base_attack = game.Int(game.Read(v, "OrgAtk")),
            base_defense = game.Int(game.Read(v, "OrgDef"))
        } : null;
    }
#endif

    // The facts of a request that asks the seat, with the log since the last one heard, and the count of the log's rows
    // up to here (Heard).
    internal (Dictionary<string, object?> facts, long logEnd) Facts(Game.Board board, List<Game.Choice> rows)
    {
        int me = Me;
        var field = new List<Dictionary<string, object?>>();
        foreach (var x in board.cards)
        {
            int p = x.player, z = x.locate;
            if (z >= Hand || x.card_id == 0) continue;
            var counters = new Dictionary<string, int>();
            for (int k = 0; k < Counters; k++)
                if (game.Counter(p, z, k) is int n and not 0) counters[k.ToString()] = n;
            var row = new Dictionary<string, object?>
            {
                ["at"] = new[] { p, z },
                ["turns"] = game.Number("GetThisCardTurnCounter", p, z),
                ["direct"] = game.Number("GetThisCardDirectFlag", p, z),
                ["negated"] = game.Icon(p, z, me) == Disable,
                ["counters"] = counters
            };
            if (x.face_up)
            {
                var v = game.Basic(p, z, 0);
#if DUELFRAME_DESKTOP
                FieldIdentity(row, x, v);
#endif
                row["type"] = game.Int(game.Read(v, "Type"));
                row["attribute"] = game.Int(game.Read(v, "Attr"));
                row["race"] = game.Int(game.Read(v, "Element"));
                row["equip"] = game.Number("IsThisEquipCard", p, z) & 255;
                row["lasting"] = game.Number("IsThisContinuousCard", p, z) & 255;
                row["under"] = Enumerable.Range(1, x.overlay ?? 0).Select(i => game.CardOf(Uid(p, z, i))).ToArray();
                row["effects"] = game.Ints("GetThisCardEffectList", p, z).Take(64).ToArray();
            }
            field.Add(row);
        }
        var hand = new List<int[]>();
        for (int i = 0; i < board.counts[1 - me][Hand]; i++)
            if (game.HandOpen(1 - me, i)) hand.Add(new[] { i, game.CardOf(Uid(1 - me, Hand, i)) });
        var extra = new List<int[]>();
        for (int p = 0; p < 2; p++)
            for (int i = 0; i < board.counts[p][Extra]; i++)
                if (game.Flag("GetCardFace", p, Extra, i)) extra.Add(new[] { p, i, game.CardOf(Uid(p, Extra, i)) });
#if DUELFRAME_DESKTOP
        bool Still(Lock t) => (t.slot[1] < Hand || t.slot[2] >= 0 && t.slot[1] <= Banished
            && t.slot[2] < board.counts[t.slot[0]][t.slot[1]] && (t.slot[1] is not (Grave or Banished or Extra) || t.uid > 0))
            && Uid(t.slot[0], t.slot[1], t.slot[2]) == t.uid;
#else
        bool Still(Lock t) => (t.slot[1] < Hand || t.slot[2] < board.counts[t.slot[0]][t.slot[1]])
            && Uid(t.slot[0], t.slot[1], t.slot[2]) == t.uid;
#endif
        var unseen = new List<int[]>();
        if (Asked is { Name: "WaitInput", A: >= 7 })
        {
            var offered = rows.Where(r => r.api == "target").Select(r => (r.args[0], r.args[1], r.args[2])).ToHashSet();
            for (int p = 0; p < 2; p++)
                for (int z = 0; z < 18; z++)
                {
                    int n = game.Number("GetCardNum", p, z);
                    int slots = z == Deck ? 1 : Pile(z) ? n + 1 : Math.Max(1, n);
                    for (int i = 0; i < slots; i++)
                    {
                        // A field zone answers for any index.
                        bool real = z < Hand ? i == 0 : !Pile(z) || i > 0;
                        if ((game.Mask("ComGetCommandMask", p, z, i) & Target) == 0 || !real) continue;
                        int slot = i - (Pile(z) ? 1 : 0);
                        if (!offered.Contains((p, z, slot))) unseen.Add(new[] { p, z, slot });
                    }
                }
        }
        // The call says false for a zone an effect has blocked, with a card in it or not.
        var blocked = new List<int[]>();
        for (int p = 0; p < 2; p++)
            for (int z = 0; z < 12; z++)
                if (!game.Flag("IsThisZoneAvailable", p, z, true)) blocked.Add(new[] { p, z });
        Dictionary<string, object?>? acting = activating is not Act act ? null : new()
        {
            ["player"] = act.player, ["zone"] = act.zone, ["card"] = act.card, ["effect"] = act.effect, ["now"] = Where(act.uid)
        };
        var facts = new Dictionary<string, object?>
        {
            ["unseen"] = unseen,
            ["field"] = field,
            ["equips"] = equips.Select(x => new[] { Where(x.equip), Where(x.host) }).ToArray(),  // null for one not shown
            ["blocked"] = blocked,
            ["hand"] = hand,
            ["extra"] = extra,
            ["said"] = said,
            ["notice"] = notice,
            ["resolving"] = resolving,
            ["activating"] = acting,
            ["chain"] = chain.Select(x => new Dictionary<string, object?>
            {
                ["player"] = x.player, ["zone"] = x.zone, ["number"] = x.number, ["card"] = x.card, ["effect"] = x.effect,
                ["state"] = x.state, ["now"] = Where(x.uid), ["targets"] = x.targets.Where(Still).Select(t => t.slot).ToArray()
            }).ToArray(),
            ["locked"] = locked.Where(Still).Select(t => t.slot).ToArray(),
            ["happened"] = happened.Where(h => h.turn == board.turn).Select(h => new Dictionary<string, object?>
            {
                ["turn"] = h.turn, ["player"] = h.player, ["zone"] = h.zone, ["card"] = h.card, ["effect"] = h.effect
            }).ToArray(),
            ["players"] = game.Attached()
        };
#if DUELFRAME_DESKTOP
        if (PileNames) facts["pile_names"] = PublicPileNames(board.cards);
#endif
        if (Asked is Game.Prompt asked)
        {
            facts["ask"] = new object[] { asked.Name, asked.A, asked.B, asked.C };
            facts["texts"] = rows.Select(r => r.api != "command" ? new[] { 0, 0 } : r.args[1] == 18 ? new[] { r.text_id, 0 } : new[]
            {
                game.Number("ComGetTextIDOfThisCommand", r.args[0], r.args[1], r.args[2]),
                game.Number("ComGetTextIDOfThisSummon", r.args[0], r.args[1], r.args[2])
            }).ToArray();
            bool dialog = asked.Name == "RunDialog";
            int uid = asked is { Name: "WaitInput", A: 7 } ? asked.B : dialog && asked.A == 10 ? asked.C & 0xffff : 0;
            if (uid != 0)
            {
                if (dialog || Zones != 0) met.Add(uid);  // a position is asked for a card the dialog shows
                facts["placing"] = new Dictionary<string, object?>
                {
                    ["card"] = NamedCard(uid), ["at"] = Where(uid), ["seen"] = visible.ContainsKey(uid)
                };
            }
            // The question's words and the card it is about; 3 also names its effect. A choice between lines names the
            // card where it comes before the activation (text 1).
            if (dialog && (asked.A is 2 or 3 or 4 || (asked.A == 6 && asked.B == 1)))
            {
                uid = asked.C & 0xffff;
                facts["asking"] = new Dictionary<string, object?>
                {
                    ["text"] = asked.B, ["mix"] = game.Mix(asked.B), ["card"] = visible.ContainsKey(uid) ? game.CardOf(uid) : 0,
                    ["at"] = Where(uid), ["effect"] = asked.A == 3 ? asked.C >> 24 : 0
                };
            }
            if (dialog) facts["zones"] = game.Mask("DialogGetPosMaskOfThisSummon");
        }
        if (Lost > 0) facts["lost"] = Lost;
        facts["log"] = log.ToArray();
        facts["log_at"] = logAt;
#if DUELFRAME_DESKTOP
        sentRolls = rolls.Count;
        if (sentRolls != 0) facts["throws"] = rolls.ToArray();
        if (battleSteps.Count != 0) facts["battle_steps"] = battleSteps.ToArray();
        sentInspections = inspections.Count;
        AddPublicRows(facts, logAt);
#endif
        return (facts, logAt + log.Count);
    }

    // The service has the log up to this count of its rows: they are not sent again.
    internal void Heard(long logEnd)
    {
#if DUELFRAME_DESKTOP
        battleSteps.RemoveAll(mark => mark[0] < logEnd);
        AcknowledgePublicRows(logEnd);
        if (sentRolls > 0 && logEnd >= logAt)
        {
            rolls.RemoveRange(0, sentRolls);
            sentRolls = 0;
        }
#endif
        int n = (int)Math.Min(log.Count, logEnd - logAt);
        if (n <= 0) return;
        log.RemoveRange(0, n);
        logAt += n;
    }
}
