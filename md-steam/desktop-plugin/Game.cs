using System.Reflection;
using System.Text.Json.Serialization;

namespace MirrorForce.MD;

// The offline trace tests observe menu construction through this interface.
// The live plugin passes no recorder and only submits matched room commands.
internal interface IMenuTrace
{
    uint Zones { get; }
    void Seen(Dictionary<int, Game.Card> visible, Dictionary<int, int> under);
    void Met(int uid);
}

// Only public managed interop methods. Resolve after the first scene, never on a worker.
internal sealed partial class Game
{
    public static bool Diagnostics;

    internal static readonly string[] Views = {
        "DuelStart","DuelEnd","WaitInput","RunDialog","RunList","CpuThinking",
        "RunCommand","RunSummon","RunSpSummon","RunFusion","ChainSet","ChainRun","ChainEnd",
        "BattleAttack","BattleRun","BattleEnd","CardMove","CardSwap","CardFlipTurn","CardSet",
        "CardBreak","CardExclude","CardVanish","CardHappen","CardDisable","CardEquip","CardUpdate",
        "TurnChange","PhaseChange","FieldChange","LifeDamage","LifeSet","LifeReset",
        "DeckShuffle","HandShuffle","HandShow","HandOpen","OverlayRun","LinkRun","TributeRun",
#if DUELFRAME_DESKTOP
        "RunCoin","RunDice","MonstShuffle","GraveTop",
#endif
        "CutinSuccess","CardLockon","ManaSet","ChainStep"
    };
    // 0.1.14: the views heard for the log alone (Told). They come while a prompt is open and leave it as it is.
    internal static readonly HashSet<string> LogOnly = new() { "CutinSuccess", "CardLockon", "ManaSet", "ChainStep" };
#if DUELFRAME_DESKTOP
    static Game() => LogOnly.UnionWith(new[] { "RunCoin", "RunDice", "MonstShuffle", "GraveTop" });
#endif

    readonly Type engine;
    readonly Dictionary<(string, int), MethodInfo> methods = new();
    readonly Dictionary<(Type, string), MemberInfo> members = new();

    public Game(Type engine) => this.engine = engine;

    // Lines for the plugin log, taken by the bridge: a CheckTiming list that
    // could not be read (once per message) and activations submitted through it.
    readonly Queue<string> notes = new();
    string? listError;
    internal string? TakeNote() => notes.Count > 0 ? notes.Dequeue() : null;

    // Steam 2.9.0 added an optional checkCommand. Keep validation on explicitly.
    MethodInfo CommandMethod()
    {
        if (!methods.TryGetValue(("ComDoCommand", -1), out var method))
        {
            method = engine.GetMethods(BindingFlags.Public | BindingFlags.Static)
                .Where(m => m.Name == "ComDoCommand" && m.ReturnType == typeof(void))
                .Where(m =>
                {
                    var p = m.GetParameters();
                    return (p.Length == 4 || (p.Length == 5 && p[4].ParameterType == typeof(bool)
                            && p[4].Name == "checkCommand" && p[4].DefaultValue is true))
                        && p[3].ParameterType.IsEnum && p.Take(3).All(a => a.ParameterType == typeof(int));
                }).OrderByDescending(m => m.GetParameters().Length).FirstOrDefault()
                ?? throw new MissingMethodException(engine.FullName, "ComDoCommand");
            methods.Add(("ComDoCommand", -1), method);
        }
        return method;
    }

    public object Read(object obj, string name)
    {
        var type = obj as Type ?? obj.GetType();
        if (!members.TryGetValue((type, name), out var member))
        {
            member = (MemberInfo?)type.GetProperty(name) ?? type.GetField(name)
                ?? throw new MissingMemberException(type.Name, name);
            members.Add((type, name), member);
        }
        return (member is PropertyInfo p ? p.GetValue(obj is Type ? null : obj)
            : ((FieldInfo)member).GetValue(obj is Type ? null : obj))!;
    }

