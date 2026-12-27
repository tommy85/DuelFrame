using MirrorForce.MD;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Text.Json;
using Il2CppYgomGame.Duel;

static class Fake
{
    public enum Command { Attack = 0, Summon = 4, SummonSp = 2, Action = 3, Decide = 12, Draw = 13, Surrender = 11, Look = 1 }
    public enum Phase { Main = 2, Battle = 3, End = 5 }
    public struct Basic { public int Atk, Def; public short Level; public byte Rank; }
    public static bool InputNow => false;
    // What Game.State reads of the engine by the client's names (0.1.26): the thread's wait and the two queues between
    // the threads; the client's own kind of queue counts itself, and may fail as it is asked.
    public static bool isBusyCheck = true;
    public static Queue<int>? ToEngineQueue = new(new[] { 1, 2 });
    public sealed class Blocking
    {
        public bool Fails;
        public int Count => Fails ? throw new InvalidOperationException("the queue") : 3;
    }
    public static Blocking ToMainQueue = new();
    public static string CachedGameMode { get; set; } = "SoloSingle";
    public static bool Replay;
    public static bool IsReplayMode() => Replay;
    public static int Myself() => 1;
    public static bool IsMyself(int p) => p == 1;
    public static bool BothHuman;
    public static bool IsHuman(int p) => p == 1 || BothHuman;
    public static int TurnPlayer = 1;
    public static int WhichTurnNow() => TurnPlayer;
    public static Phase CurrentPhase = Phase.Main;
    public static Phase GetCurrentPhase() => CurrentPhase;
    public static int CurrentStep, DamageStep;
    public static int GetCurrentStep() => CurrentStep;
    public static int GetCurrentDmgStep() => DamageStep;
    public static int GetTurnNum() => 2;
    public static int GetLP(int p) => 8000;
    public static int Instance = 700;
    // Xyz materials under the monster in zone 0: the local player's (face-up)
    // and the opponent's (face-down, never to be read).
    public static int[] Materials = Array.Empty<int>();
    public static int OpponentMaterials;
    public static int GetCardNum(int p, int z) => z switch
    {
        15 => 35,
        13 => p == 1 ? 1 : 5,
        14 => p == 0 ? 15 : ExtraCount,
        16 => p == 1 ? GraveCount : 1,
        0 => 1 + (p == 1 ? Materials.Length : OpponentMaterials),
        _ => 0
    };
    public static bool GetCardFace(int p, int z, int i) => z == 16 || z == 0 && p == 1;
    public static bool GetCardTurn(int p, int z, int i) => false;
    public static int GetCardID(int p, int z, int i)
    {
        if (z == 15 || (p == 0 && z != 16)) throw new Exception("private ID queried");
        if (z == 0 && i > 0) return Materials[i - 1];
        return z == 13 ? 12950 : z == 14 ? 6000 + i : z == 16 && i > 0 ? 5000 + i : 4041;
    }
    public static int GetCardUniqueID(int p, int z, int i) =>
        z == 13 ? Instance : z == 0 && i > 0 ? 9100 + i : z == 16 && i > 0 ? 9200 + p * 10 + i
        : z == 14 ? 9300 + i : p * 50 + z + 10;
    // The local graveyard: GraveCount cards, slot 0 is 4041 (uid 76), slot i > 0 is 5000 + i.
    public static int GraveCount = 1;
    // The local Extra Deck: ExtraCount face-down cards, slot i is 6000 + i (uid 9300 + i).
    public static int ExtraCount;
    public static void GetCardBasicVal(int p, int z, int i, ref Basic b)
        => b = new Basic { Atk = 2500, Def = 2100, Level = 7, Rank = 0 };
    public static int GetThisCardOverlayNum(int p, int z) => 0;
    public static int Step;
    public static uint ComGetCommandMask(int p, int z, int i)
    {
        if (z == 16) GraveQueries.Add((p, i));
        if (z == 14) ExtraQueries.Add((p, i));
        return Step switch
        {
            1 when z == 15 => 1u << 13,
            5 when z == 13 => 1u << 3,
            7 when p == 1 && z == 3 => 1u << 12,
            8 when p == 0 && z == 0 => 1u << 12,
            0 when z == 13 => 0x812u,
            4 when GraveAction && p == 1 && z == 16 && i <= 1 => 1u << 3,
            9 when p == 1 && z == 16 => GraveMasks.GetValueOrDefault(i),
            10 when p == 1 && z == 14 => ExtraMasks.GetValueOrDefault(i),
            11 when p == 1 && z == 0 => 1u,
            11 when p == 1 && z == 13 => 1u << 3,
            _ => 0
        };
    }
    // In WaitInput 4 the local GY card's mask offers Action (else Look only):
    // the zone entry (0) and slot 0 (1), as MD numbers graveyard commands.
    public static bool GraveAction;
    // Step 9: the local graveyard's masks by command index.
    public static Dictionary<int, uint> GraveMasks = new();
    public static List<(int p, int i)> GraveQueries = new();
    // Step 10: the local Extra Deck's masks by command index.
    public static Dictionary<int, uint> ExtraMasks = new();
    public static List<(int p, int i)> ExtraQueries = new();
    // Step 11 (Battle Phase): the local monster in zone 0 may attack, the hand
    // card may be activated. MD's attack-target mask of each attacker asked.
    public static int AttackMask;
    public static List<(int p, int z)> AttackQueries = new();
    public static int GetAttackTargetMask(int p, int z)
    {
        AttackQueries.Add((p, z));
        return AttackMask;
    }
    public static uint PhaseMask = 0;
    public static uint ComGetMovablePhase() => PhaseMask;
    public static void ComMovePhase(Phase phase)
    {
        if (phase != Phase.End) throw new Exception("wrong phase");
        Calls++;
    }
    public static int Calls;
    public static (int, int, int, Command) LastCommand;
    public static void ComDoCommand(int p, int z, int i, Command cmd)
    {
        if ((p, z, i, cmd) is not ((1, 13, 0, Command.Summon) or (1, 15, 0, Command.Draw)
            or (1, 3, 0, Command.Decide) or (0, 0, 0, Command.Decide) or (1, 16, >= 0, Command.Action)
            or (1, 14, >= 0, Command.SummonSp) or (1, 0, 0, Command.Attack)))
            throw new Exception("wrong command");
        LastCommand = (p, z, i, cmd);
        Calls++;
    }
    public static bool LastCancel;
    public static void ComCancelCommand(bool decide) => LastCancel = decide;
    public static uint DialogGetPosMaskOfThisSummon() => 5;
    // Select items as MD lists them: text id, enabled, default (MD's back entry).
    public static (int text, bool enabled, bool fallback)[] Items =
        { (990, false, false), (990, false, false), (990, true, false) };
    public static int MixCard;
    public enum Mix { AddString, InsCard }
    public static int DialogGetMixNum() => MixCard > 0 ? 2 : 0;
    public static Mix DialogGetMixType(int i) => i == 0 ? Mix.AddString : Mix.InsCard;
    public static int DialogGetMixData(int i) => i == 0 ? 327 : MixCard;
    public static int DialogGetSelectItemNum() => Items.Length;
    public static bool DialogGetSelectItemEnable(int i) => Items[i].enabled;
    public static int DialogGetSelectItemStr(int i) => Items[i].text;
    public static bool DialogGetSelectItemDefault(int i) => Items[i].fallback;
    public static uint Expected = 2;
    public static void DialogSetResult(uint value)
    {
        if (value != Expected) throw new Exception("wrong enabled item");
        Calls++;
    }
    public static bool Multi;
    public static (int min, int max)? Bounds;
    public static int[]? ListUids;
    public static bool ListIsMultiMode() => Multi;
    public static int ListGetSelectMin() => Bounds?.min ?? (Multi ? 2 : 1);
    public static int ListGetSelectMax() => Bounds?.max ?? (Multi ? 2 : 1);
    public static int[]? ListIds;
    public static int ListGetItemMax() => ListIds?.Length ?? ListUids?.Length ?? (Multi ? 3 : 1);
    public static int ListGetItemID(int i) => ListIds?[i] ?? 4007;
    public static List<int>? Submitted;
    public static void ListSendSelectMulti(int n, List<int> items)
    {
        if (n != items.Count || Submitted != null) throw new Exception("invalid multi submission");
        Submitted = items;
    }
    public static int ListGetItemAttribute(int i) => 8;
    public static int ListGetItemUniqueID(int i) => ListUids?[i] ?? new[] { 76, 60, Instance }[i];
    public static void ListSendIndex(int i)
    {
        if (i != 0) throw new Exception("wrong list item");
        Calls++;
    }
}

static class Steam290
{
    public static string CachedGameMode => "SoloSingle";
    public static bool IsReplayMode() => false;
    public static int Myself() => 1;
    public static bool IsMyself(int p) => p == 1;
    public static bool IsHuman(int p) => p == 1;
    public static bool Checked;
    public static void ComDoCommand(int player, int position, int index, Fake.Command commandId, bool checkCommand = true)
    {
        Checked = checkCommand && (player, position, index, commandId) == (1, 13, 0, Fake.Command.Summon);
    }
}

