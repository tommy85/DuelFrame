using System.Reflection;
using System.Text.Json;

namespace MirrorForce.MD;

internal sealed partial class Game
{
    // Canonical bridge numbers are stable even if a client changes an enum ordinal.
    static readonly string[] Commands = {
        "Attack","Look","SummonSp","Action","Summon","Reverse","SetMonst","Set","Pendulum",
        "TurnAtk","TurnDef","Surrender","Decide","Draw"
    };
    // md-gy-command/2 (TR-09): MD numbers its own graveyard commands from the
    // zone. Command 0 only opens MD's graveyard list and names no card;
    // command k >= 1 acts on slot k-1, so the top card is k = n. Every request
    // declares it (gy_command). Banished commands keep k = slot.
    internal const int Grave = 16, GyCommand = 2;
    // md-ed-command/2: MD numbers its own Extra Deck commands the same way.
    // Command 0 only opens MD's Extra Deck list (RunList 39) and names no card;
    // command k >= 1 acts on slot k-1, so the last card is k = n. Up to 0.1.10
    // the plugin read k as the slot: each row named the next card and the last
    // card was never asked. Every request declares it (ed_command).
    internal const int Extra = 14, EdCommand = 2;
    // md-attack-targets/1: every Attack command row carries MD's own
    // GetAttackTargetMask(player, zone) for its attacker (Choice.attack_targets),
    // read while the menu is built, before any answer: bit z (0-6) the
    // opponent's monster in zone z, bit 7 a direct attack. The service writes a
    // direct attack (YGOPro's flag of MSG_SELECT_BATTLECMD) from bit 7 only.
    // Every request declares it (attack_targets).
    internal const int AttackTargets = 1;
    static readonly string[] Dialogs = {
        "Ok","Info","Confirm","YesNo","Effect","Sort","Select","Phase","SelType","SelAttr",
        "SelStand","SelCoin","SelDice","SelNum","Final","Result","Discard","Ritual","Update","Close"
    };

    static int CommandNumber(Type type, int canonical)
    {
        if (!Enum.TryParse(type, Commands[canonical], out object? id)) return -1;
        return Convert.ToInt32(id);
    }

    static bool Enabled(object? owner, string name) =>
        owner != null && owner.GetType().GetProperty(name)?.GetValue(owner) is true;

    static object? ListCancelButton(object? hud)
    {
        var list = hud?.GetType().GetProperty("cardSelectionList")?.GetValue(hud);
        if (!Enabled(list, "IsActive")) return null;
        var button = list!.GetType().GetProperty("m_CloseButton")?.GetValue(list);
        var obj = button?.GetType().GetProperty("gameObject")?.GetValue(button);
        return Enabled(obj, "activeInHierarchy") ? button : null;
    }

    Frame Menu(object worker, Prompt prompt, Board board, List<int> keys, Dictionary<int, Card> visible,
        Dictionary<int, int> materials, bool input, IMenuTrace? told = null)
    {
        int me = board.my_player;
        var choices = new List<Choice>();
        var hud = worker.GetType().GetProperty("duelHUD")?.GetValue(worker);
        int type = prompt.A;
        Selection? selection = null;
        switch (prompt.Name)
        {
            case "WaitInput":
                // A question asked before the client's prompt (prompt.Real) is no act of the client's.
                if (prompt.Real == null)
                {
                    type = Convert.ToInt32(Read(worker, "currentActType"));
                    if (type == 0 && prompt.A is >= 1 and <= 9) type = prompt.A;
                }
                // The flag is the prompt's: it is read only where the kind the client is at is the prompt's own kind.
                Wait(type, board, choices, hud, visible, told, prompt.A == type ? prompt.C : -1);
                break;
            case "RunDialog":
                Dialog(type, prompt.B, prompt.C, choices, visible, worker, input, told == null);
                break;
            case "RunList" when prompt.A == me:
                type = prompt.B;
                selection = ListMenu(prompt, choices, keys, visible, materials, hud, told);
                break;
        }
        return new Frame(board, prompt.Name, type, choices, selection);
    }