    MethodInfo Method(string name, int count)
    {
        if (!methods.TryGetValue((name, count), out var m))
        {
            m = engine.GetMethods(BindingFlags.Public | BindingFlags.Static)
                .SingleOrDefault(x => x.Name == name && x.GetParameters().Length == count)
                ?? throw new MissingMethodException(engine.FullName, name);
            methods.Add((name, count), m);
        }
        return m;
    }

    // An argument as its parameter takes it: a number for an enum, a flag or an unsigned number.
    object Call(string name, params object[] args)
    {
        var method = Method(name, args.Length);
        var types = method.GetParameters();
        for (int i = 0; i < args.Length; i++)
        {
            var type = types[i].ParameterType;
            if (type.IsInstanceOfType(args[i])) continue;
            if (type.IsEnum) args[i] = Enum.ToObject(type, args[i]);
            else if (type == typeof(bool)) args[i] = Convert.ToInt64(args[i]) != 0;
            else if (type == typeof(uint)) args[i] = unchecked((uint)Convert.ToInt64(args[i]));
        }
        return method.Invoke(null, args)!;
    }
    // A result as the engine's own number: a flag is 0 or 1, an unsigned number its bits.
    internal int Int(object value) => value is bool flag ? (flag ? 1 : 0) : unchecked((int)Convert.ToInt64(value));
    internal int Number(string name, params object[] args) => Int(Call(name, args));
    internal uint Mask(string name, params object[] args) => unchecked((uint)Number(name, args));
    internal bool Flag(string name, params object[] args)
    {
        var value = Call(name, args);
        return value is bool flag ? flag : (Int(value) & 255) != 0;
    }
    // The number of the card with this unique id; never asked of a card the seat is not shown.
    internal int CardOf(int uid) => uid > 0 ? Number("GetCardIDByUniqueID", uid) & 0xffff : 0;
    // A RunDialog's kind as the bridge counts them (Dialogs), whatever the client's enum says.
    internal int DialogKind(int raw)
    {
        var type = engine.GetNestedType("DialogType");
        return type == null ? raw : Array.IndexOf(Dialogs, Enum.GetName(type, raw));
    }
    public string Mode => Read(engine, "CachedGameMode").ToString()!;
    bool IsReplay => (bool)Call("IsReplayMode");

    public (string?, int) Outcome() => (Call("GetDuelResult").ToString(), Number("GetDuelFinish"));
    public bool DismissOk(object worker)
    {
        var ok = worker.GetType().GetProperty("okDialog")?.GetValue(worker);
        if (ok == null) return false;
        var click = ok.GetType().GetMethod("OnClickOk",
            BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
        if (click == null) return false;
        click.Invoke(ok, null);
        return true;
    }
    public int Seat()
    {
        int me = Number("Myself");
        if (me is not (0 or 1) || !(bool)Call("IsMyself", me))
            throw new InvalidOperationException("unknown local seat");
        return me;
    }

    // 0.1.14: what a card does not have is left out, as the offline driver leaves it out.
    public sealed record Card(int player, int locate, int index, bool face_up, int card_id,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? atk = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? def = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? level = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? rank = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? overlay = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] bool? turned = null,
        [property: JsonIgnore] int localRace = 0);
    public sealed record Board(int my_player, int turn, int turn_player, int phase,
        int[] lp, int[][] counts, List<Card> cards);
    // md_effect: for a Select item that names an effect text of the dialog's
    // own card, MD's effect-text number (text_id >> 16). Absent otherwise.
    // attack_targets: on an Attack command row only, MD's
    // GetAttackTargetMask(player, zone) for the attacker, read when the menu is
    // built (md-attack-targets/1, Menus.AttackTargets). Absent otherwise.
    // value (0.1.14): on a dialog row whose answer is not its item: the number Master Duel takes for it (a Type, an
    // Attribute's bit, a number, a side of the coin; for a position the row's place among those offered).
    // candidate_pile (0.1.14): on a list row shown by its back, the player and the place it is taken from.
    public sealed record Choice(string api, int[] args, int card_id = 0, int text_id = 0,
        int[]? candidate_slot = null, bool own_deck_candidate = false,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? md_effect = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? attack_targets = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? value = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int[]? candidate_pile = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? phase_item = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int[]? material_slot = null);
    // copies: the local answer when a list repeats one Xyz material in a way
    // the service cannot tell apart; answered by the bridge only behind
    // UserData/MirrorForce.material-copies. Never serialized.
    public sealed record Selection(int min, int max, int count, bool multi, int[] picked,
        [property: JsonIgnore] Copies? copies = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? declaration = null);
    // answer: the first rows in MD's order; items, cards: every row offered.
    public sealed record Copies(Choice answer, int[] items, int[] cards);
    public sealed record Frame(Board board, string window, int subtype, List<Choice> choices,
        Selection? selection = null, string? gate = null);
    // A and B as the view's event gives them, a RunDialog's A as DialogKind counts it; C since 0.1.14.
    public sealed record Prompt(string Name, int A, int B, int C = 0)
    {
        public readonly List<int> Picks = new();
        public string? ListIdentity;
        // Set on a question the seat is asked before the prompt the client shows (Told.Open): that prompt.
        public Prompt? Real;
    }
    public sealed record Sample(Frame Frame, int[] LocalKeys, bool Ready = false);

