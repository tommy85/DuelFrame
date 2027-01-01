using System.Reflection;

namespace MirrorForce.MD;

internal sealed partial class Game
{
    internal string DesktopMode = "";
    internal bool DesktopOnline => DesktopMode is "room" or "ranked" or "rating";
    public bool Allowed
    {
        get
        {
            if (!DesktopOnline || IsReplay) return false;
            var mode = Read(engine, "CachedGameMode");
            // One lease identifies one exact queue, even when the UI
            // shares its ranked control across Rank and Rate.
            return DesktopMode switch
            {
                "room" => mode is string room ? room == "Room" : Convert.ToInt32(mode) == 10,
                "ranked" => mode is string rank ? rank == "Rank" : Convert.ToInt32(mode) == 3,
                "rating" => mode is string rate ? rate == "Rate" : Convert.ToInt32(mode) == 19,
                _ => false
            };
        }
    }
    static bool CanReadPrompt(bool mine, bool ready) => mine && ready;

    void RequireDuel()
    {
        if (!Allowed) throw new InvalidOperationException("inactive duel session");
        int me = Seat();
        if (!(bool)Call("IsHuman", me))
            throw new InvalidOperationException("local seat is not human");
    }

    // What is written to the loader's log about an answer, when the plugin sets it.
    internal Action<string>? Trace;

    // 0.1.26: where the client stands, for the log: after a line that tells of a prompt standing still, and where a list
    // is answered with several cards (real client, t17 g452: the other side's Extra Deck listed to banish 1 to 3 of its
    // cards, three answered, and no effect after it). Each part is read by the client's own name for it, and reads "?"
    // in a client that has none:
    //   busy       the engine's thread waits for an answer (Engine.isBusyCheck; an answer the thread takes clears it)
    //   toEngine   answers queued for that thread (ToEngineQueue); toMain: effects queued for the client (ToMainQueue)
    //   view, prev, step, tasks, inputting: the worker's views, its step, its queued effects and its input flag
    //   playing    a card's effect is playing (a list is opened once none is and the list of before has closed)
    //   list       the selection list: active/open/opening/closing/waiting for input; its kind; how many are selected
    //   engine     the engine's list: its cards, the fewest and the most to take, whether it takes several
    internal string State(object worker)
    {
        const BindingFlags any = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static | BindingFlags.Instance;
        static object? Member(object? owner, string name)
        {
            if (owner == null) throw new NullReferenceException(name);
            var type = owner as Type ?? owner.GetType();
            object? self = owner is Type ? null : owner;
            if (type.GetProperty(name, any) is PropertyInfo property) return property.GetValue(self);
            if (type.GetField(name, any) is FieldInfo field) return field.GetValue(self);
            throw new MissingMemberException(type.Name, name);
        }
        // How many a list or a queue holds. The two queues between the threads are of the client's own kind and count
        // themselves too (real client, t18a). No other member of theirs is read.
        static object? Size(object? held) => held == null ? null : Member(held, "Count");
        static string At(Func<object?> read)
        {
            try { return read() switch { null => "null", bool flag => flag ? "1" : "0", var value => value.ToString() ?? "" }; }
            catch { return "?"; }
        }
        object? List() => Member(Member(worker, "duelHUD"), "cardSelectionList");
        // 0.1.27: the client's question takes a card to leave out, and none is left out here (as where the client asks it
        // before it opens a list); its other form, by a kind of effect, is not this one. There is none without a card:
        // 0.1.26 looked for that one and read "?" in the real client.
        object? Playing()
        {
            var manager = Member(worker, "goManager");
            var playing = manager?.GetType().GetMethods().SingleOrDefault(m => m.Name == "IsCardEffectPlaying" && m.GetParameters().Length == 1)
                ?? throw new MissingMethodException("DuelGameObjectManager.IsCardEffectPlaying");
            return playing.Invoke(manager, new object?[] { null });
        }
        return $"busy={At(() => Member(engine, "isBusyCheck"))}"
            + $" toEngine={At(() => Size(Member(engine, "ToEngineQueue")))}"
            + $" toMain={At(() => Size(Member(engine, "ToMainQueue")))}"
            + $" view={At(() => Member(worker, "currentViewType"))} prev={At(() => Member(worker, "prevViewType"))}"
            + $" step={At(() => Member(worker, "step"))} tasks={At(() => Size(Member(worker, "runEffectParams")))}"
            + $" inputting={At(() => Member(worker, "inputting"))} playing={At(Playing)}"
            + $" list={At(() => Member(List(), "IsActive"))}/{At(() => Member(List(), "m_Open"))}/{At(() => Member(List(), "m_Opening"))}"
            + $"/{At(() => Member(List(), "m_Closing"))}/{At(() => Member(List(), "m_IsWaitInput"))}"
            + $" kind={At(() => Member(List(), "m_ListType"))} selected={At(() => Size(Member(List(), "m_SelectedList")))}"
            + $" engine={At(() => Number("ListGetItemMax"))},{At(() => Number("ListGetSelectMin"))}-{At(() => Number("ListGetSelectMax"))}"
            + $",{At(() => Flag("ListIsMultiMode"))}";
    }