    void Wait(int type, Board board, List<Choice> options, object? hud, Dictionary<int, Card> visible, IMenuTrace? told = null, int flag = -1)
    {
        int me = board.my_player;
        if (type < 1 || type > 9 || (type <= 3 && board.turn_player != me)) return;
        var cmdType = CommandMethod().GetParameters()[3].ParameterType;
        bool Available(uint mask, int canonical)
        {
            int id = CommandNumber(cmdType, canonical);
            return id >= 0 && id < 32 && (mask & (1u << id)) != 0;
        }
        uint Mask(int p, int z, int i) => (uint)Call("ComGetCommandMask", p, z, i);
        void AddCommands(int z, int k, int card)
        {
            uint mask = Mask(me, z, k);
            for (int command = 0; command <= 10; command++)
                if (command != 1 && Available(mask, command))
                    options.Add(new Choice("command", new[] { me, z, k, command }, card,
                        attack_targets: command == 0 ? Number("GetAttackTargetMask", me, z) : (int?)null));
        }
        if (type == 1)
        {
            if (Available(Mask(me, 15, 0), 13))
                options.Add(new Choice("draw", new[] { me, 15, 0, 13 }));
            return;
        }
        if (told is { Zones: not 0 })
        {
            // 0.1.14: the zones of a monster whose position Master Duel asks for, asked first as YGOPro asks them
            // (Told.Open): the mask that comes with the dialog, bit 16 * player + zone.
            for (int k = 0; k < 32; k++)
                if ((told.Zones >> k & 1) != 0)
                    options.Add(new Choice("target", new[] { k >> 4, k & 15, 0, 12 }));
            return;
        }
        foreach (var c in board.cards)
        {
            if (c.player != me && type < 7) continue;
            if (type >= 7)
            {
                // 0.1.14: a card of a graveyard or an Extra Deck is asked as it is commanded, at its slot + 1
                // (md-gy-command/2, md-ed-command/2); the row names the slot, and Submit adds the 1.
                if (Available(Mask(c.player, c.locate, c.index + (c.locate is Grave or Extra ? 1 : 0)), 12))
                    options.Add(new Choice("target", new[] { c.player, c.locate, c.index, 12 }, c.card_id));
                continue;
            }
            if (c.locate is Grave or Extra)
            {
                // The zone entry before slot 0, then each card as k = slot + 1.
                if (c.index == 0) AddCommands(c.locate, 0, 0);
                AddCommands(c.locate, c.index + 1, c.card_id);
                continue;
            }
            AddCommands(c.locate, c.index, c.card_id);
        }
#if DUELFRAME_DESKTOP
        if (type is 4 or 5)
        {
            // Some delayed effects no longer have a field slot. The
            // client commands the entry by its position in this window.
            int count = Bound(Number("ListGetItemMax"), 256);
            for (int k = 0; k < count; k++)
            {
                int uid = Number("ListGetItemUniqueID", k);
                int flags = Number("ListGetItemAttribute", k);
                int[]? slot = visible.TryGetValue(uid, out var x) ? new[] { x.player, x.locate, x.index } : null;
                options.Add(new Choice("command", new[] { me, 18, k, 3 },
                    Math.Max(0, Number("ListGetItemID", k)), Number("ListGetItemMsg", k),
                    candidate_slot: slot, phase_item: flags >> 16 & 7));
            }
        }
#else
        if (type == 4) TimingRows(me, options, hud, visible);
#endif
        bool openHand = told != null;
#if DUELFRAME_DESKTOP
        openHand |= DesktopOnline;
#endif
        if (type >= 7 && openHand)
        {
            // 0.1.17: the other player's hand while it is held open to this one (HandOpen). The board has none of
            // its cards; the facts name them ("hand", Told.Facts). One of them to choose is asked as YGOPro asks
            // it once the hand is confirmed. Up to 0.1.16 no row was offered and the prompt stood still.
            for (int i = 0; i < board.counts[1 - me][13]; i++)
            {
#if DUELFRAME_DESKTOP
                // An offline trace still obtains its visibility from the local DLL.
                if (DesktopOnline && currentOrder != null)
                {
                    if (type == 8 && currentOrder.hand_uid > 0 && currentOrder.row.args[2] == i
                            && openHandPlayer == 1 - me && Available(Mask(1 - me, 13, i), 12)
                            && Number("GetCardUniqueID", 1 - me, 13, i) == currentOrder.hand_uid)
                        options.Add(new Choice("target", new[] { 1 - me, 13, i, 12 }, CardOf(currentOrder.hand_uid)));
                    continue;
                }
#endif
                if (HandOpen(1 - me, i) && Available(Mask(1 - me, 13, i), 12))
                    options.Add(new Choice("target", new[] { 1 - me, 13, i, 12 }, CardOf(Number("GetCardUniqueID", 1 - me, 13, i))));
            }
        }
        if (type >= 7)
        {
            // Empty locations can be legal choices. Never inspect an unknown card to find one.
            for (int p = 0; p < 2; p++)
                for (int z = 0; z <= 12; z++)
                    if (board.counts[p][z] == 0 && Available(Mask(p, z, 0), 12))
                        options.Add(new Choice("target", new[] { p, z, 0, 12 }));
        }
        if (type is 2 or 3) Phases(options);
        // CheckTiming and CheckChain can surface the same list overlay as
        // RunList. Its Cancel button is independent of the field HUD.
        // 0.1.23: with a choice of cards the engine says whether it may be left (bit 1 of the prompt's third argument) or
        // ended with what is picked (bits 0 and 2); -1 and 0 say neither, and a question asked before the client's
        // prompt carries -1. The HUD's two buttons say the same while the cards are picked on the field (real client,
        // t16: 59 of 59 prompts). While the client shows the cards in its list over the field both are inactive (t16: 2
        // prompts with bit 0, 33166263's one or two cards; 1 with bit 1): no row was offered, so a choice of up to so
        // many cards had to be made in full and one that may be left could not be. The offline driver reads the flag.
        bool leave = type >= 7 && flag > 0 && (flag & 2) != 0, end = type >= 7 && flag > 0 && (flag & 5) != 0;
        if (type >= 4 && (leave || Enabled(hud, "isCancelButtonActivated")
                || (type <= 6 && ListCancelButton(hud) != null)))
            options.Add(new Choice("pass", Array.Empty<int>()));
        if (type >= 7 && (end || Enabled(hud, "isDecisionButtonActivated")))
            options.Add(new Choice("finish", Array.Empty<int>()));
    }

