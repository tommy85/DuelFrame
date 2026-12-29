using System.IO.Compression;
using System.Text.Json;
using System.Text.RegularExpressions;
using MirrorForce.MD;

// The port of the offline driver held to the driver: "Smoke replay <trace.jsonl.gz> ..." runs the plugin's own code
// (Game.Capture, the menus, Told, Game.Submit) again on what tools/mf_runtime_md_engine_trace.py wrote down of a duel,
// once for each seat, and compares what it would send and do with what the driver sent and did: every request's frame,
// facts and log, the question asked first, the calls an answered row becomes. The engine is the one below, which
// answers the client's public calls from the engine's own calls the driver made in the same step.
static class Traced
{
    public static Dictionary<string, JsonElement> Calls = new();
    public static int Me;
    public static readonly SortedDictionary<string, int> Missed = new();
    public static readonly List<object[]> Done = new();
    // Whether a call the driver did not make in the step is counted: not through the bridge, which reads the board
    // for a seat at every tick.
    public static bool Strict = true;

    public enum Command { Attack, Look, SummonSp, Action, Summon, Reverse, SetMonst, Set, Pendulum, TurnAtk, TurnDef, Surrender, Decide, Draw }
    public enum Phase { Draw, Standby, Main1, Battle, Main2, End }
    public enum Mix { Null, AddString, AddCr, InsString, InsStringNoColor, InsCard, InsType, InsAttr, InsNum, InsStringIfable }
    public enum Counter { Magic, Normal, Clock }
    public struct BasicVal
    {
        public short CardID, EffectID;
        public int Atk, Def, OrgAtk, OrgDef;
        public short Type, Attr, Element, Level;
        public byte Rank, VoidMagic, VoidTrap, VoidMonst;
    }
    public struct AffectProp
    {
        public ushort _player_k__BackingField, _cardID_k__BackingField, _type_k__BackingField, _param_k__BackingField;
    }

    static JsonElement? Look(string name, params object?[] args)
    {
        string key = JsonSerializer.Serialize(new object?[] { name }.Concat(args).ToArray());
        if (Calls.TryGetValue(key, out var value)) return value;
        if (Strict) Missed[name] = Missed.GetValueOrDefault(name) + 1;
        return null;
    }
    static int T(string name, params object?[] args) => Look(name, args) is JsonElement v ? v.GetInt32() : 0;
    static int[] L(string name, params object?[] args) =>
        Look(name, args) is JsonElement v ? v.EnumerateArray().Select(x => x.GetInt32()).ToArray() : Array.Empty<int>();
    static bool F(string name, params object?[] args) => (T(name, args) & 255) != 0;