    // The cards the client's selection panel lists, in its order: each its card and whether it is selected.
    static List<(int card, bool selected)> PanelItems(object panel)
    {
        var rows = new List<(int, bool)>();
        var items = panel.GetType().GetProperty("m_GroupedDataList")?.GetValue(panel)
            ?? throw new MissingMemberException("CardSelectionList", "m_GroupedDataList");
        var size = items.GetType().GetProperty("Count") ?? throw new MissingMemberException(items.GetType().Name, "Count");
        var at = items.GetType().GetMethod("get_Item", new[] { typeof(int) })
            ?? throw new MissingMethodException(items.GetType().Name, "get_Item");
        int count = Bound(Convert.ToInt32(size.GetValue(items)), 512);
        for (int i = 0; i < count; i++)
        {
            var item = at.Invoke(items, new object[] { i }) ?? throw new InvalidOperationException("an empty panel item");
            int Part(string name) => Convert.ToInt32(item.GetType().GetProperty(name)?.GetValue(item)
                ?? throw new MissingMemberException("ListCardData", name));
            rows.Add((Part("cardid"),
                Convert.ToBoolean(item.GetType().GetProperty("selectted")?.GetValue(item)
                    ?? throw new MissingMemberException("ListCardData", "selectted"))));
        }
        return rows;
    }

    // A second confirmation can follow immediately. Let the panel finish
    // its close callback before opening the next one. Sending a raw result
    // and calling FinishInput here can leave that next panel invisible.
    internal void DecideConfirmation(Confirmation confirmation, Choice answer)
    {
        RequireDuel();
        if (answer is not { api: "dialog", text_id: 1, value: null } ||
                answer.args.Length != 1 || answer.args[0] is not (0 or 1))
            throw new InvalidOperationException("Invalid confirmation response");
        object panel = confirmation.Panel;
        var type = panel.GetType();
        var result = type.GetNestedType("Result", BindingFlags.Public | BindingFlags.NonPublic);
        if (result == null || !result.IsEnum || !Enum.IsDefined(result, "Left") ||
                !Enum.IsDefined(result, "Right") || Get(panel, "isShowing") is not true)
            throw new InvalidOperationException("Inactive or unsupported confirmation");
        var decide = type.GetMethod("OnDecide", BindingFlags.Instance | BindingFlags.Public |
            BindingFlags.NonPublic, null, new[] { result }, null)
            ?? throw new MissingMethodException(type.FullName, "OnDecide");
        decide.Invoke(panel, new[] { Enum.Parse(result, answer.args[0] == 1 ? "Right" : "Left") });
    }