    static int Bound(int n, int max) => n >= 0 && n <= max ? n
        : throw new InvalidDataException("invalid count " + n);

    readonly Dictionary<int,int[]> materialSlots = new();

    Board ReadBoard(int me, List<int> keys, Dictionary<int, Card> visible, Dictionary<int, int> materials)
    {
        materialSlots.Clear();
        var counts = new[] { new int[18], new int[18] };
        var cards = new List<Card>();
        for (int p = 0; p < 2; p++)
            for (int z = 0; z < 18; z++)
            {
                int n = counts[p][z] = Bound(Number("GetCardNum", p, z), 256);
                if (z == 15 || (p != me && (z == 13 || z == 14))) continue;
                // Field indices beyond the top slot may denote materials, not independent slots.
                for (int i = 0; i < (z < 13 ? Math.Min(1, n) : n); i++)
                {
                    bool face = z == 16 || (bool)Call("GetCardFace", p, z, i);
                    if (!face && p != me)  // the owner sees its own face-down banished cards (user, 12-21)
                    {
                        cards.Add(new Card(p, z, i, false, 0));
                        continue;
                    }
                    int id = Number("GetCardID", p, z, i);
                    int uid = Number("GetCardUniqueID", p, z, i);
                    keys.Add(uid);
                    var card = new Card(p, z, i, face, Math.Max(0, id));
                    if (z <= 6 && face && id > 0)
                    {
                        var basic = Basic(p, z, i);
                        int Stat(string name) => Convert.ToInt32(Read(basic, name));
                        card = card with
                        {
                            atk = Stat("Atk"),
                            def = Stat("Def"),
                            level = Stat("Level"),
                            rank = Stat("Rank"),
#if DUELFRAME_DESKTOP
                            localRace = Stat("Type"),
#endif
                            overlay = Bound(Number("GetThisCardOverlayNum", p, z), 256),
                            turned = (bool)Call("GetCardTurn", p, z, i)
                        };
                    }
                    // The enriched record is a new object. Retain this
                    // exact snapshot for public resolution boundaries.
                    if (uid > 0 && id > 0) visible.Add(uid, card);
                    cards.Add(card);
                }
                for (int i = 1; z <= 6 && i < n; i++)
                {
                    if (!cards[^1].face_up || !(bool)Call("GetCardFace", p, z, i)) continue;
                    int id = Number("GetCardID", p, z, i);
                    int uid = Number("GetCardUniqueID", p, z, i);
                    if (uid > 0 && id > 0)
                    {
                        materials.Add(uid,id);
                        if (cards[^1].overlay >= i) materialSlots.Add(uid,new[] {p,z,i});
                    }
                }
            }
        return new Board(me, Number("GetTurnNum"), Number("WhichTurnNow"),
            Number("GetCurrentPhase"), new[] { Number("GetLP", 0), Number("GetLP", 1) }, counts, cards);
    }

#if DUELFRAME_DESKTOP
    // The local client cannot describe the remote player's current hand.
    // Require the live display callback as well as the same visible instance
    // in the local room reader. Nothing is transmitted to the SDK here.
    int openHandPlayer = -1;
    Exchange.Command? currentOrder;
    internal bool HasOpenHand => openHandPlayer >= 0;
    internal void ResetHand() => openHandPlayer = -1;