    // MD's CheckTiming list (WaitInput 4) also lists activations its command
    // masks leave out: an own card in the GY or banished pile reads Look only,
    // e.g. a GY trigger in the End Phase. YGOPro offers them in
    // MSG_SELECT_CHAIN. Each such listed card gets one Action row unless its
    // mask already offers one; EngineActions submits it through the list.
    // A graveyard card at slot s is command s + 1, as its mask row would be.
    void TimingRows(int me, List<Choice> options, object? hud, Dictionary<int, Card> visible)
    {
        if (TimingList(hud) is not object list) return;
        List<int> uids;
        try { uids = ListedUids(list); }
        catch (Exception e)
        {
            string text = "CheckTiming list not read: " + e.GetBaseException().Message;
            if (text != listError) notes.Enqueue(listError = text);
            return;
        }
        foreach (int uid in uids)
        {
            if (!visible.TryGetValue(uid, out var card) || card.player != me || card.locate is not (16 or 17))
                continue;
            int k = card.locate == Grave ? card.index + 1 : card.index;
            if (options.Any(o => o.api == "command" && o.args[1] == card.locate && o.args[2] == k && o.args[3] == 3))
                continue;
            options.Add(new Choice("command", new[] { me, card.locate, k, 3 }, card.card_id));
        }
    }

    static object? TimingList(object? hud)
    {
        var list = hud?.GetType().GetProperty("cardSelectionList")?.GetValue(hud);
        return Enabled(list, "IsActive")
            && list!.GetType().GetProperty("m_ListType")?.GetValue(list)?.ToString() == "CheckTiming" ? list : null;
    }