    // A list owns its own Cancel button. A generic engine cancellation may
    // return successfully without dismissing that modal window.
    public void Submit(Choice choice, object worker, string window, int subtype = 0)
    {
        RequireDuel();
        if (window == "RunList" && subtype >= 140 && subtype <= 149)
        {
            // The declaration panel translates the selected name to the
            // engine response (the engine takes the card's number as the dialog's
            // result: offline forks f12). ListSendIndex just reopens this prompt.
            var panel = Read(Read(worker, "duelHUD"), "cardSelectionList");
            if (TypedMenu(subtype) is NameMenu menu)
            {
                if (!Enabled(panel, "IsActive") || choice.api != "list" || choice.args.Length != 1
                    || choice.args[0] < 0 || choice.args[0] >= menu.Ids.Length
                    || menu.Ids[choice.args[0]] != choice.card_id)
                    throw new InvalidOperationException("Unverified card name");
                Call("DialogSetResult", (uint)choice.card_id);
                FinishInput(worker);
                return;
            }
            int listed = Bound(Number("ListGetItemMax"), 256);
            if (choice.api != "list" || !Enabled(panel, "IsActive") || choice.card_id <= 0 ||
                !Enumerable.Range(0, listed).Any(i => Number("ListGetItemID", i) == choice.card_id))
                throw new InvalidOperationException("unverified name selection");
            var select = panel.GetType().GetMethod("SelectIndex", new[] { typeof(int) })
                ?? throw new MissingMethodException("CardSelectionList.SelectIndex");
            var decide = panel.GetType().GetMethod("OnDecide", Type.EmptyTypes)
                ?? throw new MissingMethodException("CardSelectionList.OnDecide");
            // 0.1.17: the panel has the names in an order of its own, and SelectIndex takes the place in that
            // order (m_GroupedDataList). With the place in the engine's list another name was declared
            // (client-t8 g306: row of card 12950 at the engine's place 26, declared 22996). The card is looked for
            // in the panel's list; that item alone is marked once it is selected (client-t9 g306: place 10 of 33).
            var shown = PanelItems(panel);
            int at = shown.FindIndex(x => x.card == choice.card_id);
            if (at < 0) throw new InvalidOperationException("the name panel does not list the card");
            select.Invoke(panel, new object[] { at });
            var marked = PanelItems(panel).Select((x, k) => (x, k)).Where(v => v.x.selected).ToList();
            Trace?.Invoke($"Name to declare: card {choice.card_id}, the panel's place {at} of {shown.Count};"
                + $" selected {string.Join(",", marked.Select(v => v.k + ":" + v.x.card))}");
            if (marked.Count != 1 || marked[0].k != at || marked[0].x.card != choice.card_id)
                throw new InvalidOperationException("unverified name selection");
            if (Enabled(panel, "IsActive")) decide.Invoke(panel, null);
            return;
        }
        if (window == "RunDialog" && subtype == 0)
        {
            var ok = worker.GetType().GetProperty("okDialog")?.GetValue(worker)
                ?? throw new InvalidOperationException("ok dialog unavailable");
            var click = ok.GetType().GetMethod("OnClickOk",
                BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)
                ?? throw new MissingMethodException(ok.GetType().FullName, "OnClickOk");
            click.Invoke(ok, null);
            return;
        }
        if (window == "RunDialog" && subtype == 10)
        {
            var operation = StandOperation(worker);
            int ordinal = choice.args.Single();
            if (choice.api != "dialog" || operation == null || !Enabled(operation, "activate")
                || !Stances(operation).Contains(ordinal))
                throw new InvalidOperationException("inactive position choice");
            var panel = Read(operation, "cardCommandEx");
            var convert = panel.GetType().GetMethod("GetCommandExToResultParam")
                ?? throw new MissingMethodException("CardCommandEx.GetCommandExToResultParam");
            var stand = Enum.ToObject(convert.GetParameters()[0].ParameterType, ordinal);
            var result = (uint)convert.Invoke(convert.IsStatic ? null : panel, new[] {stand})!;
            Call("DialogSetResult", result);
            FinishInput(worker);
            return;
        }
        if (window == "WaitInput" && subtype == 4 && choice.api == "command" && choice.args.Length == 4
            && choice.args[1] is 16 or 17 && choice.args[3] == 3 && !Offers(choice.args, 3))
        {
            // A row of MD's CheckTiming list (Menus.TimingRows): ComDoCommand
            // would refuse it. Select the card in the list and decide, as
            // pressing it and Effect Activation does.
            var a = choice.args;
            var list = TimingList(Read(worker, "duelHUD"))
                ?? throw new InvalidOperationException("CheckTiming list closed");
            // Graveyard command k names slot k-1; k = 0 is the zone, never a listed card.
            int slot = a[1] == Grave ? a[2] - 1 : a[2];
            if (slot < 0) throw new InvalidOperationException("activation not in the CheckTiming list");
            int uid = Number("GetCardUniqueID", a[0], a[1], slot);
            if (a[0] != Seat() || Number("GetCardID", a[0], a[1], slot) != choice.card_id
                || !ListedUids(list).Contains(uid))
                throw new InvalidOperationException("activation not in the CheckTiming list");
            var select = list.GetType().GetMethod("SelectCardByUniqueId", new[] { typeof(int) })
                ?? throw new MissingMethodException("CardSelectionList.SelectCardByUniqueId");
            var decide = list.GetType().GetMethod("OnDecide", Type.EmptyTypes)
                ?? throw new MissingMethodException("CardSelectionList.OnDecide");
            if (select.Invoke(list, new object[] { uid }) is not true)
                throw new InvalidOperationException("CheckTiming list item not selected");
            bool open = Enabled(list, "IsActive");
            if (open) decide.Invoke(list, null);
            notes.Enqueue($"Activated through MD's CheckTiming list: player {a[0]} location {a[1]} index {a[2]} "
                + $"slot {slot} card {choice.card_id}, " + (open ? "decided" : "list closed on selection"));
            return;
        }
        if (choice.api is not ("pass" or "finish"))
        {
            Submit(choice);
            if (window is "RunDialog" or "RunList") FinishInput(worker);
            return;
        }
        var hud = Read(worker, "duelHUD");
        var modal = window == "WaitInput" && subtype is >= 4 and <= 6;
        if (choice.api == "pass" && (window == "RunList" || modal)
            && ListCancelButton(hud) is object button)
        {
            var click = button.GetType().GetMethod("Click", Type.EmptyTypes)
                ?? throw new MissingMethodException("SelectionButton.Click");
            click.Invoke(button, null);
            return;
        }
        bool finish = choice.api == "finish";
        if (window != "WaitInput") throw new InvalidOperationException("inactive HUD command");
        if (!Enabled(hud, finish ? "isDecisionButtonActivated" : "isCancelButtonActivated"))
        {
            // 0.1.23: a choice of cards whose row came of the engine's flag while the HUD's button is not active
            // (Menus.Wait): the answer goes to the engine as a card of that choice does.
            if (subtype < 7) throw new InvalidOperationException("inactive HUD command");
            Trace?.Invoke($"{choice.api} sent to the engine, the HUD's button not active");
            Submit(choice);
            return;
        }
        var callback = Read(hud, finish ? "onClickDecisionButton" : "onClickCancelButton");
        var invoke = callback.GetType().GetMethod("Invoke", Type.EmptyTypes)
            ?? throw new MissingMethodException("HUD callback");
        invoke.Invoke(callback, null);
    }