    internal sealed record Confirmation(object Panel, object Left, object Right, string Message,
                                         string No, string Yes);

    internal static Confirmation? ReadConfirmation(object worker)
    {
        if (Get(worker, "currentViewType")?.ToString() != "RunDialog" ||
            Get(worker, "confirmDialog") is not object panel || Get(panel, "isShowing") is not true ||
            Get(Get(panel, "textMessage"), "text")?.ToString() is not string message ||
            Get(panel, "textLeftButton") is not object left || Get(panel, "textRightButton") is not object right ||
            SameControl(left, right) || Get(left, "text")?.ToString() is not string no ||
            Get(right, "text")?.ToString() is not string yes || string.IsNullOrWhiteSpace(no) ||
            string.IsNullOrWhiteSpace(yes) || no == yes)
            return null;
        string plain = System.Text.RegularExpressions.Regex.Replace(message, "<[^>]+>", "");
        return new(panel, left, right, string.Join(" ", plain.Split((char[]?)null,
            StringSplitOptions.RemoveEmptyEntries)), no, yes);
    }

    internal static bool StillAsking(object worker, Confirmation original, Prompt before, Prompt? live)
    {
        if (!ReferenceEquals(before, live) || ReadConfirmation(worker) is not { } now)
            return false;
        return SameControl(original.Panel, now.Panel) && SameControl(original.Left, now.Left)
            && SameControl(original.Right, now.Right) && original.No == now.No && original.Yes == now.Yes
            && original.Message == now.Message;
    }

    internal void ObserveHand(string view, int a, int b, int c, int me)
    {
        if (view == "HandOpen")
            openHandPlayer = (a & 1) == 1 - me && b > 0 && b != 3 && c == 0 ? 1 - me : -1;
        else if (view is "DuelStart" or "DuelEnd" or "TurnChange" or "PhaseChange" or "ChainEnd" or "HandShuffle"
                 || view == "CardMove" && ((b >> 1 & 31) == 13 || (c >> 1 & 31) == 13))
            ResetHand();
    }

    internal Sample? CaptureOrder(object worker, Prompt prompt, Exchange.Command order)
    {
        if (order.hand_uid != 0 && !CurrentHandOrder(order, prompt)) return null;
        currentOrder = order;
        try { return Capture(worker, prompt); }
        finally { currentOrder = null; }
    }

    internal bool CurrentMaterials(Exchange.Command command, Sample sample)
    {
        if (command.materials == null) return true;
        if (!Allowed || command.view != "RunList" || command.a != Seat() || command.b is < 6 or >= 138
                || command.materials.Length is < 1 or > 256) return false;
        int size = Number("ListGetItemMax");
        // ListMenu appends each current list UID after the visible board
        // keys. The captured keys never enter a message or the activity log.
        if (size is < 1 or > 256 || sample.Frame.window != "RunList" ||
            sample.Frame.selection?.count != size || sample.LocalKeys.Length < size) return false;
        int start = sample.LocalKeys.Length - size;
        foreach (var m in command.materials)
        {
            if (m is not { Length: 5 } || m[0] < 0 || m[0] >= size || m[1] is < 0 or > 1 ||
                m[2] is < 0 or > 6 || m[3] is < 1 or > 255 || m[4] <= 0) return false;
            int p=m[1], zone=m[2], depth=m[3];
            if (!(bool)Call("GetCardFace",p,zone,0) || depth >= Number("GetCardNum",p,zone) ||
                depth > Number("GetThisCardOverlayNum",p,zone) ||
                !(bool)Call("GetCardFace",p,zone,depth)) return false;
            int uid = Number("GetCardUniqueID",p,zone,depth);
            if (uid <= 0 || sample.LocalKeys[start+m[0]] != uid || Number("ListGetItemUniqueID",m[0]) != uid ||
                Number("GetCardID",p,zone,depth) != m[4]) return false;
        }
        return true;
    }

