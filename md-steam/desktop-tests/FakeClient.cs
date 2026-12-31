using MirrorForce.MD;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Text.Json;
using Il2CppYgomGame.Duel;

static class Fake
{
    public enum Command { Attack = 0, Summon = 4, SummonSp = 2, Action = 3, Decide = 12, Draw = 13, Surrender = 11, Look = 1 }
    public enum Phase { Main = 2, Battle = 3, End = 5 }
    public struct Basic { public int Atk, Def, Type; public short Level; public byte Rank; }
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
    public static string CachedGameMode { get; set; } = "Room";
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
    public static bool Swapped;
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
        z == 13 ? Instance : z == 0 && i > 0 ? 9100 + (Swapped && i is 2 or 3 ? 5-i : i) : z == 16 && i > 0 ? 9200 + p * 10 + i
        : z == 14 ? 9300 + i : p * 50 + z + 10;
    // The local graveyard: GraveCount cards, slot 0 is 4041 (uid 76), slot i > 0 is 5000 + i.
    public static int GraveCount = 1;
    // The local Extra Deck: ExtraCount face-down cards, slot i is 6000 + i (uid 9300 + i).
    public static int ExtraCount;
    public static void GetCardBasicVal(int p, int z, int i, ref Basic b)
        => b = new Basic { Type = 1, Atk = 2500, Def = 2100, Level = 7, Rank = 0 };
    public static int GetThisCardOverlayNum(int p, int z) => p == 1 && z == 0 ? Materials.Length : 0;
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
    public static int ListGetItemMsg(int i) => 0;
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
    public static string CachedGameMode => "Room";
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