    // The unique ids of the cards a selection list shows, once each, in MD's order.
    static List<int> ListedUids(object list)
    {
        var uids = new List<int>();
        var items = list.GetType().GetProperty("m_GroupedDataList")?.GetValue(list)
            ?? throw new MissingMemberException("CardSelectionList", "m_GroupedDataList");
        var size = items.GetType().GetProperty("Count")
            ?? throw new MissingMemberException(items.GetType().Name, "Count");
        var at = items.GetType().GetMethod("get_Item", new[] { typeof(int) })
            ?? throw new MissingMethodException(items.GetType().Name, "get_Item");
        int count = Bound(Convert.ToInt32(size.GetValue(items)), 256);
        for (int i = 0; i < count; i++)
        {
            var item = at.Invoke(items, new object[] { i });
            var uid = item?.GetType().GetProperty("uniqueid")?.GetValue(item)
                ?? throw new MissingMemberException("ListCardData", "uniqueid");
            int id = Convert.ToInt32(uid);
            if (id > 0 && !uids.Contains(id)) uids.Add(id);
        }
        return uids;
    }

    void Phases(List<Choice> options)
    {
        uint phases = (uint)Call("ComGetMovablePhase");
        foreach (int phase in new[] { 3, 4, 5 })
            if ((phases & (1u << phase)) != 0)
                options.Add(new Choice("phase", new[] { phase }));
    }

    static object? StandOperation(object worker) =>
        worker.GetType().GetProperty("selectStandOperation")?.GetValue(worker);

    static int[] Stances(object operation) =>
        operation.GetType().GetProperty("standType")?.GetValue(operation)?.ToString() switch
        {
            "FaceAttackFaceDefense" => new[] { 0, 1 },
            "FaceAttackBackDefense" => new[] { 0, 2 },
            "FaceDefenseBackDefense" => new[] { 1, 2 },
            "All" => new[] { 0, 1, 2 },
            _ => Array.Empty<int>()
        };

    void Dialog(int type, int text, int c, List<Choice> options, Dictionary<int, Card> visible, object worker, bool input, bool native)
    {
        if (type is 2 or 3 or 4)
        {
            int card = 0;
            int size = Mixed(text) ? Bound(Number("DialogGetMixNum"), 64) : 0;
            for (int i = 0; i < size; i++)
                if (Call("DialogGetMixType", i).ToString() == "InsCard")
                {
                    int id = Number("DialogGetMixData", i);
                    if (visible.Values.Any(c => c.card_id == id)) card = id;
                    break;
                }
            options.Add(new Choice("dialog", new[] { 1 }, card, text));
            options.Add(new Choice("dialog", new[] { 0 }, card, text));
        }
        else if (type == 7) Phases(options);
        else if (type == 10)
        {
            var operation = StandOperation(worker);
            if (operation != null && Enabled(operation, "activate"))
                foreach (var (i, k) in Stances(operation).Select((i, k) => (i, k)))
                    options.Add(new Choice("dialog", new[] { i }, value: k));
        }
        // 0.1.14: the choices Master Duel lists nowhere but in its own pull-down, from the event's third argument, each
        // with the number that answers it (value).
        else if (type == 8)  // the Types of the mask; the answer is the number
        {
            for (int k = 1; k < 26; k++)
                if ((c >> k & 1) != 0) options.Add(new Choice("dialog", new[] { k }, value: k));
        }
        else if (type == 9)  // the Attributes of the mask; the answer is the bit
        {
            for (int k = 1; k < 8; k++)
                if ((c >> 16 + k & 1) != 0) options.Add(new Choice("dialog", new[] { k }, value: 1 << k));
        }
        else if (type == 13)  // most, step, least, text; the answer is the number
        {
            int step = (c >> 20 & 15) == 0 ? 1 : c >> 20 & 15;
            for (int k = c >> 16 & 15; k <= (c >> 24 & 255); k += step)
                options.Add(new Choice("dialog", new[] { k }, value: k));
        }
        else if (type == 11)  // a side of the coin
        {
            options.Add(new Choice("dialog", new[] { 0 }, value: 0));
            options.Add(new Choice("dialog", new[] { 1 }, value: 1));
        }
        else if (type == 6)
        {
            // A Select names its card (InsCard); items that list that card's
            // effect texts read (n << 16) | card id. MD adds its own back entry
            // as the default item (text 428 in Steam 2.9). YGOPro's
            // SELECT_OPTION has no such entry: client navigation is never an option.
            int card = Mixed(text) ? DialogCard() : 0;
            int size = Bound(Number("DialogGetSelectItemNum"), 256);
            for (int i = 0; i < size; i++)
            {
                if (!(bool)Call("DialogGetSelectItemEnable", i)) continue;
                int str = Number("DialogGetSelectItemStr", i);
                bool own = card > 0 && (str & 0xFFFF) == card;
                if (!own && (bool)Call("DialogGetSelectItemDefault", i))
                {
#if DUELFRAME_DESKTOP
                    // Declining the synthetic activation prompt is sent as
                    // this native entry. It never becomes an SDK option.
                    if (!native || !DesktopOnline) continue;
#else
                    continue;
#endif
                }
                options.Add(new Choice("dialog", new[] { i }, 0, str, md_effect: own ? str >> 16 : null));
            }
        }
    }