    internal bool CurrentHandOrder(Exchange.Command order, Prompt prompt)
    {
        if (!DesktopOnline || !HasOpenHand || order is not { hand_uid: > 0, view: "WaitInput", a: 8 }
                || prompt is not { Name: "WaitInput", A: 8, Real: null }
                || prompt.B != order.b || prompt.C != order.c
                || order.row is not { api: "target", card_id: > 0 } row || row.args is not { Length: 4 }
                || row.args[0] != openHandPlayer || row.args[1] != 13 || row.args[2] < 0 || row.args[3] != 12)
            return false;
        int p = row.args[0], i = row.args[2];
        return p == 1 - Seat() && i < Number("GetCardNum", p, 13)
            && Number("GetCardUniqueID", p, 13, i) == order.hand_uid && Offers(row.args, 12);
    }

    // MD can send the Draw command before displaying the animation.
    // Advance only the local operation's two visible, interactive stages.
    // Never send a second ComDoCommand or write the animation's flags.
    readonly Dictionary<(int turn, int player, int uid), int> drawStages = new();
    internal void ResetDraw() => drawStages.Clear();

    static bool SameControl(object left, object? right) => ReferenceEquals(left, right) ||
        Get(left, "Pointer") is IntPtr id && id != IntPtr.Zero && Get(right, "Pointer") is IntPtr other && id == other;

    object? DrawButton(object selector)
    {
        var items = Get(selector, "items");
        if (Get(items, "Count") is not 1 || Values(items) is not { Count: 1 } buttons ||
            buttons[0] is not object raw ||
            engine.Assembly.GetType("Il2CppYgomSystem.UI.SelectionButtonFullScreen") is not Type type ||
            As(raw, type) is not object button || Get(button, "interactable") is not true ||
            Get(Get(button, "gameObject"), "activeInHierarchy") is not true)
            return null;
        return button;
    }

    internal int AdvanceDraw(object worker, Func<bool> active)
    {
        var op = Get(worker, "drawOperation");
        if (op == null || Get(op, "finished") is not false || Get(op, "isScreenOperated") is not false ||
            Get(op, "step") is not object step || Int(step) != 4 ||
            Get(op, "phase") is not object stage || Int(stage) is not (1 or 6))
            return 0;
        int phase = Int(stage), me = Seat();
        if (Get(op, "player") is not int player || player != me || Number("WhichTurnNow") != me ||
            Get(op, "uniqueID") is not int uid || uid <= 0 || !Flag("IsHuman", me))
            return 0;
        int turn = Number("GetTurnNum");
        var key = (turn, me, uid);
        if (drawStages.GetValueOrDefault(key) >= phase)
            return 0;
        if (Get(op, "screenSelector") is not object selector || DrawButton(selector) is not object button)
            return 0;
        var click = button.GetType().GetMethod("Click", Type.EmptyTypes) ?? throw new MissingMethodException("Draw button Click");
        if (!active() || !Allowed || Seat() != me || !SameControl(op, Get(worker, "drawOperation")) ||
            Get(op, "finished") is not false || Get(op, "isScreenOperated") is not false ||
            Get(op, "step") is not object current || Int(current) != 4 || Get(op, "phase") is not object next ||
            Int(next) != phase || Get(op, "uniqueID") is not int shown || shown != uid ||
            Get(op, "player") is not int owner || owner != me || Number("GetTurnNum") != turn || Number("WhichTurnNow") != me ||
            !SameControl(selector, Get(op, "screenSelector")) || !SameControl(button, DrawButton(selector)))
            return 0;
        drawStages[key] = phase;
        click.Invoke(button, null);
        return phase;
    }