    bool Offers(int[] a, int canonical)
    {
        int id = CommandNumber(CommandMethod().GetParameters()[3].ParameterType, canonical);
        return id >= 0 && id < 32 && ((uint)Call("ComGetCommandMask", a[0], a[1], a[2]) & (1u << id)) != 0;
    }

    void FinishInput(object worker)
    {
        var method = worker.GetType().GetMethod("FinishInput",
            BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
            null, new[] { typeof(bool), typeof(bool) }, null);
        if (method == null) return;
        method.Invoke(worker, new object[] { false, false });
    }

    // MD's confirm list (RunList type 5, Engine.ListType.View) shows cards to
    // the local player and waits for the list's own End button. Button is the
    // list's only shown button, and only while the list is open and settled
    // and MD's list takes no card (select max 0); Detail is what was read.
    public sealed record ConfirmState(bool Open, object? Button, string? Name, string Detail);

    static readonly string[] ListButtons = { "m_CloseButton", "m_DecideButton", "m_DecisionButton" };

    public ConfirmState ConfirmList(object worker)
    {
        RequireDuel();
        var hud = worker.GetType().GetProperty("duelHUD")?.GetValue(worker);
        var list = hud?.GetType().GetProperty("cardSelectionList")?.GetValue(hud);
        if (!Enabled(list, "IsActive")) return new(false, null, null, "list closed");
        bool settling = Enabled(list, "isOpening") || Enabled(list, "isClosing") || Enabled(list, "isTweenPlaying");
        int min = Number("ListGetSelectMin"), max = Number("ListGetSelectMax"), count = Number("ListGetItemMax");
        var shown = new List<(string name, object button)>();
        foreach (string name in ListButtons)
        {
            var button = list!.GetType().GetProperty(name)?.GetValue(list);
            var obj = button?.GetType().GetProperty("gameObject")?.GetValue(button);
            if (Enabled(obj, "activeInHierarchy")) shown.Add((name, button!));
        }
        string detail = $"items {count}, select {min}-{max}, buttons "
            + (shown.Count == 0 ? "none" : string.Join(",", shown.Select(s => s.name)))
            + (settling ? ", settling" : "");
        bool one = shown.Count == 1 && shown[0].button.GetType().GetMethod("Click", Type.EmptyTypes) != null;
        return one && !settling && max == 0
            ? new(true, shown[0].button, shown[0].name, detail)
            : new(true, null, null, detail);
    }