    // 0.1.12: RunDialog SelType (8), SelAttr (9), SelCoin (11), SelDice (12)
    // and SelNum (13) list nothing through DialogGetSelectItem*. MD's
    // EffectTaskRunDialog.RunDialog builds the list itself and the dialog's
    // result callback answers from it. ExportDialog reads that list for the
    // plugin log only: the dialog whose result callback belongs to an
    // unfinished RunDialog task of this subtype (pull-down, dice or coin), the
    // callback's closure (typeList, attrList, pips, or min and step) and the
    // task (type, textId, dwParam, text). Read-only: property getters and list
    // reads, never a setter, Select, SetResult or Click. Nothing here offers a
    // choice or derives an answer.
    internal static readonly int[] ExportedDialogs = { 8, 9, 11, 12, 13 };
    static readonly string[] ResultDialogs = { "pullDownDialog", "diceDialog", "coinDialog" };
    static readonly string[] ClosureLists = { "typeList", "attrList", "pips" };

    // Ready: Text is the export (JSON); otherwise Text says what was read.
    public sealed record DialogExport(bool Ready, string Text);

    public DialogExport ExportDialog(object worker, int subtype)
    {
        var seen = new List<string>();
        try
        {
            RequireDuel();
            var taskType = engine.Assembly.GetType("Il2CppYgomGame.Duel.EffectTaskRunDialog")
                ?? throw new TypeLoadException("EffectTaskRunDialog not found");
            var closures = taskType.GetNestedTypes().Where(t => t.GetProperty("__4__this") != null).ToArray();
            foreach (string name in ResultDialogs)
            {
                var dialog = Get(worker, name);
                var callback = Get(dialog, "resultCallback");
                var target = Get(callback, "m_target") ?? Get(callback, "Target");
                if (target == null)
                {
                    seen.Add(name + (dialog == null ? " none" : callback == null ? " no callback" : " no target"));
                    continue;
                }
                // SelCoin's callback is a method of the task itself; the
                // others are closures that keep the task in __4__this.
                object? closure = null, task = As(target, taskType);
                if (task == null)
                {
                    closure = closures.Select(t => As(target, t)).FirstOrDefault(c => c != null);
                    task = Get(closure, "__4__this");
                }
                string kind = Get(task, "type")?.ToString() ?? "?";
                bool finished = Get(task, "finished") is true;
                if (task == null || finished || Array.IndexOf(Dialogs, kind) != subtype)
                {
                    seen.Add($"{name} callback {target.GetType().Name} task {kind}" + (finished ? " finished" : ""));
                    continue;
                }
                return new(true, JsonSerializer.Serialize(Describe(name, dialog!, closure, task, subtype)));
            }
        }
        catch (Exception e) { seen.Add("error: " + e.GetBaseException().Message); }
        return new(false, string.Join("; ", seen));
    }