    public Board FinalBoard()
    {
        if (!Allowed) throw new InvalidOperationException("inactive capture mode");
        return ReadBoard(Seat(), new(), new(), new());
    }
#endif

    // told: what the seat is told beyond the frame; it learns what the seat sees now and what a list names to it.
    public Sample Capture(object worker, Prompt? prompt, IMenuTrace? told = null)
    {
        if (!Allowed) throw new InvalidOperationException("inactive capture mode");
        int me = Seat();
        var keys = new List<int>(); // visible instance IDs never cross the process boundary
        var visible = new Dictionary<int, Card>();
        // Face-up Xyz materials by instance id. They are public but are no
        // field slots: they only name list items (a detach cost), never board cards.
        var materials = new Dictionary<int, int>();
        var board = ReadBoard(me, keys, visible, materials);
        var options = new List<Choice>();
        string view = Read(worker, "currentViewType").ToString()!;
        bool input = (bool)Read(engine, "InputNow");
        bool available = (bool)Read(worker, "inputAvailable");
        bool mine = (bool)Call("IsHuman", me), rival = (bool)Call("IsHuman", 1 - me);
        // The field can also be unavailable while a selection dialog has focus.
        bool inputView = Enabled(worker, "isInputViewType");
        var hud = worker.GetType().GetProperty("duelHUD")?.GetValue(worker);
        bool listOpen = Enabled(hud?.GetType().GetProperty("cardSelectionList")?.GetValue(hud), "IsActive");
        bool ready = available || inputView || listOpen;
        string diag = "";
        if (Diagnostics)
        {
            try
            {
                diag = $" online={!(bool)Call("get_IsNotOnline")} guard={Call("PvpInputGuard")}" +
                    $" queued={Call("PvpIsQueued")} time={Call("GetPvpDuelInfoTimeLeft")}/{Call("GetPvpDuelInfoTimeTotal")}";
            }
            catch { }
        }
        string buttons = "";
        try { buttons = $" decide={Enabled(hud, "isDecisionButtonActivated")} cancel={Enabled(hud, "isCancelButtonActivated")} close={ListCancelButton(hud) != null}"; }
        catch { }
        string? gate = prompt == null && !input ? null :
            $"{prompt?.Name}/{view} input={input} available={available} human={mine}/{rival} inputView={inputView} list={listOpen} act={Read(worker, "currentActType")} a={prompt?.A} c={prompt?.C}{buttons}{diag}";
        told?.Seen(visible, materials);
        var frame = new Frame(board, "", 0, options, gate: gate);
        // 0.1.21: the bridge keeps a list that waits for a card through the CardUpdate after it (Bridge.Effect), but the
        // client's view can stay that CardUpdate while the list is open and waits: the list was never read and the duel
        // stood still (real client, t15 g432: the other side's Extra Deck listed to banish 1 to 3 of its cards).
        bool shown = prompt != null && (view == (prompt.Real ?? prompt).Name
            || prompt is { Name: "RunList", Real: null } && prompt.B != 5 && view == "CardUpdate" && listOpen);
#if DUELFRAME_DESKTOP
        if (DesktopOnline && currentOrder is { hand_uid: > 0 } && HasOpenHand
                && prompt is { Name: "WaitInput", A: 8, Real: null } && view == "CardUpdate" && listOpen
                && Int(Read(worker, "currentActType")) == 8 && CurrentHandOrder(currentOrder, prompt))
            shown = true;
#endif
        if (prompt != null && shown && CanReadPrompt(mine, ready))
        {
            frame = Menu(worker, prompt, board, keys, visible, materials, input, told) with { gate = gate };
            if (frame.window == "RunDialog" && frame.subtype == 10 && Diagnostics)
            {
                var op = StandOperation(worker);
                frame = frame with { gate = gate + $" stand={op?.GetType().GetProperty("standType")?.GetValue(op)} active={Enabled(op, "activate")} mask={Call("DialogGetPosMaskOfThisSummon")}" };
            }
        }
        return new Sample(frame, keys.ToArray(), ready && frame.choices.Count > 0);
    }