    public static bool InputNow => false;
    public static bool Room;
    public static string CachedGameMode => Room ? "Room" : "SoloSingle";
    public static bool IsReplayMode() => false;
    public static int Myself() => Me;
    public static bool IsMyself(int p) => p == Me;
    public static bool IsHuman(int p) => Room || p == Me;
    public static int WhichTurnNow() => T("DuelWhichTurnNow");
    public static int GetCurrentPhase() => T("DuelGetCurrentPhase");
    public static int GetCurrentStep() => T("DuelGetCurrentStep");
    public static int GetCurrentDmgStep() => T("DuelGetCurrentDmgStep");
    public static int GetTurnNum() => T("DuelGetTurnNum");
    public static int GetLP(int p) => T("DuelGetLP", p);
    public static int GetCardNum(int p, int z) => T("DuelGetCardNum", p, z);
    public static bool GetCardFace(int p, int z, int i) => F("DuelGetCardFace", p, z, i);
    public static bool GetCardTurn(int p, int z, int i) => F("DuelGetCardTurn", p, z, i);
    public static int GetCardUniqueID(int p, int z, int i) => T("DuelGetCardUniqueID", p, z, i);
    public static int GetCardIDByUniqueID(int uid) => T("DuelGetCardIDByUniqueID2", uid);
    public static int GetCardID(int p, int z, int i) => GetCardUniqueID(p, z, i) is int uid and > 0 ? GetCardIDByUniqueID(uid) & 0xffff : 0;
    public static void GetCardBasicVal(int p, int z, int i, ref BasicVal v)
    {
        var x = L("basic", p, z, i);
        if (x.Length < 14) return;
        v = new BasicVal
        {
            CardID = (short)x[0], EffectID = (short)x[1], Atk = x[2], Def = x[3], OrgAtk = x[4], OrgDef = x[5],
            Type = (short)x[6], Attr = (short)x[7], Element = (short)x[8], Level = (short)x[9],
            Rank = (byte)x[10], VoidMagic = (byte)x[11], VoidTrap = (byte)x[12], VoidMonst = (byte)x[13]
        };
    }
    public static int GetThisCardOverlayNum(int p, int z) => T("DuelGetThisCardOverlayNum", p, z);
    public static uint ComGetCommandMask(int p, int z, int i) => unchecked((uint)T("DuelComGetCommandMask", p, z, i));
    public static int GetAttackTargetMask(int p, int z) => T("DuelGetAttackTargetMask", p, z);
    public static uint ComGetMovablePhase() => unchecked((uint)T("DuelComGetMovablePhase"));
    public static uint DialogGetPosMaskOfThisSummon() => unchecked((uint)T("DuelDlgGetPosMaskOfThisSummon"));
    public static int DialogGetMixNum() => T("DuelDlgGetMixNum");
    public static Mix DialogGetMixType(int i) => (Mix)T("DuelDlgGetMixType", i);
    public static int DialogGetMixData(int i) => T("DuelDlgGetMixData", i);
    public static int DialogGetSelectItemNum() => T("DuelDlgGetSelectItemNum");
    public static bool DialogGetSelectItemEnable(int i) => T("DuelDlgGetSelectItemEnable", i) != 0;
    public static int DialogGetSelectItemStr(int i) => T("DuelDlgGetSelectItemStr", i);
    public static bool DialogGetSelectItemDefault(int i) => F("DuelDlgGetSelectItemDefault", i);
    public static bool ListIsMultiMode() => T("DuelListIsMultiMode") != 0;
    public static int ListGetSelectMin() => T("DuelListGetSelectMin");
    public static int ListGetSelectMax() => T("DuelListGetSelectMax");
    public static int ListGetItemMax() => T("DuelListGetItemMax");
    public static int ListGetItemID(int i) => T("DuelListGetItemID", i);
    public static int ListGetItemMsg(int i) => T("DuelListGetItemMsg", i);
    public static int ListGetItemUniqueID(int i) => T("DuelListGetItemUniqueID", i);
    public static int ListGetItemAttribute(int i) => T("DuelListGetItemAttribute", i);
    public static int ListGetItemFrom(int i) => T("DuelListGetItemFrom", i);
    public static int GetThisCardTurnCounter(int p, int z) => T("DuelGetThisCardTurnCounter", p, z);
    public static int GetThisCardDirectFlag(int p, int z) => T("DuelGetThisCardDirectFlag", p, z);
    public static int GetThisCardEffectFlags(int p, int z) => T("DuelGetThisCardEffectFlags", p, z);
    public static int GetThisCardParameter(int p, int z) => T("DuelGetThisCardParameter", p, z);
    public static int GetThisCardCounter(int p, int z, Counter counter) => T("DuelGetThisCardCounter", p, z, (int)counter);
    public static int IsThisEquipCard(int p, int z) => T("DuelIsThisEquipCard", p, z);
    public static int IsThisContinuousCard(int p, int z) => T("DuelIsThisContinuousCard", p, z);
    static readonly HashSet<(int, int)> BeforeTrapForms = new();
    internal static void ExpectedFields(JsonElement request)
    {
        BeforeTrapForms.Clear();
        if (request.ValueKind != JsonValueKind.Object || !request.TryGetProperty("facts", out var facts)
            || facts.ValueKind != JsonValueKind.Object || !facts.TryGetProperty("field", out var field)) return;
        foreach (var row in field.EnumerateArray())
        {
            if (row.TryGetProperty("trap_form", out _)) continue;
            var at = row.GetProperty("at");
            BeforeTrapForms.Add((at[0].GetInt32(), at[1].GetInt32()));
        }
    }
    public static int IsThisTrapMonster(int p, int z)
    {
        const string method = "DuelIsThisTrapMonster";
        if (Strict && BeforeTrapForms.Contains((p, z)) &&
            !Calls.ContainsKey(JsonSerializer.Serialize(new object[] { method, p, z }))) return 0;
        return T(method, p, z);
    }
    public static int IsThisTrap(int p, int z) => T("DuelIsThisTrap", p, z);
    public static int IsThisNormalMonster(int p, int z) => T("DuelIsThisNormalMonster", p, z);
    public static int IsThisTunerMonster(int p, int z) => T("DuelIsThisTunerMonster", p, z);
    public static int[] GetThisCardEffectList(int p, int z) => L("ints DuelGetThisCardEffectList", p, z, null);
    public static int[][] GetFieldAffectIcon(int p, int z)
    {
        var x = L("ints DuelGetFldAffectIcon", p, z, null, Me);
        return x.Length < 26 ? Array.Empty<int[]>() : new[] { x[..13], x[13..26] };
    }
    public static bool DLL_DuelGetHandCardOpen(int p, int i) => F("DuelGetHandCardOpen", p, i);
    public static bool IsThisZoneAvailable(int p, int z, bool visible) => F("DuelIsThisZoneAvailable2", p, z, visible ? 1 : 0);
    public static AffectProp[] GetDuelAttachedEffectList()
    {
        int n = Math.Max(0, Math.Min(256, T("DuelGetAttachedEffectList", (object?)null)));
        var x = n == 0 ? Array.Empty<int>() : L("ints DuelGetAttachedEffectList", (object?)null);
        return Enumerable.Range(0, Math.Min(n, x.Length / 4)).Select(i => new AffectProp
        {
            _player_k__BackingField = (ushort)x[4 * i], _cardID_k__BackingField = (ushort)x[4 * i + 1],
            _type_k__BackingField = (ushort)x[4 * i + 2], _param_k__BackingField = (ushort)x[4 * i + 3]
        }).ToArray();
    }
    public static uint ComGetTextIDOfThisCommand(int p, int z, int i) => unchecked((uint)T("DuelComGetTextIDOfThisCommand", p, z, i));
    public static uint ComGetTextIDOfThisSummon(int p, int z, int i) => unchecked((uint)T("DuelComGetTextIDOfThisSummon", p, z, i));