    Dictionary<string, object?> Describe(string name, object dialog, object? closure, object task, int subtype)
    {
        var labels = Values(Get(dialog, "selectionList"))?.Select(x => x?.ToString()).ToList();
        string? field = ClosureLists.FirstOrDefault(f => closure?.GetType().GetProperty(f) is not null);
        var values = field == null ? null : Values(Get(closure, field))?.Select(x => Convert.ToInt32(x)).ToList();
        var picked = Values(Get(dialog, "result"))?.Select(x => Convert.ToInt32(x)).ToList();
        int? Int(object? owner, string member) => Get(owner, member) is object value ? Convert.ToInt32(value) : null;
        int count = Math.Max(labels?.Count ?? 0, values?.Count ?? 0);
        int dw = Int(task, "dwParam") ?? 0;
        var decide = Get(dialog, "decideButton");
        return new()
        {
            ["subtype"] = subtype,
            ["dialog"] = name,
            ["task_type"] = Get(task, "type")?.ToString(),
            ["task_type_value"] = Int(task, "type"),
            ["text_id"] = Int(task, "textId"),
            ["dw_param"] = dw,
            ["dw_param_hex"] = "0x" + dw.ToString("X8"),
            ["text"] = Get(task, "text")?.ToString(),
            ["message"] = Safe(() => Get(Get(dialog, "textMessage"), "text")?.ToString()),
            ["closure"] = closure?.GetType().Name,
            ["list_field"] = field,
            ["min"] = Int(closure, "min"),
            ["step"] = Int(closure, "step"),
            ["select_num"] = Int(dialog, "selectNum"),
            ["k_count"] = values?.Count,
            ["label_count"] = labels?.Count,
            ["items"] = Enumerable.Range(0, count).Select(i => new
            {
                i,
                k = values != null && i < values.Count ? values[i] : (int?)null,
                label = labels != null && i < labels.Count ? labels[i] : null
            }).ToList(),
            ["picked"] = picked,
            // The pull-down keeps labels only: it has no per-item enabled state.
            ["showing"] = Safe(() => Get(dialog, "isShowing")),
            ["opening"] = Safe(() => Get(dialog, "isOpening")),
            ["active"] = Safe(() => Get(Get(dialog, "gameObject"), "activeInHierarchy")),
            ["decide_active"] = Safe(() => Get(Get(decide, "gameObject"), "activeInHierarchy")),
            ["decide_interactable"] = Safe(() => Get(decide, "interactable")),
            ["coin_result"] = name == "coinDialog" ? Safe(() => Get(dialog, "result")?.ToString()) : null,
            ["engine_select_items"] = Safe(() => Number("DialogGetSelectItemNum"))
        };
    }

    // A property of owner, most derived declaration first, so that a
    // redeclared name is not ambiguous; null when owner or the name is absent.
    static object? Get(object? owner, string name)
    {
        for (var type = owner?.GetType(); type != null; type = type.BaseType)
        {
            var p = type.GetProperty(name, BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly);
            if (p != null && p.GetIndexParameters().Length == 0) return p.GetValue(owner);
        }
        return null;
    }

    // An optional field of the export: a failed read is recorded, not fatal.
    static object? Safe(Func<object?> read)
    {
        try { return read(); }
        catch (Exception e) { return "error: " + e.GetBaseException().Message; }
    }

    // An Il2Cpp object as one of its proxy types, or null (Il2CppObjectBase.TryCast).
    static object? As(object obj, Type type)
    {
        if (type.IsInstanceOfType(obj)) return obj;
        var cast = obj.GetType().GetMethods().FirstOrDefault(m => m.Name == "TryCast"
            && m.IsGenericMethodDefinition && m.GetParameters().Length == 0);
        return cast?.MakeGenericMethod(type).Invoke(obj, null);
    }

    // The items of an Il2Cpp or managed list, in order.
    static List<object?>? Values(object? list)
    {
        var size = list?.GetType().GetProperty("Count");
        var at = list?.GetType().GetMethod("get_Item", new[] { typeof(int) });
        if (size == null || at == null) return null;
        int count = Bound(Convert.ToInt32(size.GetValue(list)), 256);
        return Enumerable.Range(0, count).Select(i => at.Invoke(list, new object[] { i })).ToList();
    }

    int DialogCard()
    {
        int size = Bound(Number("DialogGetMixNum"), 64);
        for (int i = 0; i < size; i++)
            if (Call("DialogGetMixType", i).ToString() == "InsCard")
                return Number("DialogGetMixData", i);
        return 0;
    }