    // Presses the button ConfirmList returned, as a click on it would.
    public void CloseConfirmList(object button)
    {
        RequireDuel();
        var click = button.GetType().GetMethod("Click", Type.EmptyTypes)
            ?? throw new MissingMethodException("SelectionButton.Click");
        click.Invoke(button, null);
    }

    // Never take a method name or command arguments from a policy response.
    public void Submit(Choice choice)
    {
        RequireDuel();
        var a = choice.args;
        switch (choice.api)
        {
            case "command":
            case "target":
            case "draw":
                var method = CommandMethod();
                var cmd = method.GetParameters()[3].ParameterType;
                int number = CommandNumber(cmd, a[3]);
                if (number < 0) throw new InvalidOperationException("unavailable command");
                object value = Enum.ToObject(cmd, number);
                // 0.1.14: a target's row names its slot; in a graveyard or an Extra Deck Master Duel takes slot + 1.
                int at = choice.api == "target" && a[1] is Grave or Extra ? a[2] + 1 : a[2];
                method.Invoke(null, method.GetParameters().Length == 5
                    ? new object[] { a[0], a[1], at, value, true }
                    : new object[] { a[0], a[1], at, value });
                break;
            case "phase":
                var phase = Method("ComMovePhase", 1).GetParameters()[0].ParameterType;
                Call("ComMovePhase", Enum.ToObject(phase, a[0]));
                break;
            case "dialog": Call("DialogSetResult", (uint)(choice.value ?? a[0])); break;
            case "list": Call("ListSendIndex", a[0]); break;
            case "blind": Call("ListSendBlindIndex", a[0]); break;
            case "pass": Call("ComCancelCommand", false); break;
            case "finish": Call("ComCancelCommand", true); break;
            case "multi":
                var listType = Method("ListSendSelectMulti", 2).GetParameters()[1].ParameterType;
                var list = Activator.CreateInstance(listType);
                var add = listType.GetMethod("Add", new[] { typeof(int) })!;
                foreach (int index in a) add.Invoke(list, new object[] { index });
                Call("ListSendSelectMulti", a.Length, list!);
                break;
            default: throw new InvalidOperationException("unsupported action");
        }
    }
}