    // What the facts read beyond the frame (Told) ---------------------------------------------------------------------

    internal object Basic(int p, int z, int i)
    {
        var m = Method("GetCardBasicVal", 4);
        var val = m.GetParameters()[3].ParameterType.GetElementType()!;
        object[] args = { p, z, i, Activator.CreateInstance(val)! };
        m.Invoke(null, args);
        return args[3];
    }

    // The parts of the open dialog's text: each its kind (DialogMixTextType) and what it holds.
    static bool Mixed(int text)
    {
#if DUELFRAME_DESKTOP
        // A fixed text leaves the previous dialog's arguments in place.
        return text == 1;
#else
        return true;
#endif
    }

    internal List<int[]> Mix(int text)
    {
        if (!Mixed(text)) return new();
        int size = Bound(Number("DialogGetMixNum"), 64);
        return Enumerable.Range(0, size).Select(i => new[] { Number("DialogGetMixType", i), Number("DialogGetMixData", i) }).ToList();
    }

    // The numbers of an array the client hands out, its own or the runtime's.
    internal IEnumerable<int> Ints(string name, params object[] args) =>
        Call(name, args) is System.Collections.IEnumerable items ? items.Cast<object>().Select(Int).ToList() : new List<int>();

    // A counter of the card there, by the engine's number of its kind: the client's CounterType has the same 80 in
    // the same order (Magic 0 ... Crown 79), and Call hands the number over as that enum.
    internal int Counter(int p, int z, int kind) => Number("GetThisCardCounter", p, z, kind);

    // The icon the card there has at its own place, of those it has by zone: both players' 13 (AffectType; Disable
    // where its effects are negated). The client hands them out by player and zone, or all in a row.
    internal int Icon(int p, int z, int me)
    {
        if (Call("GetFieldAffectIcon", p, z) is not System.Collections.IEnumerable icons) return 0;
        var rows = icons.Cast<object?>().ToList();
        if (rows.Count == 2 && rows[p] is System.Collections.IEnumerable mine)
        {
            var row = mine.Cast<object>().ToList();
            return z < row.Count ? Int(row[z]) : 0;
        }
        return 13 * p + z < rows.Count && rows[13 * p + z] is object icon && icon is not System.Collections.IEnumerable ? Int(icon) : 0;
    }

    // Whether the other player's hand card is held open. The client has no call of its own for it: the engine's is used.
    internal bool HandOpen(int p, int i)
    {
        handOpen ??= engine.GetMethod("DLL_DuelGetHandCardOpen", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static)
            ?? throw new MissingMethodException(engine.FullName, "DLL_DuelGetHandCardOpen");
        return handOpen.Invoke(null, new object[] { p, i }) is object open && (open is bool flag ? flag : (Int(open) & 255) != 0);
    }
    MethodInfo? handOpen;

    // The effects that lie on the players: each its player, card, kind and number.
    internal List<int[]> Attached()
    {
        var list = new List<int[]>();
        if (Call("GetDuelAttachedEffectList") is not System.Collections.IEnumerable items) return list;
        foreach (var item in items)
        {
            if (list.Count >= 256 || item == null) break;
            list.Add(new[] { "player", "cardID", "type", "param" }.Select(name => Int(Part(item, name))).ToArray());
        }
        return list;
    }

    // A value of a struct of the client's, by its name or by the field behind a property of that name.
    static object Part(object owner, string name)
    {
        var type = owner.GetType();
        foreach (string key in new[] { name, "_" + name + "_k__BackingField", "<" + name + ">k__BackingField" })
        {
            if (type.GetProperty(key) is PropertyInfo p) return p.GetValue(owner)!;
            if (type.GetField(key, BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance) is FieldInfo f) return f.GetValue(owner)!;
        }
        throw new MissingMemberException(type.Name, name);
    }
}