    // Use exactly the Python catalogue and order for typed searches.
    sealed record NameMenu(string Kind, int[] Ids);
    Dictionary<int, NameMenu>? nameMenus;
    static Dictionary<int, NameMenu> ReadMenus(Stream input)
    {
        using var tables = JsonDocument.Parse(input);
        var root = tables.RootElement;
        if (root.GetProperty("schema").GetString() != "duelframe.declarations/1")
            throw new InvalidOperationException("Unsupported declaration catalogue");
        var loaded = root.GetProperty("menus").EnumerateObject().ToDictionary(x => int.Parse(x.Name),
            x => new NameMenu(x.Value.GetProperty("kind").GetString()!,
                x.Value.GetProperty("ids").EnumerateArray().Select(v => v.GetInt32()).ToArray()));
        foreach (var (type, kind) in new[] { (140,"card"), (141,"main"), (143,"monster"), (147,"normal") })
            if (!loaded.TryGetValue(type, out var menu) || menu.Kind != kind || menu.Ids.Length == 0 ||
                    menu.Ids.Any(id => id <= 0) || menu.Ids.Distinct().Count() != menu.Ids.Length)
                throw new InvalidDataException("Invalid declaration catalogue");
        return loaded;
    }

    internal void LoadDeclarations(byte[] data, string digest)
    {
        string actual = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(data));
        if (!actual.Equals(digest, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Declaration catalogue checksum mismatch");
        using var input = new MemoryStream(data, writable:false);
        nameMenus = ReadMenus(input);
    }

    NameMenu? TypedMenu(int type)
    {
        var kind = type switch { 140 => "card", 141 => "main", 143 => "monster", 147 => "normal", _ => null };
        if (kind == null) return null;
        if (nameMenus == null)
        {
            // Standalone fixtures have no desktop lease. The Windows plugin
            // has no embedded table and requires a verified session instead.
            using var input = typeof(Game).Assembly.GetManifestResourceStream("DuelFrame.Declarations")
                ?? throw new InvalidOperationException("No declaration catalogue for this session");
            nameMenus = ReadMenus(input);
        }
        if (!nameMenus.TryGetValue(type, out var menu) || menu.Kind != kind || menu.Ids.Length == 0)
            throw new InvalidOperationException("Missing or mismatched name catalogue");
        return menu;
    }

    internal Selection? NameOptions(int type, List<Choice> options)
    {
        if (TypedMenu(type) is not NameMenu menu) return null;
        int[] names = menu.Ids;
        for (int i = 0; i < names.Length; i++) options.Add(new Choice("list", new[] { i }, names[i]));
        return new Selection(1, 1, names.Length, false, Array.Empty<int>(), declaration: menu.Kind);
    }
    Selection? ListMenu(Prompt prompt, List<Choice> options, List<int> keys,
        Dictionary<int, Card> visible, Dictionary<int, int> materials, object? hud, IMenuTrace? told = null)
    {
        int type = prompt.B;
        // ListType SelAll... (140 to 149) offers names, not physical cards: a bounded list
        // the engine enumerates for the local player. 0.1.16: every kind of them, and each
        // card the list has once, at its first place (SelAllIndeck, 145, lists every card of
        // the own deck: client-t7 g306 stalled on it).
        // 0.1.17: the engine's order is not sent. Of the own deck's cards (145) it is the deck's, top first: the rows
        // are in the order of the cards' numbers, and a row's argument is its place among them.
        if (type >= 140 && type <= 149)
        {
            if (NameOptions(type, options) is Selection typed) return typed;
            if ((bool)Call("ListIsMultiMode")) return null;
            int names = Number("ListGetItemMax");
            if (names < 0 || names > 256) return null;  // more than is read of a list: no rows, as the driver has none
            var cards = new SortedSet<int>();
            for (int i = 0; i < names; i++)
            {
                int cid = Number("ListGetItemID", i);
                if (cid <= 0) return null;
                cards.Add(cid);
            }
            if (cards.Count == 0) return null;
            options.AddRange(cards.Select((cid, k) => new Choice("list", new[] { k }, cid)));
            return new Selection(1, 1, cards.Count, false, Array.Empty<int>());
        }
        if (type < 6 || type > 138) return null;
        bool multi = (bool)Call("ListIsMultiMode");
        int min = Bound(Number("ListGetSelectMin"), 256), max = Bound(Number("ListGetSelectMax"), 256);
        int count = Bound(Number("ListGetItemMax"), 256);
        if (min > max || min > count || max == 0 || (type == 138 && multi)) return null;
        var items = new List<Choice>();
        var material = new List<bool>();
        for (int i = 0; i < count; i++)
        {
            if (type == 138)
            {
                items.Add(new Choice("blind", new[] { i }));
                material.Add(false);
                continue;
            }
            int uid = Number("ListGetItemUniqueID", i);
            int flags = Number("ListGetItemAttribute", i);
            var card = visible.GetValueOrDefault(uid);
            int[]? slot = card == null ? null : new[] {card.player, card.locate, card.index};
            // Only explicitly offered own-deck search items disclose new card identities.
            bool deck = card == null && (flags & 0x803f) == 4;
            // The material depth is relative to its host, not a field slot.
            int xyz = card == null && !deck ? materials.GetValueOrDefault(uid) : 0;
            // 0.1.14: the list names a card it has the number of, wherever the card lies. A card it shows by its
            // back has none, and the row tells the player and the place it is taken from instead (candidate_pile).
            int id = card != null ? card.card_id : xyz != 0 ? xyz : Math.Max(0, Number("ListGetItemID", i));
            if (id != 0) told?.Met(uid);
            int[]? pile = id != 0 ? null : new[] { Seat() ^ (flags >> 15 & 1), Number("ListGetItemFrom", i) };
            keys.Add(uid);
            items.Add(new Choice(multi ? "pick" : "list", new[] { i }, id,
#if DUELFRAME_DESKTOP
                text_id: Number("ListGetItemMsg", i),
                material_slot: xyz > 0 && currentOrder?.materials != null ? materialSlots.GetValueOrDefault(uid) : null,
#endif
                candidate_slot: slot, own_deck_candidate: deck && id > 0, candidate_pile: pile));
            material.Add(xyz > 0);
        }
        var picked = prompt.Picks;
        Copies? copies = null;
        var named = items.Where((_, k) => material[k]).Select(c => c.card_id).ToList();
        bool legacy = true;
#if DUELFRAME_DESKTOP
        legacy = currentOrder?.materials == null;
#endif
        if (legacy && named.Distinct().Count() < named.Count)
        {
            // The service cannot tell copies of one card apart. When every row
            // is a copy of one card, or a list taking several cards repeats
            // one, the first rows in MD's order are the local answer.
            bool same = material.All(m => m) && named.Distinct().Count() == 1;
            if ((same || max > 1) && min >= 1 && picked.Count == 0)
                copies = new Copies(
                    multi ? new Choice("multi", items.Take(min).Select(c => c.args[0]).ToArray()) : items[0],
                    items.Select(c => c.args[0]).ToArray(), items.Select(c => c.card_id).ToArray());
            // A list taking one card offers each material card once, as its
            // first row: choosing a copy is choosing the card.
            if (max == 1)
            {
                var first = new HashSet<int>();
                items = items.Where((c, k) => !material[k] || first.Add(c.card_id)).ToList();
            }
        }
        string identity = JsonSerializer.Serialize(new { type, keys, items, min, max, multi });
        if (picked.Count > 0 && identity != prompt.ListIdentity) return null;
        prompt.ListIdentity = identity;
        if (picked.Count < max)
            options.AddRange(items.Where(item => !picked.Contains(item.args[0])));
        if (multi && picked.Count >= min)
            options.Add(new Choice("multi", picked.ToArray()));
        var list = hud?.GetType().GetProperty("cardSelectionList")?.GetValue(hud);
        if (picked.Count == 0 && (Enabled(list, "isCancelable") || (!multi && min == 0)))
            options.Add(new Choice("pass", Array.Empty<int>()));
        return new Selection(min, max, count, multi, picked.ToArray(), copies);
    }
}