    // What an answer does to the engine, written as the engine's own calls.
    public static void ComDoCommand(int p, int z, int i, Command command) => Done.Add(new object[] { "DuelComDoCommand", p, z, i, (int)command });
    public static void ComMovePhase(Phase phase) => Done.Add(new object[] { "DuelComMovePhase", (int)phase });
    public static void DialogSetResult(uint value) => Done.Add(new object[] { "DuelDlgSetResult", unchecked((int)value) });
    public static void ComCancelCommand(bool decide) => Done.Add(new object[] { "DuelComCancelCommand2", decide ? 1 : 0 });
    public static void ListSendIndex(int i)
    {
        // The one card is marked as the first taken and named by the index (the driver's submit says why).
        Done.Add(new object[] { "DuelListSetCardExData", i, 1 });
        Done.Add(new object[] { "DuelListSetIndex", i });
    }
    public static void ListSendBlindIndex(int i) => Done.Add(new object[] { "DuelListSetIndex", i });
    public static void ListSendSelectMulti(int n, List<int> items)
    {
        for (int j = 0; j < items.Count; j++) Done.Add(new object[] { "DuelListSetCardExData", items[j], j + 1 });
        Done.Add(new object[] { "DuelListSetIndex", n });
    }
}

// The client's worker, HUD, list and position panel as far as the menus read them, set from the prompt as the driver
// reads the same things from it: the buttons follow the event's third argument, a list of kinds 39 to 71 can be left.
sealed class Bench
{
    public Bench duelHUD => this;
    public string currentViewType = "";
    public int currentActType;
    public bool inputAvailable => true;
    public bool isInputViewType => false;
    public bool isCancelButtonActivated { get; set; }
    public bool isDecisionButtonActivated { get; set; }
    public Bench cardSelectionList => this;
    public bool IsActive => false;
    public bool isCancelable { get; set; }
    public Bench selectStandOperation => this;
    public bool activate => true;
    public string standType { get; set; } = "";
    public Bench cardCommandEx => this;
    public enum Stand { FaceAttack, FaceDefense, BackDefense }
    public static uint GetCommandExToResultParam(Stand stand) => 1000 + (uint)stand;
    public Action onClickCancelButton => () => Traced.ComCancelCommand(false);
    public Action onClickDecisionButton => () => Traced.ComCancelCommand(true);
    // The client's list over the field: while it shows a choice of cards neither button of the HUD is active, whatever
    // the engine's flag says (real client, t16).
    public static bool Over;