class Worker
{
    public Worker duelHUD => this;
    // What Game.State reads of the worker and of its list by the client's names (0.1.26).
    public string prevViewType = "CardMove";
    public int step = 3;
    public List<int> runEffectParams = new() { 1, 2, 3, 4 };
    public bool inputting { get; set; }
    public Worker goManager => this;
    // As the client has it (DuelGameObjectManager): with a card to leave out, and a second form by a kind of effect.
    public bool Playing = true;
    public bool IsCardEffectPlaying(Worker? excludeCard) => excludeCard == null ? Playing : throw new Exception("a card left out");
    public bool IsCardEffectPlaying(Type type, Worker? excludeCard) => throw new Exception("asked by a kind of effect");
    public bool m_Open { get; set; } = true;
    public bool m_Opening { get; set; }
    public bool m_Closing { get; set; } = true;
    public bool m_IsWaitInput { get; set; }
    public List<int> m_SelectedList { get; set; } = new() { 5 };
    public bool ButtonsThrow;
    public bool isCancelButtonActivated => ButtonsThrow ? throw new Exception("button not read") : currentActType is 4 or 5;
    public bool NoDecide;
    public bool isDecisionButtonActivated => ButtonsThrow ? throw new Exception("button not read") : currentActType == 9 && !NoDecide;
    public string currentViewType = "WaitInput";
    public bool inputAvailable = true;
    public bool isInputViewType { get; set; }
    public Worker cardSelectionList => this;
    public bool IsActive { get; set; }
    public Worker selectStandOperation => this;
    public Worker cardCommandEx => this;
    public bool activate { get; set; } = true;
    public string standType { get; set; } = "FaceAttackBackDefense";
    public enum Stand { FrontAtk, FrontDef, BackDef }
    public static uint GetCommandExToResultParam(Stand stand) => (uint)stand + 1;
    public Worker m_CloseButton => this;
    // A second list button (e.g. Decide) shown next to Close.
    public bool DecideShown;
    public Worker? m_DecideButton => DecideShown ? this : null;
    public bool isOpening { get; set; }
    public Worker gameObject => this;
    public bool activeInHierarchy => IsActive;
    public int Clicks;
    // The panel's place that was selected, whether the panel marks it (false: a panel that does not), and the card of
    // the item that was marked when the panel was confirmed.
    public int SelectedName = -1;
    public bool Marks = true;
    public Func<int, int, bool>? Marking;  // which items a panel of another kind marks: (item, the place selected)
    public int Declared;
    public void SelectIndex(int i)
    {
        SelectedName = i;
        for (int k = 0; k < m_GroupedDataList.Count; k++)
            m_GroupedDataList[k].selectted = Marking?.Invoke(k, i) ?? (Marks && k == i);
    }
    public int Decides;
    public void OnDecide()
    {
        Decides++;
        Declared = m_GroupedDataList?.FirstOrDefault(x => x.selectted)?.cardid ?? 0;
    }
    // MD's CheckTiming list: CardSelectionList.m_ListType and its items.
    public string m_ListType { get; set; } = "NoramlList";
    public List<ListItem> m_GroupedDataList { get; set; } = new();
    public bool SelectFails;
    public int SelectedUid;
    public bool SelectCardByUniqueId(int uid)
    {
        if (SelectFails || !m_GroupedDataList.Any(x => x.uniqueid == uid)) return false;
        SelectedUid = uid;
        return true;
    }
    public void Click() => Clicks++;
    public Action onClickCancelButton => Click;
    public Action onClickDecisionButton => Click;
    public int currentActType = 2;
    // MD's result dialogs (RunEffectWorker.pullDownDialog, diceDialog, coinDialog).
    public object? pullDownDialog { get; set; }
    public object? diceDialog { get; set; }
    public object? coinDialog { get; set; }
}

// An item of the client's selection panel (ListCardData): for a name to declare, its card and its place in the engine's list.
sealed record ListItem(int uniqueid, int cardid = 0, int listIndexForEngine = 0)
{
    public bool selectted { get; set; }
}

// MD's pull-down and dice dialogs as the 0.1.12 export reads them. Every
// input method throws: the export must only read.
sealed class FakeDialog
{
    public FakeCallback? resultCallback { get; set; }
    public int selectNum { get; set; } = 1;
    public List<int> result { get; set; } = new();
    public List<string> selectionList { get; set; } = new();
    public FakeText textMessage { get; set; } = new("");
    public FakeButton decideButton { get; set; } = new();
    public bool isShowing { get; set; } = true;
    public bool isOpening { get; set; }
    public FakeDialog gameObject => this;
    public bool activeInHierarchy => isShowing;
    public void Select(int index) => throw new Exception("export selected an item");
    public void SelectItem(int index) => throw new Exception("export selected an item");
    public void SelectDecideButton() => throw new Exception("export pressed OK");
    public void SetResult(int result, int index) => throw new Exception("export set a result");
}

// MD's coin dialog: its result is a Result value, not a list.
sealed class FakeCoinDialog
{
    public FakeCallback? resultCallback { get; set; }
    public string result { get; set; } = "Front";
    public FakeText textMessage { get; set; } = new("");
    public bool isShowing { get; set; } = true;
    public void SetResult(int result) => throw new Exception("export set a result");
}

// A dialog whose fields cannot be read.
sealed class ThrowingDialog
{
    public object resultCallback => throw new InvalidOperationException("getter failed");
}

// An Il2Cpp delegate: m_target is the closure or task its method belongs to.
sealed record FakeCallback(object? m_target);
sealed record FakeText(string text);
sealed class FakeButton
{
    public bool interactable { get; set; }
    public FakeButton gameObject => this;
    public bool activeInHierarchy => true;
    public void Click() => throw new Exception("export clicked");
}

class Smoke
{
    static void Assert(bool value) { if (!value) throw new Exception("check failed"); }
    static readonly Game game = new(typeof(Fake));
    static readonly Worker worker = new();

    // Check the built observer without loading any managed game dependencies.
    static void CheckObserver(string path)
    {
        using var file = File.OpenRead(path);
        using var pe = new PEReader(file);
        var md = pe.GetMetadataReader();
        var types = md.TypeDefinitions.Select(h => md.GetString(md.GetTypeDefinition(h).Name)).ToHashSet();
        var methods = md.MethodDefinitions.Select(h => md.GetString(md.GetMethodDefinition(h).Name)).ToHashSet();
        Assert(types.Contains("Game") && types.Contains("Plugin") && !types.Contains("Bridge"));
        Assert(methods.Contains("Capture") && methods.Contains("Signatures") && !methods.Contains("Submit"));
        Assert(!md.AssemblyReferences.Any(h => md.GetString(md.GetAssemblyReference(h).Name) == "System.Net.Http"));
        Console.WriteLine("Observer assembly isolation passed");
    }