    public void Show(Game.Prompt prompt)
    {
        currentViewType = prompt.Name;
        currentActType = prompt.Name == "WaitInput" ? prompt.A : 0;
        bool dead = Over && currentActType >= 7;
        isCancelButtonActivated = !dead && prompt.C > 0 && (prompt.C & 2) != 0;
        isDecisionButtonActivated = !dead && prompt.C > 0 && (prompt.C & 5) != 0;
        isCancelable = prompt.Name == "RunList" && prompt.B is >= 39 and <= 71;
        standType = new[] { "FaceAttackFaceDefense", "FaceAttackBackDefense", "FaceDefenseBackDefense", "All" }.ElementAtOrDefault(prompt.C >> 16) ?? "";
    }
}

static class Replay
{
#if DUELFRAME_DESKTOP
    internal static string? CaptureDirectory;
#endif
    sealed class Side
    {
        public int Me;
        public Game Game = new(typeof(Traced));
        public Told Told = null!;
        public Bench Worker = new();
        public Game.Prompt? Prompt;
        public Game.Choice? Placed;
        public Game.Frame? Frame;
        // Through the bridge: the request that waits for the service's answer, and what the bridge logged.
        public Bridge? Bridge;
        public (Bridge.Request request, TaskCompletionSource<Bridge.Reply?> reply)? Open;
        public Bridge.Request? Quiet;  // the last request that carried facts and asked nothing
        public long Now;
        public List<string> Said = new();
    }

    static readonly SortedDictionary<string, int> Differences = new();
    static readonly List<string> Examples = new();
    static readonly SortedDictionary<string, int> Counts = new();
    static string where = "";
    static long leaves;  // the values found the same

    static void Count(string what) => Counts[what] = Counts.GetValueOrDefault(what) + 1;

    static void Differs(string what, string path, string got, string wanted)
    {
        string key = what + " " + Regex.Replace(path, @"\[\d+\]", "[]");
        Differences[key] = Differences.GetValueOrDefault(key) + 1;
        if (Differences[key] <= 2)
            Examples.Add($"{where} {what} {path}: got {Cut(got)} wanted {Cut(wanted)}");
    }

    static string Cut(string text) => text.Length > 300 ? text[..300] + "..." : text;
    static bool Empty(JsonElement? x) => x is not JsonElement e || e.ValueKind is JsonValueKind.Null or JsonValueKind.False or JsonValueKind.Undefined;
    static readonly HashSet<string> Skipped = new() { "gate", "log_at" };

    internal static bool LegacyField(string path, string name, JsonElement wanted) =>
        (name == "pile_names" && path == "facts" ||
         (name is "current_id" or "trap_form") && Regex.IsMatch(path, @"^facts\.field\[\d+\]$"))
        && !wanted.TryGetProperty(name, out _);