    static void Main(string[] args)
    {
        if (args.Length == 2 && args[0] == "--check-observer")
        {
            CheckObserver(args[1]);
            return;
        }
        if (args.Length > 1 && args[0] is "replay" or "replay-bridge" or "replay-over" or "replay-bridge-over")
        {
            Bench.Over = args[0].EndsWith("-over");  // with neither button of the HUD active in a choice of cards
            Environment.Exit(Replay.Run(args[1..], args[0].StartsWith("replay-bridge")));
            return;
        }
        new Game(typeof(Steam290)).Submit(new Game.Choice("command", new[] { 1, 13, 0, 4 }));
        Assert(Steam290.Checked);
        if (args.Contains("--http"))
        {
            var wire = new Bridge(Console.WriteLine);
            wire.Effect("WaitInput", 2, 0);
            for (int i = 0; i < 80 && Fake.Calls == 0; i++)
            {
                wire.Tick(game, worker, true, Environment.TickCount64);
                Thread.Sleep(25);
            }
            Assert(Fake.Calls == 1);
            wire.Tick(game, worker, true, Environment.TickCount64);
            Thread.Sleep(150);
            Console.WriteLine("HTTP choice submitted exactly once");
            return;
        }
        var frame = game.Capture(worker, new("WaitInput", 2, 0)).Frame;
        Assert(frame.board.cards.Count == 5 && frame.board.cards.Single(c => c.player == 0 && c.locate == 0).card_id == 0);
        Assert(frame.choices.Count == 1 && frame.choices[0].api == "command");
        Assert(!JsonSerializer.Serialize(frame).Contains("700"));
        var stable = new List<Bridge.Request>();
        var timed = new Bridge(Console.WriteLine, r =>
        {
            stable.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null));
        });
        timed.Effect("WaitInput", 2, 0);
        timed.Tick(game, worker, true, 0);
        timed.Tick(game, worker, true, 250);
        Assert(stable.Count == 1 && !stable[0].armed);
        timed.Tick(game, worker, true, 350);
        Assert(stable.Count == 2 && stable[1].armed);
        foreach (string test in new[]{"changedUid","newEvent","wrongDuel","wrongSeq","negative","large",
                                       "expired","manual","disarm","inputClosed","valid"})
        {
            Fake.Calls = 0;
            var b = new Bridge(Console.WriteLine, r => Task.FromResult<Bridge.Reply?>(new(
                  test == "wrongDuel" ? "other" : r.duel, test == "wrongSeq" ? 2 : r.seq,
                  test == "negative" ? -1 : test == "large" ? 1 : 0)), stableMs: 0);
            b.Effect("WaitInput", 2, 0);
            b.Tick(game, worker, true, 100);
            if (test == "changedUid") Fake.Instance++;
            if (test == "newEvent") b.Effect("WaitInput", 2, 0);
            if (test == "manual") b.ManualInput();
            worker.inputAvailable = test != "inputClosed";
            b.Tick(game, worker, test != "disarm", test == "expired" ? 8100 : 200);
            Assert(Fake.Calls == (test == "valid" ? 1 : 0));
            if (test == "valid")
            {
                for (int i = 0; i < 10; i++) b.Tick(game, worker, true, 300 + i);
                Assert(Fake.Calls == 1);
            }
            worker.inputAvailable = true;
        }
        Fake.PhaseMask = 1u << 5;
        game.Submit(game.Capture(worker, new("WaitInput", 2, 0)).Frame.choices.Single(c => c.api == "phase"));
        worker.currentViewType = "RunDialog";
        game.Submit(game.Capture(worker, new("RunDialog", 6, 0)).Frame.choices.Single());
        worker.currentViewType = "RunList";
        Assert(!game.Capture(worker, new("RunList", 0, 7)).Frame.choices.Any());
        game.Submit(game.Capture(worker, new("RunList", 1, 7)).Frame.choices.Single());
        Assert(Fake.Calls == 4);
        var requests = new List<Bridge.Request>();
        var observe = new Bridge(Console.WriteLine, r =>
        {
            requests.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0));
        });
        observe.Effect("RunList", 1, 7);
        observe.Tick(game, worker, false, 0);
        observe.Tick(game, worker, false, 100);
        observe.Effect("DuelEnd", 0, 0);
        observe.Close();
        Assert(Fake.Calls == 4 && requests.Count == 2 && !requests.Last().armed);
        Assert(requests.Last().events.Select(e => e.name).SequenceEqual(new[] { "DuelEnd", "Detached" }));
        TestSteps();
        foreach (string mode in new[] { "Room", "Replay", "Audience" })
        {
            Fake.CachedGameMode = mode;
            Assert(!game.Solo && !game.Rank);
            AssertSubmissionRejected();
        }
        foreach (string mode in new[] { "Rank", "RankSingle" })
        {
            Fake.CachedGameMode = mode;
            Fake.Replay = false;
            Fake.BothHuman = true;
            Fake.Multi = false;
            Fake.Step = 0;
            Fake.Calls = 0;
            Fake.TurnPlayer = 1;
            Fake.PhaseMask = 1u << 5;
            var rankWorker = new Worker { currentViewType = "WaitInput", currentActType = 2 };
            Assert(!game.Solo && game.Rank);
            // The Solo build recognises Rank but never reads or acts in it.
            bool refused = false;
            try { game.Capture(rankWorker, new("WaitInput", 2, 0)); }
            catch (InvalidOperationException) { refused = true; }
            Assert(refused);
            AssertSubmissionRejected();
            Fake.Replay = true;
            Assert(!game.Rank);
            AssertSubmissionRejected();
            Fake.Replay = false;
        }
        Fake.CachedGameMode = "SoloSingle";
        Fake.Replay = true;
        AssertSubmissionRejected();
        Fake.Replay = false;
        Fake.BothHuman = true;
        AssertSubmissionRejected();
        Fake.BothHuman = false;
        TestSelect();
        TestTypeSelect();
        TestCardHappen();
        TestMaterials();
        TestConfirmList();
        TestListKept();
        TestTimingList();
        TestGraveCommands();
        TestExtraCommands();
        TestAttackTargets();
        TestDialogExport();
        Console.WriteLine("Solo, projection, menu and stale response checks passed");
        // 0.1.14: the head of a duel of the offline driver (tools/mf_runtime_md_engine_trace.py; 450 steps of seed 36 of
        // library-r5k), run again through the plugin's own code: what it sends and does has to be the driver's.
        var head = new[] { Path.Combine(AppContext.BaseDirectory, "replay-head.jsonl.gz") };
        Assert(Replay.Run(head, false) == 0 && Replay.Run(head, true) == 0);
        // 0.1.25: and with neither button of the HUD active in a choice of cards the rows and the calls are the same. The head
        // of a second duel (160 steps of seed 4 of library-zone2) comes to such a choice that the seat may leave and leaves
        // it (step 148, and two more such choices after it): there the row is the driver's by the engine's flag alone, and
        // the answer goes to the engine as the driver's does. A plugin that throws on a button that is not active, as
        // before 0.1.23, or that does not read the flag, fails the two ways of replaying it with the buttons off. (The
        // head that was here before, 500 steps of another duel, came to such a choice and did not answer it.)
        var heads = new[] { head[0], Path.Combine(AppContext.BaseDirectory, "replay-leave.jsonl.gz") };
        Bench.Over = true;
        try { Assert(Replay.Run(heads, false) == 0 && Replay.Run(heads, true) == 0); }
        finally { Bench.Over = false; }
        Assert(Replay.Run(heads[1..], false) == 0 && Replay.Run(heads[1..], true) == 0);
        Console.WriteLine("Driver replay checks passed");
    }

    // MD's own back entry of a Select is never an option; when one option of
    // the dialog's card is left, the bridge answers it without asking the policy.
    static void TestSelect()
    {
        var w = new Worker { currentViewType = "RunDialog" };
        Fake.MixCard = 16653;
        Fake.Items = new[] { (16653, false, false), (82189, true, false), (428, true, true) };
        var only = game.Capture(w, new("RunDialog", 6, 1)).Frame.choices;
        Assert(only.Count == 1 && only[0].args[0] == 1 && only[0].md_effect == 1);
        Fake.Expected = 1;
        Fake.Calls = 0;
        var asked = new List<Bridge.Request>();
        var bridge = new Bridge(Console.WriteLine, r =>
        {
            asked.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null));
        });
        bridge.Effect("RunDialog", 6, 1);
        for (int tick = 0; tick <= 500; tick += 100) bridge.Tick(game, w, true, tick);
        // 0.1.14: a Select with one option left goes to the service like any other: the plugin answers none itself.
        Assert(Fake.Calls == 0 && asked.Any(r => r.armed && r.frame.choices.Count == 1 && r.facts == null && r.facts_version == 0));
        Assert(asked.All(r => r.events.All(e => e.name != "Submitted")));
        // Several options of the card still go to the policy, tagged with n.
        Fake.MixCard = 15296;
        Fake.Items = new[] { (15296, true, false), (80832, true, false), (146368, true, false) };
        var three = game.Capture(w, new("RunDialog", 6, 259)).Frame.choices;
        Assert(three.Select(c => c.md_effect).SequenceEqual(new int?[] { 0, 1, 2 }));
        // A default item that is no text of the dialog's card is MD navigation.
        Fake.MixCard = 0;
        Fake.Items = new[] { (1150, true, false), (428, true, true) };
        var plain = game.Capture(w, new("RunDialog", 6, 1)).Frame.choices;
        Assert(plain.Single().text_id == 1150 && plain.Single().md_effect == null);
        Fake.Items = new[] { (990, false, false), (990, false, false), (990, true, false) };
        Fake.Expected = 2;
        Console.WriteLine("Select back entry and one-option checks passed");
    }

    // MD's "Select card type." (texts 440-442) goes to the bridge like any
    // other prompt: armed and sent with its rows, answered only with the
    // bridge's row and an ack, and left waiting when the bridge declines. The
    // plugin answers no type row itself (0.1.10).
    static void TestTypeSelect()
    {
        var w = new Worker { currentViewType = "RunDialog" };
        Fake.MixCard = 0;
        Fake.Items = new[] { (440, false, false), (441, true, false), (442, true, false), (428, true, true) };
        var rows = game.Capture(w, new("RunDialog", 6, 0)).Frame.choices;
        Assert(rows.Select(c => c.text_id).SequenceEqual(new[] { 441, 442 }) && rows.All(c => c.md_effect == null));
        Fake.Calls = 0;
        var asked = new List<Bridge.Request>();
        var logged = new List<string>();
        var declined = new Bridge(logged.Add, r =>
        {
            asked.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null));
        }, stableMs: 0);
        declined.Effect("RunDialog", 6, 0);
        for (int tick = 0; tick <= 400; tick += 100) declined.Tick(game, w, true, tick);
        Assert(Fake.Calls == 0 && asked.Count(r => r.armed) == 1);
        Assert(asked.Single(r => r.armed).frame.choices.Select(c => c.text_id).SequenceEqual(new[] { 441, 442 }));
        Assert(asked.All(r => r.events.All(e => e.name != "Submitted")) && logged.Count == 0);
        declined.End("Win", 0);
        Assert(logged.Single() == "Duel end: 0 non-policy answer(s), reason md_material_copies; 0, reason md_confirm_list");
        // The bridge's row is submitted; its ack goes with the next request.
        Fake.Expected = 2;
        var answeredAsked = new List<Bridge.Request>();
        var answered = new Bridge(logged.Add, r =>
        {
            answeredAsked.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 1));
        }, stableMs: 0);
        answered.Effect("RunDialog", 6, 0);
        for (int tick = 0; tick <= 400; tick += 100) answered.Tick(game, w, true, tick);
        Assert(Fake.Calls == 1 && logged.Count == 1);
        long armedSeq = answeredAsked.Single(r => r.armed).seq;
        answered.Close();
        Assert(answeredAsked.Count(r => r.events.Any(e => e.name == "Submitted" && e.choice == 1 && e.request == armedSeq)) == 1);
        Fake.Items = new[] { (990, false, false), (990, false, false), (990, true, false) };
        Fake.Expected = 2;
        Console.WriteLine("Type Select bridge checks passed");
    }

    // CardHappen's first parameter is the packed position, the second the card
    // id; the card is named only if it was visible on the last board.
    static void TestCardHappen()
    {
        var sent = new List<Bridge.Request>();
        var bridge = new Bridge(Console.WriteLine, r =>
        {
            sent.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null));
        });
        var field = new Worker();
        bridge.Tick(game, field, false, 0);
        bridge.Effect("CardHappen", 16402, 4041);
        bridge.Effect("CardHappen", 4041, 999);
        bridge.Tick(game, field, false, 100);
        var named = sent.Last().events.Where(e => e.name == "CardHappen").Select(e => e.card_id);
        Assert(named.SequenceEqual(new int?[] { 4041, null }));
        Console.WriteLine("CardHappen card id checks passed");
    }

    // Face-up Xyz materials (indices >= 1 of a monster zone) are public: a list
    // row naming one carries its card id and no field slot, and materials are
    // never board cards. A list taking one card offers each material card once
    // and maps the choice to its first row. When every row is a copy of one
    // card, or a list taking several repeats one, materialLocal answers the
    // first rows locally, logged and counted as non-policy answers.
    static void TestMaterials()
    {
        var w = new Worker { currentViewType = "RunList" };
        Fake.Multi = true;
        Fake.Bounds = (1, 1);
        Fake.Materials = new[] { 22955, 22954 };
        Fake.OpponentMaterials = 2;
        Fake.ListUids = new[] { 9101, 9102 };
        var distinct = game.Capture(w, new("RunList", 1, 7)).Frame;
        Assert(distinct.choices.Select(c => (c.api, c.args[0], c.card_id))
            .SequenceEqual(new[] { ("pick", 0, 22955), ("pick", 1, 22954) }));
        Assert(distinct.choices.All(c => c.candidate_slot == null && !c.own_deck_candidate));
        Assert(distinct.selection!.copies == null && distinct.board.cards.Count == 5);
        string wire = JsonSerializer.Serialize(distinct);
        Assert(!wire.Contains("9101") && !wire.Contains("9102") && !wire.Contains("copies"));
        // Two copies of one card: a single row; with materialLocal, a local answer.
        Fake.Materials = new[] { 22955, 22955 };
        var same = game.Capture(w, new("RunList", 1, 7)).Frame;
        Assert(same.choices.Count == 1 && same.choices[0].args[0] == 0 && same.choices[0].card_id == 22955);
        Assert(same.selection!.copies!.answer.api == "multi" && same.selection.copies.answer.args.SequenceEqual(new[] { 0 }));
        string sameWire = JsonSerializer.Serialize(same);
        Assert(!sameWire.Contains("copies") && !sameWire.Contains("answer"));
        var logged = new List<string>();
        var asked = new List<Bridge.Request>();
        Fake.Submitted = null;
        var local = new Bridge(logged.Add, r =>
        {
            asked.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0));
        }, stableMs: 0, materialLocal: true);
        local.Effect("RunList", 1, 7);
        for (int tick = 0; tick <= 400; tick += 100) local.Tick(game, w, true, tick);
        Assert(Fake.Submitted!.SequenceEqual(new[] { 0 }) && asked.All(r => !r.armed));
        Assert(logged.Single() == "Non-policy answer, reason md_material_copies: answered locally; "
            + "rows item 0 card 22955, item 1 card 22955; chose items 0; 1 this duel");
        local.End("Win", 0);
        Assert(logged.Last() == "Duel end: 1 non-policy answer(s), reason md_material_copies; 0, reason md_confirm_list");
        // Without the flag the single row goes to the service, which decides it.
        Fake.Submitted = null;
        var plainAsked = new List<Bridge.Request>();
        var plain = new Bridge(logged.Add, r =>
        {
            plainAsked.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0));
        }, stableMs: 0);
        plain.Effect("RunList", 1, 7);
        for (int tick = 0; tick <= 800; tick += 100) plain.Tick(game, w, true, tick);
        Assert(plainAsked.First(r => r.armed).frame.choices.Single().card_id == 22955);
        Assert(Fake.Submitted!.SequenceEqual(new[] { 0 }) && logged.Count == 2);
        // Distinct cards among copies: one row per card, the policy decides.
        Fake.Materials = new[] { 22955, 22955, 22956 };
        Fake.ListUids = new[] { 9101, 9102, 9103 };
        var mixed = game.Capture(w, new("RunList", 1, 7)).Frame;
        Assert(mixed.choices.Select(c => c.args[0]).SequenceEqual(new[] { 0, 2 }) && mixed.selection!.copies == null);
        Fake.Submitted = null;
        var chooser = new Bridge(logged.Add, r => Task.FromResult<Bridge.Reply?>(
            new(r.duel, r.seq, r.frame.choices.Count > 1 ? 1 : 0)), stableMs: 0, materialLocal: true);
        chooser.Effect("RunList", 1, 7);
        for (int tick = 0; tick <= 800; tick += 100) chooser.Tick(game, w, true, tick);
        Assert(Fake.Submitted!.SequenceEqual(new[] { 2 }) && logged.Count == 2);
        // A list taking two cards that repeats one: the first two rows, locally.
        Fake.Bounds = (2, 2);
        var several = game.Capture(w, new("RunList", 1, 7)).Frame;
        Assert(several.choices.Count(c => c.api == "pick") == 3);
        Assert(several.selection!.copies!.answer.args.SequenceEqual(new[] { 0, 1 }));
        Fake.Submitted = null;
        var take = new Bridge(logged.Add, r => Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0)),
            stableMs: 0, materialLocal: true);
        take.Effect("RunList", 1, 7);
        for (int tick = 0; tick <= 400; tick += 100) take.Tick(game, w, true, tick);
        Assert(Fake.Submitted!.SequenceEqual(new[] { 0, 1 }));
        Assert(logged.Last() == "Non-policy answer, reason md_material_copies: answered locally; "
            + "rows item 0 card 22955, item 1 card 22955, item 2 card 22956; chose items 0,1; 1 this duel");
        Fake.Multi = false;
        Fake.Bounds = null;
        Fake.Materials = Array.Empty<int>();
        Fake.OpponentMaterials = 0;
        Fake.ListUids = null;
        Fake.Submitted = null;
        Console.WriteLine("Xyz material list checks passed");
    }

    // MD's confirm list (RunList type 5) shows cards and waits for its own End
    // button; the CardUpdate right after it clears the prompt, so the frame has
    // no window and the service no prompt. With confirmLocal the bridge presses
    // that button after 1.5 s, only for the local seat's list that takes no
    // card and shows one button. Anything else stays open, i.e. a stall.
    static void TestConfirmList()
    {
        var w = new Worker { currentViewType = "RunList", IsActive = true };
        Fake.Bounds = (0, 0);
        Fake.ListUids = new[] { 9201, 9202, 9203 };
        var view = game.Capture(w, new("RunList", 1, 5)).Frame;
        Assert(view.window == "RunList" && view.subtype == 5 && view.choices.Count == 0 && view.selection == null);
        var logged = new List<string>();
        var asked = new List<Bridge.Request>();
        Bridge Run(bool flag, int player, bool armed = true, int until = 4000, Action<Bridge>? after = null)
        {
            var b = new Bridge(logged.Add, r =>
            {
                asked.Add(r);
                return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null));
            }, stableMs: 0, confirmLocal: flag);
            b.Effect("RunList", player, 5);
            b.Effect("CardUpdate", 0, 0);
            after?.Invoke(b);
            for (int tick = 0; tick <= until; tick += 100) b.Tick(game, w, armed, tick);
            return b;
        }
        // Pressed once, after the list has qualified for 1.5 s.
        var local = Run(true, 1, until: 1400);
        Assert(w.Clicks == 0 && logged.Count == 0);
        for (int tick = 1500; tick <= 4000; tick += 100) local.Tick(game, w, true, tick);
        Assert(w.Clicks == 1 && asked.Count > 0 && asked.All(r => !r.armed));
        Assert(logged.Single() == "Non-policy answer, reason md_confirm_list: closed locally; RunList 5 player 1, "
            + "items 3, select 0-0, buttons m_CloseButton; pressed m_CloseButton after 1500 ms; 1 this duel");
        local.End("Win", 0);
        Assert(logged.Last() == "Duel end: 0 non-policy answer(s), reason md_material_copies; 1, reason md_confirm_list");
        logged.Clear();
        // Without the flag, unarmed, the opponent's list, a closed list, or a
        // list replaced by a new prompt event: never pressed, nothing logged.
        Run(false, 1);
        Run(true, 1, armed: false);
        Run(true, 0);
        Run(true, 1, after: b => b.Effect("WaitInput", 2, 0));
        w.IsActive = false;
        Run(true, 1);
        w.IsActive = true;
        Assert(w.Clicks == 1 && logged.Count == 0);
        // A list with something to select, two buttons shown, or a list still
        // opening: left open and logged once after 3 s, no non-policy answer.
        Fake.Bounds = (1, 1);
        Run(true, 1);
        Assert(w.Clicks == 1 && logged.Single()
            == "Confirm list left open: RunList 5 player 1, items 3, select 1-1, buttons m_CloseButton");
        Fake.Bounds = (0, 0);
        w.DecideShown = true;
        Run(true, 1);
        Assert(w.Clicks == 1 && logged.Count == 2 && logged.Last()
            == "Confirm list left open: RunList 5 player 1, items 3, select 0-0, buttons m_CloseButton,m_DecideButton");
        w.DecideShown = false;
        w.isOpening = true;
        Run(true, 1);
        Assert(w.Clicks == 1 && logged.Count == 3 && logged.Last()
            == "Confirm list left open: RunList 5 player 1, items 3, select 0-0, buttons m_CloseButton, settling");
        w.isOpening = false;
        // Another list type with an empty menu still stalls.
        var other = new Bridge(logged.Add, r => Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null)),
            stableMs: 0, confirmLocal: true);
        other.Effect("RunList", 1, 7);
        for (int tick = 0; tick <= 12000; tick += 100) other.Tick(game, w, true, tick);
        Assert(w.Clicks == 1 && logged.Count == 4 && logged.Last() == "No progress at RunList/7, choices=0");
        other.End("Win", 0);
        Assert(logged.Last() == "Duel end: 0 non-policy answer(s), reason md_material_copies; 0, reason md_confirm_list");
        Fake.Bounds = null;
        Fake.ListUids = null;
        Console.WriteLine("Confirm list checks passed");
    }

    // 0.1.15: a list that waits for a card stays open through the CardUpdate right after it (Master Duel shows the
    // other player's Extra Deck to take a card of it and tells of the cards it turned): the service is asked and its
    // answer goes to the list. A CardUpdate after the answer ends the prompt, as any event after an answer does.
    static void TestListKept()
    {
        var w = new Worker { currentViewType = "RunList" };
        Fake.Bounds = (1, 1);
        Fake.ListUids = new[] { 9301, 9302 };
        Fake.Calls = 0;
        var asked = new List<Bridge.Request>();
        var said = new List<string>();
        var kept = new Bridge(said.Add, r =>
        {
            asked.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0));
        }, stableMs: 0);
        kept.Effect("RunList", 1, 6);
        kept.Effect("CardUpdate", 0, 0);
        // 0.1.21: the real client's view stays the CardUpdate while the list is open (t15 g432). A list that is not open
        // under that view is not read.
        w.currentViewType = "CardUpdate";
        for (int tick = 0; tick <= 300; tick += 100) kept.Tick(game, w, true, tick);
        Assert(asked.All(r => !r.armed && r.frame.window == "") && Fake.Calls == 0);
        w.IsActive = true;
        for (int tick = 400; tick <= 800; tick += 100) kept.Tick(game, w, true, tick);
        var armed = asked.Single(r => r.armed);
        Assert(armed.frame.window == "RunList" && armed.frame.subtype == 6);
        Assert(armed.frame.choices.Select(c => (c.api, c.args[0])).SequenceEqual(new[] { ("list", 0), ("list", 1) }));
        Assert(Fake.Calls == 1);
        // An answered list that the client is slow to take away is not a prompt that was not read.
        w.IsActive = false;
        for (int tick = 900; tick <= 14000; tick += 100) kept.Tick(game, w, true, tick);
        Assert(said.Count == 0 && Fake.Calls == 1);
        int before = asked.Count;
        kept.Effect("CardUpdate", 0, 0);
        for (int tick = 14100; tick <= 15000; tick += 100) kept.Tick(game, w, true, tick);
        Assert(asked.Skip(before).All(r => !r.armed && r.frame.window == "") && Fake.Calls == 1);
        // What is read under another view than the prompt's (from the review of df1ab30e): a list, not the confirm list
        // and not a prompt that stands for another, under the CardUpdate and no other view, with its panel active.
        foreach (string other in new[] { "CardLockon", "WaitFrame", "CardMove" })
            Assert(game.Capture(new Worker { currentViewType = other, IsActive = true }, new("RunList", 1, 6)).Frame.window == "");
        var under = new Worker { currentViewType = "CardUpdate", IsActive = true };
        Assert(game.Capture(under, new("RunList", 1, 6)).Frame.choices.Count == 2);
        Assert(game.Capture(under, new("RunList", 1, 5)).Frame.window == "");
        Assert(game.Capture(under, new("WaitInput", 2, 0)).Frame.window == "");
        Assert(game.Capture(under, new("RunDialog", 6, 0)).Frame.window == "");
        Assert(game.Capture(under, new("RunList", 1, 6) { Real = new("RunDialog", 6, 0) }).Frame.window == "");
        // The two buttons of the diagnostic text may fail to read: the frame is read all the same, the text without them.
        var deaf = game.Capture(new Worker { currentViewType = "RunList", ButtonsThrow = true }, new("RunList", 1, 6)).Frame;
        Assert(deaf.choices.Count == 2 && deaf.gate != null && !deaf.gate.Contains("decide="));
        // 0.1.22: a prompt kept and not read (the list's panel is not active) is reported once after 12 s, and not at all
        // where the bridge is not armed or the list is read before then.
        var lines = new List<string>();
        var unread = new List<Bridge.Request>();
        Bridge Stand(bool armed, int panelAt, int panelUntil = int.MaxValue, int until = 30000)
        {
            var still = new Worker { currentViewType = "CardUpdate" };
            var b = new Bridge(lines.Add, r =>
            {
                unread.Add(r);
                return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null));
            }, stableMs: 0);
            b.Effect("RunList", 1, 6);
            b.Effect("CardUpdate", 0, 0);
            for (int tick = 0; tick <= until; tick += 100)
            {
                still.IsActive = tick >= panelAt && tick < panelUntil;
                b.Tick(game, still, armed, tick);
                if (tick == 11900) Assert(lines.Count == 0);
            }
            return b;
        }
        // 0.1.26: each report is followed by one line of where the client stands, in the loader's log.
        var states = new List<string>();
        var traceBefore = game.Trace;
        game.Trace = states.Add;
        Stand(true, int.MaxValue);
        Assert(lines.Count == 1 && lines[0].StartsWith("Prompt not read: RunList/6 for 12 s, RunList/CardUpdate "));
        Assert(states.Single() == "Client state: busy=1 toEngine=2 toMain=3 view=CardUpdate prev=CardMove step=3 tasks=4 inputting=0 playing=1"
            + $" list=0/1/0/1/0 kind=NoramlList selected=1 engine={Fake.ListGetItemMax()},{Fake.ListGetSelectMin()}-{Fake.ListGetSelectMax()},{(Fake.ListIsMultiMode() ? 1 : 0)}");
        states.Clear();
        // Each part by its own name: the engine's wait, a queue that fails as it is asked (that part alone reads "?"), the
        // list's five flags and its bounds; and "?" for all a client has no name for.
        var boundsBefore = Fake.Bounds;
        Fake.isBusyCheck = false;
        Fake.ToMainQueue.Fails = true;
        Fake.Bounds = (1, 3);
        var shown = new Worker { currentViewType = "RunList", IsActive = true, inputting = true, m_Open = false, m_Opening = true,
            m_Closing = false, m_IsWaitInput = true, m_ListType = "MultiList", Playing = false };
        Assert(game.State(shown) == "busy=0 toEngine=2 toMain=? view=RunList prev=CardMove step=3 tasks=4 inputting=1 playing=0"
            + $" list=1/0/1/0/1 kind=MultiList selected=1 engine={Fake.ListGetItemMax()},1-3,{(Fake.ListIsMultiMode() ? 1 : 0)}");
        var queueBefore = Fake.ToEngineQueue;
        Fake.ToEngineQueue = null;  // a queue that is not there yet
        Assert(game.State(new object()) == "busy=0 toEngine=null toMain=? view=? prev=? step=? tasks=? inputting=? playing=?"
            + $" list=?/?/?/?/? kind=? selected=? engine={Fake.ListGetItemMax()},1-3,{(Fake.ListIsMultiMode() ? 1 : 0)}");
        Fake.ToEngineQueue = queueBefore;
        Fake.isBusyCheck = true;
        (Fake.Bounds, Fake.ToMainQueue.Fails) = (boundsBefore, false);
        Assert(unread.Any(r => r.events.Any(e => e.name == "Stalled")));
        lines.Clear();
        unread.Clear();
        Stand(false, int.MaxValue);
        Assert(lines.Count == 0 && unread.All(r => r.events.All(e => e.name != "Stalled")) && states.Count == 0);
        Stand(true, 6000);  // read from 6 s on: the other clock's, for a prompt that is read and gets no answer
        Assert(lines.Single() == "No progress at RunList/6, choices=2");
        Assert(states.Single().StartsWith("Client state: busy=1 toEngine=2 toMain=3 view=CardUpdate prev=CardMove step=3 tasks=4 inputting=0 playing=1 list=1/"));
        lines.Clear();
        states.Clear();
        Stand(true, 7000, 8000, 19900);  // read for a second in between: 12 s are counted from where it was last read
        Assert(lines.Count == 0 && states.Count == 0);
        game.Trace = traceBefore;
        // Each prompt has its own 12 s and its own report, and without a prompt there is nothing to report.
        var apart = new Worker { currentViewType = "CardMove" };
        var two = new Bridge(lines.Add, r => Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null)), stableMs: 0);
        two.Effect("RunDialog", 6, 0);
        for (int tick = 0; tick <= 16000; tick += 100)
        {
            if (tick == 8000) two.Effect("RunDialog", 6, 0);
            two.Tick(game, apart, true, tick);
        }
        Assert(lines.Count == 0);
        for (int tick = 16100; tick <= 21000; tick += 100) two.Tick(game, apart, true, tick);
        Assert(lines.Single().StartsWith("Prompt not read: RunDialog/6 for 12 s, "));
        two.Effect("RunList", 1, 6);
        for (int tick = 21100; tick <= 34000; tick += 100) two.Tick(game, apart, true, tick);
        Assert(lines.Count == 2 && lines[1].StartsWith("Prompt not read: RunList/6 for 12 s, "));
        two.Effect("WaitInput", 2, 0);  // a prompt for input is named by its kind, as a dialog is
        for (int tick = 34100; tick <= 47000; tick += 100) two.Tick(game, apart, true, tick);
        Assert(lines.Count == 3 && lines[2].StartsWith("Prompt not read: WaitInput/2 for 12 s, "));
        lines.Clear();
        var none = new Bridge(lines.Add, r => Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, null)), stableMs: 0);
        for (int tick = 0; tick <= 13000; tick += 100) none.Tick(game, apart, true, tick);
        Assert(lines.Count == 0);
        Fake.Bounds = null;
        Fake.ListUids = null;
        Fake.Calls = 0;
        Console.WriteLine("Kept list checks passed");
    }

    // MD's CheckTiming list (WaitInput 4) shows activations its command masks
    // leave out, e.g. a GY trigger in the End Phase (mask: Look). Each own GY
    // or banished card it lists gets one Action row, submitted by selecting
    // the card in the list and deciding; a card its mask offers keeps one row
    // and ComDoCommand. Other lists, windows, locations, the opponent's cards
    // and unknown ids add nothing.
    static void TestTimingList()
    {
        // Local seat 1: GY card uid 76, opponent GY 26, hand 700, monster zone 60.
        var w = new Worker { currentViewType = "WaitInput", currentActType = 4, IsActive = true,
            m_ListType = "CheckTiming" };
        w.m_GroupedDataList = new() { new(700), new(26), new(60), new(76), new(76), new(4242) };
        Fake.Step = 4;
        Fake.Calls = 0;
        string Rows(List<Game.Choice> rows) =>
            string.Join(" ", rows.Select(c => $"{c.api}[{string.Join(",", c.args)}]{c.card_id}"));
        var frame = game.Capture(w, new("WaitInput", 4, 0)).Frame;
        // The GY card at slot 0 is command 1 (md-gy-command/2), never the zone entry 0.
        Assert(Rows(frame.choices) == "command[1,16,1,3]4041 pass[]0");
        Assert(!JsonSerializer.Serialize(frame).Contains("76"));
        game.Submit(frame.choices[0], w, "WaitInput", 4);
        Assert(w.SelectedUid == 76 && w.Decides == 1 && Fake.Calls == 0);
        Assert(game.TakeNote() == "Activated through MD's CheckTiming list: player 1 location 16 index 1 slot 0 card 4041, decided");
        Assert(game.TakeNote() == null);
        // A row naming the zone (command 0) is never a listed card.
        bool zone = false;
        try { game.Submit(new Game.Choice("command", new[] { 1, 16, 0, 3 }, 4041), w, "WaitInput", 4); }
        catch (InvalidOperationException) { zone = true; }
        Assert(zone && w.Decides == 1 && Fake.Calls == 0 && game.TakeNote() == null);
        // Not listed, the list closed, or MD refusing the selection: nothing is decided.
        foreach (string broken in new[] { "unlisted", "closed", "refused" })
        {
            w.m_GroupedDataList = broken == "unlisted" ? new() { new(26) } : new() { new(76) };
            w.IsActive = broken != "closed";
            w.SelectFails = broken == "refused";
            bool threw = false;
            try { game.Submit(frame.choices[0], w, "WaitInput", 4); }
            catch (InvalidOperationException) { threw = true; }
            Assert(threw && w.Decides == 1 && Fake.Calls == 0 && game.TakeNote() == null);
        }
        w.IsActive = true;
        w.SelectFails = false;
        w.m_GroupedDataList = new() { new(76) };
        // Another list type or window adds no row.
        w.m_ListType = "Chain";
        Assert(Rows(game.Capture(w, new("WaitInput", 4, 0)).Frame.choices) == "pass[]0");
        w.m_ListType = "CheckTiming";
        w.currentActType = 5;
        Assert(Rows(game.Capture(w, new("WaitInput", 5, 0)).Frame.choices) == "pass[]0");
        w.currentActType = 4;
        // The mask offers Action: the card keeps one row, submitted by ComDoCommand;
        // the zone entry is its own row without a card.
        Fake.GraveAction = true;
        var masked = game.Capture(w, new("WaitInput", 4, 0)).Frame.choices;
        Assert(Rows(masked) == "command[1,16,0,3]0 command[1,16,1,3]4041 pass[]0");
        game.Submit(masked[1], w, "WaitInput", 4);
        Assert(Fake.Calls == 1 && Fake.LastCommand == (1, 16, 1, Fake.Command.Action) && w.Decides == 1
            && game.TakeNote() == null);
        Fake.GraveAction = false;
        // An unreadable list adds no row and is logged once.
        var odd = new Worker { currentViewType = "WaitInput", currentActType = 4, IsActive = true,
            m_ListType = "CheckTiming" };
        odd.m_GroupedDataList = null!;
        Assert(Rows(game.Capture(odd, new("WaitInput", 4, 0)).Frame.choices) == "pass[]0");
        Assert(Rows(game.Capture(odd, new("WaitInput", 4, 0)).Frame.choices) == "pass[]0");
        Assert(game.TakeNote()!.StartsWith("CheckTiming list not read: ") && game.TakeNote() == null);
        // Through the bridge: the policy's row is decided in the list and logged.
        var logged = new List<string>();
        var bridge = new Bridge(logged.Add, r => Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0)), stableMs: 0);
        bridge.Effect("WaitInput", 4, 0);
        for (int tick = 0; tick <= 400; tick += 100) bridge.Tick(game, w, true, tick);
        Assert(w.Decides == 2 && w.SelectedUid == 76 && Fake.Calls == 1);
        Assert(logged.Single() == "Activated through MD's CheckTiming list: player 1 location 16 index 1 slot 0 card 4041, decided");
        Fake.Step = 0;
        Fake.Calls = 0;
        Console.WriteLine("CheckTiming list checks passed");
    }

    // md-gy-command/2: MD numbers its own graveyard commands from the zone.
    // Command 0 only opens MD's graveyard list and names no card; command
    // k >= 1 acts on slot k-1 and names that card, up to k = n for the top
    // card. The opponent's graveyard is never asked, an empty graveyard has no
    // zone entry, and every request declares the contract.
    static void TestGraveCommands()
    {
        var w = new Worker { currentViewType = "WaitInput", currentActType = 2 };
        Fake.Step = 9;
        Fake.Calls = 0;
        Fake.PhaseMask = 0;
        Fake.GraveCount = 3;
        Fake.GraveMasks = new() { [0] = 1u << 3, [2] = 1u << 3, [3] = 1u << 3 };
        Fake.GraveQueries.Clear();
        string Rows(List<Game.Choice> rows) =>
            string.Join(" ", rows.Select(c => $"{c.api}[{string.Join(",", c.args)}]{c.card_id}"));
        var frame = game.Capture(w, new("WaitInput", 2, 0)).Frame;
        Assert(Rows(frame.choices) == "command[1,16,0,3]0 command[1,16,2,3]5001 command[1,16,3,3]5002");
        Assert(Fake.GraveQueries.SequenceEqual(new[] { (1, 0), (1, 1), (1, 2), (1, 3) }));
        game.Submit(frame.choices[2], w, "WaitInput", 2);
        Assert(Fake.Calls == 1 && Fake.LastCommand == (1, 16, 3, Fake.Command.Action));
        // An empty graveyard has no zone entry and is never asked.
        Fake.GraveCount = 0;
        Fake.GraveQueries.Clear();
        Assert(Rows(game.Capture(w, new("WaitInput", 2, 0)).Frame.choices) == "" && Fake.GraveQueries.Count == 0);
        // Every request of the duel declares the contract, the closing one too.
        Fake.GraveCount = 3;
        var sent = new List<Bridge.Request>();
        var bridge = new Bridge(_ => { }, r => { sent.Add(r); return Task.FromResult<Bridge.Reply?>(null); }, stableMs: 0);
        bridge.Effect("WaitInput", 2, 0);
        for (int tick = 0; tick <= 300; tick += 100) bridge.Tick(game, w, true, tick);
        bridge.Close();
        Assert(sent.Count >= 2 && sent.All(r => r.gy_command == 2) && sent[^1].events.Any(e => e.name == "Detached")
            && JsonSerializer.Serialize(sent[0]).Contains("\"gy_command\":2"));
        Fake.GraveCount = 1;
        Fake.GraveMasks = new();
        Fake.GraveQueries.Clear();
        Fake.Step = 0;
        Fake.Calls = 0;
        Console.WriteLine("Graveyard command checks passed");
    }

    // md-ed-command/2: MD numbers its own Extra Deck commands from the zone, as
    // it does the graveyard's. Command 0 only opens MD's Extra Deck list and
    // names no card; command k >= 1 acts on slot k-1 and names that card, up to
    // k = n for the last card, which 0.1.10 never asked. The opponent's Extra
    // Deck is never asked, an empty Extra Deck has no zone entry, and every
    // request declares the contract.
    static void TestExtraCommands()
    {
        var w = new Worker { currentViewType = "WaitInput", currentActType = 2 };
        Fake.Step = 10;
        Fake.Calls = 0;
        Fake.PhaseMask = 0;
        Fake.ExtraCount = 3;
        Fake.ExtraMasks = new() { [0] = 1u << 2, [1] = 1u << 2, [3] = 1u << 2 };
        Fake.ExtraQueries.Clear();
        string Rows(List<Game.Choice> rows) =>
            string.Join(" ", rows.Select(c => $"{c.api}[{string.Join(",", c.args)}]{c.card_id}"));
        var frame = game.Capture(w, new("WaitInput", 2, 0)).Frame;
        Assert(Rows(frame.choices) == "command[1,14,0,2]0 command[1,14,1,2]6000 command[1,14,3,2]6002");
        Assert(Fake.ExtraQueries.SequenceEqual(new[] { (1, 0), (1, 1), (1, 2), (1, 3) }));
        // The last card's row is submitted with the command number MD gives it.
        game.Submit(frame.choices[2], w, "WaitInput", 2);
        Assert(Fake.Calls == 1 && Fake.LastCommand == (1, 14, 3, Fake.Command.SummonSp));
        // An empty Extra Deck has no zone entry and is never asked.
        Fake.ExtraCount = 0;
        Fake.ExtraQueries.Clear();
        Assert(Rows(game.Capture(w, new("WaitInput", 2, 0)).Frame.choices) == "" && Fake.ExtraQueries.Count == 0);
        // Every request of the duel declares both contracts, the closing one too.
        Fake.ExtraCount = 3;
        var sent = new List<Bridge.Request>();
        var bridge = new Bridge(_ => { }, r => { sent.Add(r); return Task.FromResult<Bridge.Reply?>(null); }, stableMs: 0);
        bridge.Effect("WaitInput", 2, 0);
        for (int tick = 0; tick <= 300; tick += 100) bridge.Tick(game, w, true, tick);
        bridge.Close();
        Assert(sent.Count >= 2 && sent.All(r => r.ed_command == 2 && r.gy_command == 2)
            && sent[^1].events.Any(e => e.name == "Detached")
            && JsonSerializer.Serialize(sent[0]).Contains("\"ed_command\":2"));
        Fake.ExtraCount = 0;
        Fake.ExtraMasks = new();
        Fake.ExtraQueries.Clear();
        Fake.Step = 0;
        Fake.Calls = 0;
        Console.WriteLine("Extra Deck command checks passed");
    }

    // md-attack-targets/1 (0.1.13): each Attack command row carries MD's
    // GetAttackTargetMask(player, zone) of its attacker, read while the menu is
    // built; no other row carries it or has it read, and every request
    // declares the contract.
    static void TestAttackTargets()
    {
        var w = new Worker { currentViewType = "WaitInput", currentActType = 3 };
        Fake.Step = 11;
        Fake.Calls = 0;
        Fake.PhaseMask = 0;
        string Rows(List<Game.Choice> rows) =>
            string.Join(" ", rows.Select(c => $"{c.api}[{string.Join(",", c.args)}]{c.card_id}/{c.attack_targets}"));
        // Direct and at the monster in zone 0, only at it, direct only (an empty field).
        foreach (int mask in new[] { 0x81, 0x01, 0x80 })
        {
            Fake.AttackMask = mask;
            Fake.AttackQueries.Clear();
            var frame = game.Capture(w, new("WaitInput", 3, 0)).Frame;
            Assert(Rows(frame.choices) == $"command[1,0,0,0]4041/{mask} command[1,13,0,3]12950/");
            Assert(Fake.AttackQueries.SequenceEqual(new[] { (1, 0) }));
            using var json = JsonDocument.Parse(JsonSerializer.Serialize(frame));
            var rows = json.RootElement.GetProperty("choices").EnumerateArray().ToList();
            Assert(rows[0].GetProperty("attack_targets").GetInt32() == mask
                && !rows[1].TryGetProperty("attack_targets", out _));
        }
        game.Submit(game.Capture(w, new("WaitInput", 3, 0)).Frame.choices[0], w, "WaitInput", 3);
        Assert(Fake.Calls == 1 && Fake.LastCommand == (1, 0, 0, Fake.Command.Attack));
        // Every request of the duel declares the contract, the closing one too.
        var sent = new List<Bridge.Request>();
        var bridge = new Bridge(_ => { }, r => { sent.Add(r); return Task.FromResult<Bridge.Reply?>(null); }, stableMs: 0);
        bridge.Effect("WaitInput", 3, 0);
        for (int tick = 0; tick <= 300; tick += 100) bridge.Tick(game, w, true, tick);
        bridge.Close();
        Assert(sent.Count >= 2 && sent.All(r => r.attack_targets == 1) && sent[^1].events.Any(e => e.name == "Detached"));
        using (var request = JsonDocument.Parse(JsonSerializer.Serialize(sent[0])))
            Assert(request.RootElement.GetProperty("attack_targets").GetInt32() == 1);
        Fake.AttackMask = 0;
        Fake.AttackQueries.Clear();
        Fake.Step = 0;
        Fake.Calls = 0;
        Console.WriteLine("Attack target checks passed");
    }

    // 0.1.12: MD's own list behind RunDialog SelType/SelAttr/SelCoin/SelDice/
    // SelNum goes to the log once per prompt, read from the dialog's result
    // callback, its closure and the closure's task. The menu stays empty and
    // nothing is submitted, sent as a choice or clicked.
    static void TestDialogExport()
    {
        var (savedItems, savedMix, savedExpected) = (Fake.Items, Fake.MixCard, Fake.Expected);
        Fake.Items = Array.Empty<(int, bool, bool)>();
        Fake.Calls = 0;
        var logs = new List<string>();
        var sent = new List<Bridge.Request>();
        var bridge = new Bridge(logs.Add, r =>
        {
            sent.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0));
        }, stableMs: 0);
        long now = 0;
        void Run(Worker host, int subtype, int ms, int c = 0)
        {
            bridge.Effect("RunDialog", subtype, 1742, c);
            for (int end = (int)now + ms; now <= end; now += 100) bridge.Tick(game, host, true, now);
        }
        List<JsonElement> Exports() => logs.Where(l => l.StartsWith("RunDialog export: "))
            .Select(l => JsonDocument.Parse(l["RunDialog export: ".Length..]).RootElement).ToList();
        string Items(JsonElement e) => string.Join(",", e.GetProperty("items").EnumerateArray()
            .Select(x => $"{x.GetProperty("i")}:{x.GetProperty("k")}:{x.GetProperty("label")}"));

        var task = new EffectTaskRunDialog { type = DialogType.SelType, textId = 1742, dwParam = 0x2C, text = "Select Type(s)." };
        var pull = new FakeDialog
        {
            resultCallback = new(new EffectTaskRunDialog.__c__DisplayClass14_0 { typeList = new() { 2, 3, 5 }, __4__this = task }),
            selectionList = new() { "Zombie", "Fiend", "Sea Serpent" },
            textMessage = new("Select Type(s).")
        };
        var w = new Worker { currentViewType = "RunDialog", pullDownDialog = pull };
        Run(w, 8, 12000);
        var export = Exports().Single();
        string S(string name) => export.GetProperty(name).ToString();
        Assert(S("subtype") == "8" && S("dialog") == "pullDownDialog" && S("task_type") == "SelType"
            && S("task_type_value") == "8" && S("text_id") == "1742" && S("dw_param") == "44"
            && S("dw_param_hex") == "0x0000002C" && S("text") == "Select Type(s)." && S("message") == "Select Type(s)."
            && S("closure") == "__c__DisplayClass14_0" && S("list_field") == "typeList" && S("select_num") == "1"
            && S("k_count") == "3" && S("label_count") == "3" && S("picked") == "[]" && S("engine_select_items") == "0"
            && S("decide_interactable") == "False" && S("showing") == "True");
        Assert(Items(export) == "0:2:Zombie,1:3:Fiend,2:5:Sea Serpent");
        // The prompt still stalls as before: empty menu, nothing submitted.
        Assert(logs.Count(l => l == "No progress at RunDialog/8, choices=0") == 1);
        Assert(Fake.Calls == 0 && pull.result.Count == 0 && sent.Count > 0
            && sent.All(r => r.frame.choices.Count == 0 && r.events.All(e => e.name != "Submitted")));

        // A callback left by a finished task is not this prompt's list: one
        // line after 3 s says what was read, and the export follows once this
        // prompt's dialog is open. Each prompt is exported once.
        logs.Clear();
        task.finished = true;
        Run(w, 8, 4000);
        Assert(!Exports().Any() && logs.Count(l => l.StartsWith("RunDialog export not read: RunDialog/8; "
            + "pullDownDialog callback __c__DisplayClass14_0 task SelType finished; diceDialog none; coinDialog none")) == 1);
        var fresh = new EffectTaskRunDialog { type = DialogType.SelType, textId = 1742, dwParam = 0x2, text = "Select Type(s)." };
        pull.resultCallback = new(new EffectTaskRunDialog.__c__DisplayClass14_0 { typeList = new() { 1 }, __4__this = fresh });
        pull.selectionList = new() { "Dragon" };
        for (int end = (int)now + 1000; now <= end; now += 100) bridge.Tick(game, w, true, now);
        Assert(Exports().Count == 1 && Items(Exports()[0]) == "0:1:Dragon"
            && logs.Count(l => l.StartsWith("RunDialog export not read")) == 1);

        // SelAttr and SelNum use the pull-down too; SelNum's closure keeps min and step.
        logs.Clear();
        pull.resultCallback = new(new EffectTaskRunDialog.__c__DisplayClass14_1
        { attrList = new() { 1, 4 }, __4__this = new EffectTaskRunDialog { type = DialogType.SelAttr } });
        pull.selectionList = new() { "EARTH", "FIRE" };
        Run(w, 9, 500);
        export = Exports().Single();
        Assert(S("list_field") == "attrList" && S("closure") == "__c__DisplayClass14_1" && Items(export) == "0:1:EARTH,1:4:FIRE");
        logs.Clear();
        pull.resultCallback = new(new EffectTaskRunDialog.__c__DisplayClass14_3
        { min = 1, step = 2, __4__this = new EffectTaskRunDialog { type = DialogType.SelNum } });
        pull.selectionList = new() { "1", "3" };
        // 0.1.14: the numbers go to the service as rows, from the event's third argument (most 3, step 2, least 1),
        // and the row's own number answers the dialog.
        (Fake.Expected, Fake.Calls) = (1, 0);
        Run(w, 13, 500, 3 << 24 | 2 << 20 | 1 << 16);
        export = Exports().Single();
        Assert(S("min") == "1" && S("step") == "2" && S("list_field") == "" && Items(export) == "0::1,1::3");
        Assert(Fake.Calls == 1 && sent.Last(r => r.armed).frame.choices.Select(x => x.value).SequenceEqual(new int?[] { 1, 3 }));

        // SelDice reads the dice dialog; SelCoin's callback is the task's own method.
        logs.Clear();
        w.diceDialog = new FakeDialog { resultCallback = new(new EffectTaskRunDialog.__c__DisplayClass14_2
        { pips = new() { 1, 2, 3, 4, 5, 6 }, __4__this = new EffectTaskRunDialog { type = DialogType.SelDice } }) };
        Run(w, 12, 500);
        export = Exports().Single();
        Assert(S("dialog") == "diceDialog" && S("list_field") == "pips" && S("k_count") == "6" && S("label_count") == "0");
        logs.Clear();
        var coinTask = new EffectTaskRunDialog { type = DialogType.SelCoin, dwParam = 1 };
        w.coinDialog = new FakeCoinDialog { resultCallback = new(coinTask) };
        (Fake.Expected, Fake.Calls) = (0, 0);
        Run(w, 11, 500);
        export = Exports().Single();
        Assert(S("dialog") == "coinDialog" && S("task_type") == "SelCoin" && S("closure") == ""
            && S("coin_result") == "Front" && S("items") == "[]");
        Assert(Fake.Calls == 1 && sent.Last(r => r.armed).frame.choices.Select(x => x.value).SequenceEqual(new int?[] { 0, 1 }));
        // A Type or an Attribute of the mask: the number of the one, the bit of the other.
        w.coinDialog = null;
        (Fake.Expected, Fake.Calls) = (2, 0);
        Run(w, 8, 500, 0x2C);
        Assert(Fake.Calls == 1 && sent.Last(r => r.armed).frame.choices.Select(x => x.value).SequenceEqual(new int?[] { 2, 3, 5 }));
        (Fake.Expected, Fake.Calls) = (2, 0);
        Run(w, 9, 500, (1 << 1 | 1 << 4) << 16);
        Assert(Fake.Calls == 1 && sent.Last(r => r.armed).frame.choices.Select(x => x.value).SequenceEqual(new int?[] { 2, 16 }));
        Fake.Calls = 0;

        // Other dialogs are not exported; a failed read never stops the bridge.
        logs.Clear();
        Fake.MixCard = 0;
        Fake.Items = new[] { (990, true, false) };
        Fake.Expected = 0;
        Run(w, 6, 500);
        Assert(!logs.Any(l => l.StartsWith("RunDialog export")) && Fake.Calls == 1);
        Fake.Items = Array.Empty<(int, bool, bool)>();
        w.pullDownDialog = new ThrowingDialog();
        w.diceDialog = w.coinDialog = null;
        logs.Clear();
        Run(w, 8, 4000);
        Assert(!Exports().Any() && logs.Count(l => l.StartsWith("RunDialog export not read: RunDialog/8; error: ")) == 1);

        (Fake.Items, Fake.MixCard, Fake.Expected) = (savedItems, savedMix, savedExpected);
        Fake.Calls = 0;
        Console.WriteLine("RunDialog export checks passed");
    }

    static void AssertSubmissionRejected()
    {
        int before = Fake.Calls;
        try { game.Submit(new Game.Choice("command", new[] { 1, 13, 0, 4 })); }
        catch (InvalidOperationException) { Assert(Fake.Calls == before); return; }
        throw new Exception("command escaped Solo boundary");
    }

    static void TestSteps()
    {
        // Reproduce the observed modal window flags inside a Solo fixture.
        var modal = new Worker { currentViewType = "RunDialog", inputAvailable = false };
        Assert(!game.Capture(modal, new("RunDialog", 6, 0)).Ready);
        modal.isInputViewType = true;
        Assert(game.Capture(modal, new("RunDialog", 6, 0)).Ready);
        modal.currentViewType = "RunList";
        modal.isInputViewType = false;
        modal.IsActive = true;
        var offered = game.Capture(modal, new("RunList", 1, 6));
        Assert(offered.Ready);
        Assert(offered.Frame.choices[0].candidate_slot!.SequenceEqual(new[]{1,16,0}));
        game.Submit(new("pass", Array.Empty<int>()), modal, "RunList");
        Assert(modal.Clicks == 1);
        Assert(!game.Capture(modal, new("RunList", 0, 6)).Ready);
        modal.currentViewType = "WaitInput";
        modal.currentActType = 6;
        var response = game.Capture(modal, new("WaitInput", 6, 0));
        Assert(response.Ready && response.Frame.choices.Last().api == "pass");
        game.Submit(response.Frame.choices.Last(), modal, "WaitInput", 6);
        Assert(modal.Clicks == 2);
        modal.currentViewType = "RunList";
        var declaration = game.Capture(modal, new("RunList", 1, 148));
        Assert(declaration.Ready && declaration.Frame.choices.Single().card_id == 4007);
        modal.m_GroupedDataList = new() { new(0, 4007, 0) };
        game.Submit(declaration.Frame.choices.Single(), modal, "RunList", 148);
        Assert(modal.Declared == 4007 && modal.Decides == 1);
        Assert(!game.Capture(modal, new("RunList", 0, 148)).Ready);
        // SelAllIndeck (145) lists every card of the own deck: each name once, in the order of the cards' numbers and
        // not in the engine's, which is the deck's. The panel has the cards in an order of its own, and it is told
        // its own place of the card the row names (client-t8 g306: the engine's place declared another card; t9:
        // the panel's place of it the row's).
        Fake.ListIds = new[] { 4012, 4007, 4012, 4010 };
        var names = game.Capture(modal, new("RunList", 1, 145));
        Assert(names.Ready && names.Frame.selection is { min: 1, max: 1, count: 3, multi: false });
        Assert(names.Frame.choices.Select(c => (c.api, c.args.Single(), c.card_id)).SequenceEqual(new[] { ("list", 0, 4007), ("list", 1, 4010), ("list", 2, 4012) }));
        List<ListItem> Panel() => new() { new(0, 4012, 0), new(0, 4012, 2), new(0, 4010, 3), new(0, 4007, 1) };
        var traced = new List<string>();
        game.Trace = traced.Add;
        modal.m_GroupedDataList = Panel();
        game.Submit(names.Frame.choices[2], modal, "RunList", 145);
        Assert(modal.SelectedName == 0 && modal.Declared == 4012 && modal.Decides == 2);
        Assert(traced.Single().Contains("card 4012, the panel's place 0 of 4; selected 0:4012"));
        game.Submit(names.Frame.choices[1], modal, "RunList", 145);
        Assert(modal.SelectedName == 2 && modal.Declared == 4010 && modal.Decides == 3);
        game.Trace = null;
        // Nothing is confirmed for a card the engine does not list, one the panel does not list, and a panel that
        // marks no item.
        void Unverified(Game.Choice row, List<ListItem> panel, bool marks = true, Func<int, int, bool>? marking = null)
        {
            (modal.m_GroupedDataList, modal.Marks, modal.Marking) = (panel, marks, marking);
            bool threw = false;
            try { game.Submit(row, modal, "RunList", 145); }
            catch (InvalidOperationException) { threw = true; }
            Assert(threw && modal.Decides == 3);
            (modal.Marks, modal.Marking) = (true, null);
        }
        Unverified(new("list", new[] { 1 }, 4011), new() { new(0, 4011, 0) });
        Unverified(names.Frame.choices[2], new() { new(0, 4007, 1), new(0, 4010, 3) });
        Unverified(names.Frame.choices[2], Panel(), marks: false);
        // ... a panel that marks another item than the one selected (here the card's other copy), one that marks a
        // second item as well, and a panel that is not shown.
        Unverified(names.Frame.choices[2], Panel(), marking: (k, i) => k == i + 1);
        Unverified(names.Frame.choices[2], Panel(), marking: (k, i) => k == i || k == 2);
        modal.IsActive = false;
        Unverified(names.Frame.choices[2], Panel());
        modal.IsActive = true;
        // The lists next to them are no names: AutoSelect (139) is the client's own to answer, 150 is no list's kind.
        Assert(!game.Capture(modal, new("RunList", 1, 139)).Ready && !game.Capture(modal, new("RunList", 1, 150)).Ready);
        Fake.Multi = true;  // several to take: no declaration
        Assert(!game.Capture(modal, new("RunList", 1, 145)).Ready);
        Fake.Multi = false;
        // Up to 256 items are read of a list; of a longer one nothing is offered (the driver's rule too).
        Fake.ListIds = Enumerable.Range(0, 257).Select(i => 4007 + i % 3).ToArray();
        Assert(!game.Capture(modal, new("RunList", 1, 145)).Ready);
        Fake.ListIds = Fake.ListIds.Take(256).ToArray();
        Assert(game.Capture(modal, new("RunList", 1, 145)).Frame.choices.Count == 3);
        Fake.ListIds = new[] { 4007, 0 };  // a card the list does not name: nothing is offered
        Assert(!game.Capture(modal, new("RunList", 1, 145)).Ready);
        Fake.ListIds = null;
        modal.m_GroupedDataList = new();
        Assert(!game.Capture(modal, new("RunDialog", 6, 0)).Ready);
        modal.IsActive = false;
        bool closed = false;
        try { game.Submit(new("pass", Array.Empty<int>()), modal, "RunList"); }
        catch (InvalidOperationException) { closed = true; }
        Assert(closed && modal.Clicks == 2);
        Assert(!game.Capture(modal, new("RunList", 1, 6)).Ready);
        worker.currentViewType = "WaitInput";
        Game.Choice[] Capture(int step)
        {
            Fake.Step = worker.currentActType = step;
            return game.Capture(worker, new("WaitInput", step, 0)).Frame.choices.ToArray();
        }
        game.Submit(Capture(1).Single());
        Fake.TurnPlayer = 0;
        Assert(Capture(2).Length == 0);
        Assert(Capture(5).Select(c => c.api).SequenceEqual(new[] { "command", "pass" }));
        game.Submit(Capture(5).Last());
        Assert(!Fake.LastCancel);
        game.Submit(Capture(7).Single());
        game.Submit(Capture(8).Single());
        game.Submit(Capture(9).Single());
        Assert(Fake.LastCancel);
        // 0.1.23: the engine's flag gives the two rows of a choice of cards where the HUD's buttons are not active (the
        // client's list over the field), and the answer then goes to the engine; a button that is active is pressed.
        string Ends(int kind, int flag)
        {
            Fake.Step = worker.currentActType = kind;
            return string.Join(" ", game.Capture(worker, new("WaitInput", kind, 0, flag)).Frame.choices
                .Select(c => c.api).Where(a => a is "pass" or "finish"));
        }
        foreach (var (flag, rows) in new[] { (-1, ""), (0, ""), (1, "finish"), (2, "pass"), (3, "pass finish"), (4, "finish"), (6, "pass finish") })
            Assert(Ends(8, flag) == rows);
        Assert(Ends(7, 2) == "pass" && Ends(9, 0) == "finish" && Ends(9, 2) == "pass finish");
        Assert(Ends(2, 3) == "" && Ends(6, 7) == "" && Ends(5, 5) == "pass");  // below a choice of cards the flag is not read
        worker.NoDecide = true;  // each kind of a choice of cards by the flag alone
        Assert(Ends(7, 1) == "finish" && Ends(9, 1) == "finish" && Ends(9, 0) == "" && Ends(9, 2) == "pass");
        worker.NoDecide = false;
        worker.currentActType = 8;  // nor the flag of a prompt of another kind than the one the client is at
        Assert(!game.Capture(worker, new("WaitInput", 2, 0, 3)).Frame.choices.Any(c => c.api is "pass" or "finish"));
        Assert(!game.Capture(worker, new("WaitInput", 9, 0, 3)).Frame.choices.Any(c => c.api is "pass" or "finish"));
        int pressed = worker.Clicks;
        void Send(string api, int kind) => game.Submit(new(api, Array.Empty<int>()), worker, "WaitInput", worker.currentActType = kind);
        Fake.LastCancel = false;
        Send("finish", 8);
        Assert(Fake.LastCancel && worker.Clicks == pressed);
        Send("pass", 8);
        Assert(!Fake.LastCancel && worker.Clicks == pressed);
        Send("finish", 7);
        Assert(Fake.LastCancel && worker.Clicks == pressed);
        var direct = new List<string>();
        var kept = game.Trace;
        game.Trace = direct.Add;
        Send("pass", 9);
        game.Trace = kept;
        Assert(!Fake.LastCancel && worker.Clicks == pressed && direct.Single() == "pass sent to the engine, the HUD's button not active");
        Fake.Step = worker.currentActType = 8;
        Assert(game.Capture(worker, new("WaitInput", 8, 0, 1)).Frame.gate!.Contains(" close=False"));
        worker.IsActive = true;  // the client's list over the field, with its close button
        Assert(game.Capture(worker, new("WaitInput", 8, 0, 1)).Frame.gate!.Contains(" close=True"));
        worker.IsActive = false;
        Fake.LastCancel = true;
        Send("finish", 9);
        Send("pass", 5);
        Assert(Fake.LastCancel && worker.Clicks == pressed + 2);
        bool unsent = false;
        try { Send("pass", 6); }
        catch (InvalidOperationException) { unsent = true; }
        Assert(unsent && Fake.LastCancel && worker.Clicks == pressed + 2);
        Fake.Step = worker.currentActType = 9;
        worker.currentViewType = "RunDialog";
        var positions = game.Capture(worker, new("RunDialog", 10, 0)).Frame.choices;
        Assert(positions.Select(c => c.args[0]).SequenceEqual(new[] { 0, 2 }));
        worker.standType = "FaceAttackFaceDefense";
        positions = game.Capture(worker, new("RunDialog", 10, 0)).Frame.choices;
        Assert(positions.Select(c => c.args[0]).SequenceEqual(new[] { 0, 1 }));
        game.Submit(positions[1], worker, "RunDialog", 10);
        worker.activate = false;
        Assert(!game.Capture(worker, new("RunDialog", 10, 0)).Ready);
        worker.currentViewType = "RunList";
        Fake.Multi = true;
        var seen = new List<Bridge.Request>();
        var multi = new Bridge(Console.WriteLine, r =>
        {
            seen.Add(r);
            return Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, r.seq == 1 ? 2 : 0));
        }, stableMs: 0);
        // 0.1.26: where the client stands is logged as the list is answered with its cards, before they are sent.
        var answered = new List<string>();
        game.Trace = line => answered.Add(line + (Fake.Submitted == null ? "" : " (sent)"));
        multi.Effect("RunList", 1, 8);
        for (int tick = 0; tick < 10; tick++) multi.Tick(game, worker, true, tick * 100);
        game.Trace = null;
        Assert(answered.Single() == $"List 8 answered with 2: busy=1 toEngine=2 toMain=3 view=RunList prev=CardMove step=3 tasks=4 inputting=0 playing=1"
            + $" list={(worker.IsActive ? 1 : 0)}/1/0/1/0 kind={worker.m_ListType} selected=1 engine={Fake.ListGetItemMax()},{Fake.ListGetSelectMin()}-{Fake.ListGetSelectMax()},1");
        Assert(Fake.Submitted!.SequenceEqual(new[] { 2, 0 }));
        Assert(seen[1].frame.choices.All(c => c.args[0] != 2));
        Assert(seen[2].frame.choices.Single().api == "multi");
        Assert(seen.Count == 4 && !seen[3].armed);
        // A list answered with one card has no such line.
        Fake.Multi = false;
        int sent = Fake.Calls;
        answered.Clear();
        game.Trace = answered.Add;
        var one = new Bridge(Console.WriteLine, r => Task.FromResult<Bridge.Reply?>(new(r.duel, r.seq, 0)), stableMs: 0);
        one.Effect("RunList", 1, 8);
        for (int tick = 0; tick < 10; tick++) one.Tick(game, worker, true, tick * 100);
        game.Trace = null;
        Assert(Fake.Calls == sent + 1 && answered.All(line => !line.StartsWith("List ")));
    }
}