    // Whether two values say the same, where a member left out says what null and false say. The first place they
    // differ is counted.
    internal static bool Same(string what, JsonElement? got, JsonElement? wanted, string path)
    {
        bool fieldFact = Regex.IsMatch(path, @"^facts\.field\[\d+\]\.(current_id|trap_form(\.\w+)?)$");
        if (fieldFact && got?.ValueKind != wanted?.ValueKind)
        {
            Differs(what, path, got?.GetRawText() ?? "missing", wanted?.GetRawText() ?? "missing");
            return false;
        }
        if (Empty(got) && Empty(wanted)) return true;
        if (Empty(got) || Empty(wanted) || got!.Value.ValueKind != wanted!.Value.ValueKind)
        {
            Differs(what, path, got?.GetRawText() ?? "nothing", wanted?.GetRawText() ?? "nothing");
            return false;
        }
        var (a, b) = (got.Value, wanted.Value);
        switch (a.ValueKind)
        {
            case JsonValueKind.Object:
                var names = a.EnumerateObject().Select(x => x.Name).Union(b.EnumerateObject().Select(x => x.Name)).Where(n => !Skipped.Contains(n));
                foreach (string name in names)
                {
                    if (LegacyField(path, name, b)) continue;
                    if (!Same(what, a.TryGetProperty(name, out var x) ? x : null, b.TryGetProperty(name, out var y) ? y : null, path + "." + name))
                        return false;
                }
                return true;
            case JsonValueKind.Array:
                if (a.GetArrayLength() != b.GetArrayLength())
                {
                    Differs(what, path + " length", a.GetRawText(), b.GetRawText());
                    return false;
                }
                for (int i = 0; i < a.GetArrayLength(); i++)
                    if (!Same(what, a[i], b[i], $"{path}[{i}]")) return false;
                return true;
            case JsonValueKind.Number when a.GetDouble() == b.GetDouble():
            case JsonValueKind.String when a.GetString() == b.GetString():
            case JsonValueKind.True:
                leaves++;
                return true;
            default:
                Differs(what, path, a.GetRawText(), b.GetRawText());
                return false;
        }
    }

    static JsonElement Json(object? value) => JsonSerializer.SerializeToElement(value);

#if DUELFRAME_DESKTOP
    // The bridge may emit the frame at "earlier", before the step's
    // matching "request". Preserve the schema of that exact request.
    internal static bool HasPileNames(JsonElement ops, int start, int me)
    {
        for (int i = start; i < ops.GetArrayLength(); i++)
        {
            var op = ops[i];
            if (op[0].GetString() != "request" || op[1].GetInt32() != me || !op[2].GetBoolean()) continue;
            return op[3].ValueKind == JsonValueKind.Object
                && op[3].TryGetProperty("facts", out var facts) && facts.ValueKind == JsonValueKind.Object
                && facts.TryGetProperty("pile_names", out _);
        }
        return false;
    }
#endif

    static void Tick(Side side)
    {
        Traced.Me = side.Me;
        side.Now += 100;
        side.Bridge!.Tick(side.Game, side.Worker, true, side.Now);
    }

    // Ticks of the bridge until it asks the service or answers the engine itself.
    static void Ensure(Side side)
    {
        for (int i = 0; i < 4 && side.Open == null && side.Quiet == null && Traced.Done.Count == 0; i++) Tick(side);
    }