// The parts of MD's EffectTaskRunDialog (Assembly-CSharp) the 0.1.12 export
// reads: the task's fields and the closures of RunDialog's result callbacks.
namespace Il2CppYgomGame.Duel
{
    public enum DialogType { Ok, Info, Confirm, YesNo, Effect, Sort, Select, Phase, SelType, SelAttr, SelStand, SelCoin, SelDice, SelNum }

    public class EffectTaskRunDialog
    {
        public bool finished { get; set; }
        public DialogType type { get; set; }
        public int textId { get; set; }
        public int dwParam { get; set; }
        public string? text { get; set; }

        public class __c__DisplayClass14_0
        {
            public List<int> typeList { get; set; } = new();
            public EffectTaskRunDialog? __4__this { get; set; }
        }

        public class __c__DisplayClass14_1
        {
            public List<int> attrList { get; set; } = new();
            public EffectTaskRunDialog? __4__this { get; set; }
        }

        public class __c__DisplayClass14_2
        {
            public List<int> pips { get; set; } = new();
            public EffectTaskRunDialog? __4__this { get; set; }
        }

        public class __c__DisplayClass14_3
        {
            public int min { get; set; }
            public int step { get; set; }
            public EffectTaskRunDialog? __4__this { get; set; }
        }
    }
}