    // One duel. bridged: through Bridge.Effect and Bridge.Tick, as the client drives the plugin, with the driver's
    // answers as the service's; else Game.Capture, Told and Game.Submit called as the driver calls its own.
    static void Game(string path, bool bridged)
    {
        using var file = new StreamReader(new GZipStream(File.OpenRead(path), CompressionMode.Decompress));
        var head = JsonDocument.Parse(file.ReadLine()!).RootElement;
        if (head.GetProperty("facts").GetInt32() != Told.Version) throw new InvalidDataException($"{path}: other facts than {Told.Version}");
        var dealt = head.GetProperty("dealt").EnumerateArray().Select(x => x.GetInt32()).ToArray();
        var sides = new[] { 0, 1 }.Select(me => new Side { Me = me }).ToArray();
#if DUELFRAME_DESKTOP
        using var capture = CaptureDirectory == null ? null : new StreamWriter(new GZipStream(
            File.Open(Path.Combine(CaptureDirectory, Path.GetFileName(path)), FileMode.CreateNew),
            CompressionLevel.Fastest));
#endif
        foreach (var side in sides)
        {
#if DUELFRAME_DESKTOP
            side.Game.DesktopMode = Traced.Room ? "room" : "solo";
#endif
            side.Told = new Told(side.Game, side.Me) { Dealt = dealt };
            if (!bridged) continue;
            side.Bridge = new Bridge(side.Said.Add, r =>
            {
#if DUELFRAME_DESKTOP
                capture?.WriteLine(JsonSerializer.Serialize(new { seat = side.Me, request = r }));
#endif
                if (!r.armed)
                {
                    if (r.facts != null) side.Quiet = r;
                    return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null));
                }
                var reply = new TaskCompletionSource<Bridge.Reply?>();
                side.Open = (r, reply);
                return reply.Task;
            }, stableMs: 0, materialLocal: true, told: side.Told);
        }
        Traced.Strict = !bridged;
        int step = 0;
        while (file.ReadLine() is string line)
        {
            Traced.ExpectedFields(default);
            using var doc = JsonDocument.Parse(line);
            Traced.Calls = doc.RootElement.GetProperty("calls").EnumerateObject().ToDictionary(x => x.Name, x => x.Value);
            Traced.Done.Clear();
            foreach (var side in sides) side.Quiet = null;
            Side? asked = null;
            bool answered = false, compare = false, position = false, list = false, client = false;
            var did = new List<JsonElement>();
            step++;
            var ops = doc.RootElement.GetProperty("ops");
            for (int opIndex = 0; opIndex < ops.GetArrayLength(); opIndex++)
            {
                var op = ops[opIndex];
                string kind = op[0].GetString()!;
#if DUELFRAME_DESKTOP
                if (kind is "earlier" or "request")
                {
                    int me = op[1].GetInt32();
                    sides[me].Told.PileNames = HasPileNames(ops, opIndex, me);
                }
#endif
                where = $"{Path.GetFileName(path)} step {step} {kind}";
                if (kind == "event")
                {
                    string view = op[1].GetString()!;
                    int a = op[2].GetInt32(), b = op[3].GetInt32(), c = op[4].GetInt32(), who = op[5].GetInt32();
                    bool asks = view is "WaitInput" or "RunDialog" or "RunList";
                    foreach (var side in sides)
                    {
                        Traced.Me = side.Me;
                        var prompt = asks && who == side.Me ? new Game.Prompt(view, a, b, c) : null;
                        if (prompt != null)
                        {
                            side.Prompt = prompt;
                            side.Worker.Show(prompt);
                        }
                        // The client tells its seat of the other seat's list, and of no other prompt of the other's.
                        if (bridged && (!asks || prompt != null || view == "RunList")) side.Bridge!.Effect(view, a, b, c);
                        else side.Told.Event(view, a, b, c, prompt);
                    }
                    Count("events");
                }
                else if (kind == "earlier")
                {
                    asked = sides[op[1].GetInt32()];
                    Traced.Me = asked.Me;
                    if (bridged)
                    {
                        Ensure(asked);
                        if (Traced.Done.Count > 0 && asked.Prompt is { Name: "WaitInput", A: 7 }) Count("zones answered from before");
                    }
                    else asked.Placed = asked.Told.Open(asked.Prompt!);
                    var first = asked.Told.Asked!;
                    Count("prompts");
                    if (first.Real != null) Count("questions asked first");
                    Same("first", first.Real == null ? null : Json(new object[] { first.Name, first.A, first.B, first.C }), op[2], "");
                }
                else if (kind == "request" && bridged)
                {
                    var side = sides[op[1].GetInt32()];
                    if (!op[2].GetBoolean())
                    {
                        Tick(side);
#if DUELFRAME_DESKTOP
                        if (op[3].ValueKind == JsonValueKind.Object)
                        {
                            foreach (var ev in op[3].GetProperty("events").EnumerateArray())
                            {
                                if (ev.GetProperty("name").GetString() != "Outcome") continue;
                                var final = side.Game.FinalBoard();
                                Same("terminal", Json(final), op[3].GetProperty("frame").GetProperty("board"), "board");
                                side.Bridge!.End(ev.GetProperty("result").GetString(), ev.GetProperty("finish").GetInt32(), final);
                                side.Bridge.Close();
                                Count("terminal boards");
                            }
                        }
#endif
                        continue;
                    }
                    asked = side;
                    Ensure(side);
                    // Copies of one material are answered by the bridge, which then tells what was asked.
                    bool copies = Traced.Done.Count > 0;
                    if ((side.Open?.request ?? side.Quiet) is not Bridge.Request request)
                    {
                        Differs("asked", "", "no request", Cut(op[3].GetRawText()));
                        continue;
                    }
                    Count(copies ? "copies answered" : side.Open == null ? "requests with nothing to ask" : "requests that ask");
                    var got = Json(new { request.frame, armed = request.armed && request.frame.choices.Count > 0, request.facts });
                    bool same = true;
                    foreach (string part in copies ? new[] { "frame", "facts" } : new[] { "frame", "armed", "facts" })
                        same &= Same("asked", got.GetProperty(part), op[3].GetProperty(part), part);
                    if (!same) Count("requests that ask and differ");
                }
                else if (kind == "request")
                {
                    var side = sides[op[1].GetInt32()];
                    bool armed = op[2].GetBoolean();
                    Traced.Me = side.Me;
                    var prompt = armed ? side.Told.Asked : null;
                    var sample = side.Game.Capture(side.Worker, prompt, side.Told);
                    Dictionary<string, object?>? facts = null;
                    if (armed)
                    {
                        long end;
                        Traced.ExpectedFields(op[3]);
                        try { (facts, end) = side.Told.Facts(sample.Frame.board, sample.Frame.choices); }
                        finally { Traced.ExpectedFields(default); }
                        side.Told.Heard(end);
                        side.Frame = sample.Frame;
                        asked = side;
                    }
                    if (op[3].ValueKind == JsonValueKind.Null) continue;
                    Count(armed ? "requests that ask" : "requests that tell");
                    var got = Json(new { frame = sample.Frame, armed = armed && sample.Frame.choices.Count > 0, facts });
                    bool same = true;
                    foreach (string part in new[] { "frame", "armed", "facts" })
                        same &= Same(armed ? "asked" : "told", got.GetProperty(part), op[3].GetProperty(part), part);
                    if (!same) Count(armed ? "requests that ask and differ" : "requests that tell and differ");
                }
                else if (kind == "answer" && bridged)
                {
                    var side = asked!;
                    answered = true;
                    Count("answers");
                    if (side.Open is not var (request, reply))
                    {
                        Differs("answer", "", "no request to answer", op.GetRawText());
                        continue;
                    }
                    side.Open = null;
                    var row = request.frame.choices[op[1].GetInt32()];
#if DUELFRAME_DESKTOP
                    capture?.WriteLine(JsonSerializer.Serialize(new { seat = side.Me, request.seq, answer = op[1].GetInt32() }));
#endif
                    // A declared name and a list that is left go through the client's own buttons.
                    client = request.frame.window == "RunList" && (request.frame.subtype >= 140 || row.api == "pass");
                    reply.SetResult(new(request.duel, request.seq, op[1].GetInt32()));
                    try { Tick(side); }
                    catch (Exception e) when (client) { _ = e; }
                }
                else if (kind == "answer")
                {
                    var side = asked!;
                    Traced.Me = side.Me;
                    var row = side.Frame!.choices[op[1].GetInt32()];
                    var first = side.Told.Asked!.Real;
                    answered = true;
                    Count("answers");
                    if (side.Told.Answer(row) is Game.Choice submit)
                        compare = Submit(side, submit, first ?? side.Told.Asked!, ref position, ref list);
                }
                else if (kind == "submit" && !answered && asked != null && !bridged)
                {
                    // An answer no seat chose: the zone chosen before the position, or copies of one material.
                    var side = asked;
                    Traced.Me = side.Me;
                    var row = op[3];
                    if (side.Placed is Game.Choice zone)
                    {
                        Count("zones answered from before");
                        Same("zone", Json(new { zone.api, zone.args }), Json(new { api = row.GetProperty("api"), args = row.GetProperty("args") }), "");
                        compare = Submit(side, zone, side.Prompt!, ref position, ref list);
                        side.Placed = null;
                    }
                    else if (side.Frame?.selection?.copies is Game.Copies copies && side.Frame.choices.Count > 0)
                    {
                        Count("copies answered");
                        var answer = copies.answer;
                        var args = answer.api == "multi" ? answer.args : answer.args.Take(1).ToArray();
                        Same("copies", Json(new { answer.api, args }), Json(new { api = row.GetProperty("api"), args = row.GetProperty("args") }), "");
                    }
                }
                else if (kind == "do") did.Add(op);
            }
            if (bridged && asked != null)
            {
                // A menu without rows, which the driver answered itself: the service declines.
                if (asked.Open is var (request, reply))
                {
                    asked.Open = null;
                    reply.SetResult(new(request.duel, request.seq, null));
                }
                var prompt = asked.Prompt!;
                list = prompt.Name == "RunList";
                position = prompt.Name == "RunDialog" && prompt.A == 10;
                compare = !client && (Traced.Done.Count > 0 || answered);
            }
            if (!compare) continue;
            where = $"{Path.GetFileName(path)} step {step} done";
            Count("answers submitted");
            var wanted = did.Select(x => x.EnumerateArray().Skip(1).Select(y => y.GetRawText()).ToList()).ToList();
            // A list is decided with a result before its index, which the client's own calls see to: 1 for its one card,
            // and for several how many are taken, the number its index then is (0 where none of its cards is taken).
            bool decided = list && wanted.Count > 1 && wanted[0].Count == 2 && wanted[0][0] == "\"DuelDlgSetResult\"";
            if (decided && (wanted[0][1] == "1" || wanted[^1].SequenceEqual(new[] { "\"DuelListSetIndex\"", wanted[0][1] }))) wanted.RemoveAt(0);
            var done = Traced.Done.Select(x => x.Select(y => JsonSerializer.Serialize(y)).ToList()).ToList();
            // A position is answered through the client's panel: only that it was, and with which row.
            if (position && done.Count == 1 && wanted.Count == 1) done[0][1] = wanted[0][1];
            string gotText = string.Join(" ", done.Select(x => string.Join(",", x))), wantedText = string.Join(" ", wanted.Select(x => string.Join(",", x)));
            if (gotText != wantedText) Differs("done", "", gotText, wantedText);
        }
    }

    // The client's calls for a row, where they are the engine's own and not a press of a button on a list.
    static bool Submit(Side side, Game.Choice row, Game.Prompt prompt, ref bool position, ref bool list)
    {
        string window = prompt.Name;
        int subtype = window == "RunList" ? prompt.B : prompt.A;
        list = window == "RunList";
        position = window == "RunDialog" && subtype == 10;
#if DUELFRAME_DESKTOP
        if (Traced.Room && row.api != "draw")
        {
            var live = new Game.Prompt(prompt.Name, prompt.A, prompt.B, prompt.C);
            var captured = side.Game.Capture(side.Worker, live);
            var request = new Exchange.Command(1, window, live.A, live.B, live.C, row);
            var command = JsonSerializer.Deserialize<Exchange.Command>(JsonSerializer.Serialize(request))!;
            var actual = Exchange.Match(command, live, captured.Frame);
            if (!captured.Ready || actual == null)
            {
                Differs("desktop", $"{window}/{subtype}", JsonSerializer.Serialize(captured.Frame.choices), JsonSerializer.Serialize(row));
                return false;
            }
            Count("matched live commands");
            row = actual;
        }
#endif
        if (list && (subtype >= 140 || row.api == "pass")) return false;
        try { side.Game.Submit(row, side.Worker, window, subtype); }
        catch (Exception e) { Differs("submit", "", e.GetBaseException().Message, JsonSerializer.Serialize(row)); }
        return true;
    }

    public static int Run(string[] paths, bool bridged)
    {
        Counts.Clear();
        Differences.Clear();
        Examples.Clear();
        Traced.Missed.Clear();
        leaves = 0;
        foreach (string path in paths)
        {
            try { Game(path, bridged); Count("games"); }
            catch (Exception e)
            {
                Count("games that failed");
                Console.WriteLine($"{where}: {e}");
            }
        }
        Console.WriteLine(bridged ? "through the bridge" : "direct");
        foreach (var (what, n) in Counts) Console.WriteLine($"{what}: {n}");
        Console.WriteLine($"values compared and the same: {leaves}");
        foreach (var (name, n) in Traced.Missed) Console.WriteLine($"call the driver did not make: {name} {n}");
        foreach (var (what, n) in Differences) Console.WriteLine($"differs: {what} {n}");
        foreach (string example in Examples.Take(60)) Console.WriteLine(example);
        bool ok = Differences.Count == 0 && Traced.Missed.Count == 0 && !Counts.ContainsKey("games that failed") && Counts.ContainsKey("games");
        Console.WriteLine(ok ? "Replay checks passed" : "Replay checks FAILED");
        return ok ? 0 : 1;
    }
}
