using System.Net.Http.Json;
using System.Text.Json;

namespace MirrorForce.MD;

internal sealed class Bridge
{
    static readonly HttpClient Http = new(new HttpClientHandler
    {
        UseProxy = false,
        AllowAutoRedirect = false,
        UseCookies = false
    })
    { Timeout = TimeSpan.FromSeconds(8), MaxResponseContentBufferSize = 4096 };

    internal sealed record Event(string name, int? choice = null, long? request = null, int? card_id = null,
        string? result = null, int? finish = null, int? entry = null, long? log_at = null,
        int? player = null, int? zone = null, int? link = null, int[]? cards = null,
        [property: System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
        int? count = null);
    // gy_command, ed_command, attack_targets: every request declares
    // md-gy-command/2, md-ed-command/2 and md-attack-targets/1 (see
    // Game.GyCommand, Game.EdCommand, Game.AttackTargets).
    // facts (0.1.14): what the seat is told beyond the frame (Told), on a request that asks it; facts_version says what
    // they hold, 0 for a bridge that sends none.
    internal sealed record Request(string schema, string duel, long seq, Game.Frame frame,
        Event[] events, bool armed, int gy_command = Game.GyCommand, int ed_command = Game.EdCommand,
        int attack_targets = Game.AttackTargets, Dictionary<string, object?>? facts = null, int facts_version = 0)
    {
#if DUELFRAME_DESKTOP
        // Only the desktop transport needs a receipt for a locally
        // selected material. It is removed before posting to the SDK.
        [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
        public Game.Choice? local => !armed && facts != null ? frame.selection?.copies?.answer : null;
        [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
        public object? terminal { get; init; }
#endif
    }
    internal sealed record Reply(string duel, long seq, int? index);
    sealed record Pending(Request Request, Task<Reply?> Task, string Fingerprint, int[] Keys,
        long Epoch, long Started, long LogEnd = 0);

    readonly string duel = Guid.NewGuid().ToString("N");
    readonly List<Event> events = new();
    readonly Func<Request, Task<Reply?>> send;
    readonly Action<string> log;
    readonly int stableMs;
    readonly bool materialLocal;
    readonly bool confirmLocal;
    // 0.1.14: what the seat is told beyond the frame, and the order of its questions; null for a bridge without them.
    readonly Told? told;
    readonly Func<int, int> dialogKind;
    Game.Prompt? opened;  // the prompt Told.Open was called for
    Game.Choice? placed;  // the zone chosen before the position, to answer the prompt that asks for it
    bool lostReported;
    Game.Prompt? unasked;  // the prompt without rows whose facts were sent
    string? emptyPrint;
    long emptySince, emptyEpoch;
    string? candidate;
    long candidateSince;
    long candidateEpoch;
    int candidateDelay;
    bool lastEligible;
    Pending? pending;
    string? last;
    long seq, epoch, retryAfter;
    long drawSince;
    long okSince;
    Game.Prompt? prompt;
    bool consumed;
    bool wasArmed;
    long? waitingSince;
    bool reportedStall;
    long? unreadSince;
    bool reportedUnread;
    Game.Board? latest;
    int copyAnswers;
    int confirmAnswers;
    // The confirm list (RunList type 5) MD opened last. Unlike prompt it
    // survives the CardUpdate that follows it; the next prompt event replaces it.
    Game.Prompt? confirm;
    long? confirmOpen, confirmReady;
    bool confirmReported;
    // 0.1.12: the prompt whose RunDialog list went to the log (Game.ExportDialog):
    // one export, or one "not read" line after 3 s, per prompt.
    Game.Prompt? exported;
    long? exportSince;
    bool exportReported;

    internal bool DrawNeedsClick { get; private set; }
    internal bool OkNeedsClick { get; private set; }

    // Every decision waits the same stability delay: the Solo build has no
    // human-like timing.
    // materialLocal: answer a list of Xyz material copies the service cannot
    // tell apart before it is armed (UserData/MirrorForce.material-copies).
    // confirmLocal: press the End button of MD's confirm list for the local
    // seat (UserData/MirrorForce.confirm-list); see CloseConfirm.
    internal Bridge(Action<string> log, Func<Request, Task<Reply?>>? send = null, int stableMs = 350,
        bool materialLocal = false, bool confirmLocal = false, Told? told = null, Func<int, int>? dialogKind = null)
    {
        this.send = send ?? Post;
        this.log = log;
        this.stableMs = stableMs;
        this.materialLocal = materialLocal;
        this.confirmLocal = confirmLocal;
        this.told = told;
        this.dialogKind = dialogKind ?? (kind => kind);
        candidateDelay = stableMs;
    }

    static async Task<Reply?> Post(Request request)
    {
        using var body = new StringContent(JsonSerializer.Serialize(request), System.Text.Encoding.UTF8, "application/json");
        using var message = new HttpRequestMessage(HttpMethod.Post, "http://127.0.0.1:19441/v1/frame") { Content = body };
        message.Headers.Authorization = new System.Net.Http.Headers.AuthenticationHeaderValue("Bearer", "duelframe-local");
        using var result = await Http.SendAsync(message).ConfigureAwait(false);
        result.EnsureSuccessStatusCode();
        return await result.Content.ReadFromJsonAsync<Reply>().ConfigureAwait(false);
    }

    internal void Effect(string view, int a, int b, int c = 0)
    {
        if (view == "RunDialog") a = dialogKind(a);
        if (Game.LogOnly.Contains(view))
        {
            Hear(view, a, b, c, null);
            return;
        }
        // 0.1.15: a list that waits for a card stays open through the CardUpdate after it, as when Master Duel shows
        // the other player's Extra Deck to take a card of it and tells of the cards it turned. Before, the prompt
        // ended there and the duel stood still. The confirm list (type 5) keeps its own way below.
        if (view == "CardUpdate" && !consumed && prompt is { Name: "RunList" } open && open.B != 5)
        {
            Hear(view, a, b, c, null);
            Append(new Event(view));
            return;
        }
        epoch++;
        consumed = false;
        waitingSince = null;
        reportedStall = false;
        unreadSince = null;
        reportedUnread = false;
        prompt = view is "WaitInput" or "RunDialog" or "RunList" ? new(view, a, b, c) : null;
        // A list is its player's; every other prompt of a Solo duel asks the local seat.
        Hear(view, a, b, c, prompt != null && told != null && (view != "RunList" || a == told.Me) ? prompt : null);
        if (prompt != null)
        {
            confirm = view == "RunList" && b == 5 ? prompt : null;
            confirmOpen = confirmReady = null;
            confirmReported = false;
            exportSince = null;
            exportReported = false;
        }
        // CardHappen: a is the packed position, b the card id.
        int? known = view == "CardHappen" && b > 0 &&
            latest?.cards.Any(c => c.card_id == b) == true ? b : null;
#if DUELFRAME_DESKTOP
        if (view == "CardMove" && told?.Departure is { } move)
        {
            Append(new Event(view, entry: move.entry, log_at: move.at));
            return;
        }
#endif
        Append(new Event(view, card_id: known));
    }

    // An event for the log and the facts. One that cannot be read is counted, and the facts say so ("lost"): the duel
    // goes on, and the handler never throws into the client.
    void Hear(string view, int a, int b, int c, Game.Prompt? asked)
    {
        if (told == null) return;
        try
        {
            told.Event(view, a, b, c, asked);
#if DUELFRAME_DESKTOP
            if (view == "RunList" && told.Display is { } display)
                Append(new Event("CardsShown", player: a, zone: display.zone, link: display.link,
                    cards: display.cards, log_at: display.at));
            if (view == "RunList" && a == 1 - told.Me && b == 138 && c == 0 && told.OfferedGroup() is { } group)
                Append(new Event("BlindDisplay", player: told.Me, link: group.link,
                    count: group.count, log_at: group.at));
            if (asked != null && view == "RunDialog" && a == 0 && b == 1 && told.MissedEffect() is { } missed)
                Append(new Event("MissedEffect", card_id: missed.card, entry: missed.entry, log_at: missed.at));
#endif
        }
        catch (Exception e)
        {
            told.Lost++;
            if (asked != null) told.Asked = asked;
            if (!lostReported) log($"Event {view} not read for the facts: " + e.GetBaseException().Message);
            lostReported = true;
        }
    }

    void Append(Event item)
    {
#if !DUELFRAME_DESKTOP
        if (events.Count >= 512)
        {
            events.Clear();
            events.Add(new Event("Gap"));
        }
#endif
        events.Add(item);
    }

    public void Invalidate()
    {
        epoch++;
        consumed = true;
        prompt = null;
        confirm = null;
    }

    internal void ManualInput()
    {
        confirm = null;
        if (prompt == null) return;
        if (wasArmed) Invalidate();
        Append(new Event("ManualInput"));
    }

#if DUELFRAME_DESKTOP
    public void End(string? result, int finish, Game.Board board)
    {
        latest = board;
        End(result, finish);
    }
#endif

    public void End(string? result, int finish)
    {
        Append(new Event("Outcome", result: result, finish: finish));
        log($"Duel end: {copyAnswers} non-policy answer(s), reason md_material_copies; "
            + $"{confirmAnswers}, reason md_confirm_list");
    }

    public void Close()
    {
        Invalidate();
        if (latest == null) return;
        // The HUD is gone. Flush pending events against the last known board, never query it again.
        var frame = new Game.Frame(latest, "", 0, new());
        Append(new Event("Detached"));
        var end = new Request("mirrorforce.md/1", duel, ++seq, frame, events.ToArray(), false);
        object? afterReceipt = null;
#if DUELFRAME_DESKTOP
        if (told != null && events.Any(x => x.name == "Outcome"))
        {
            // Snapshot both intervals on the game thread. An unconfirmed
            // request keeps its full log and cannot certify a clean end.
            bool unsettled = pending?.Request.facts != null;
            end = end with { terminal = told.Tail(unconfirmed: unsettled), facts_version = Told.Version };
            if (unsettled) afterReceipt = told.Tail(pending!.LogEnd);
        }
#endif
        _ = Flush(end, pending, afterReceipt);
    }

    async Task Flush(Request end, Pending? before, object? afterReceipt)
    {
        if (before != null)
            try
            {
                var reply = await before.Task.ConfigureAwait(false);
#if DUELFRAME_DESKTOP
                if (afterReceipt != null && reply != null && reply.duel == end.duel && reply.seq == before.Request.seq)
                    end = end with { terminal = afterReceipt };
#endif
            }
            catch (Exception ex) { log("Previous frame: " + ex.Message); }
        try { await send(end).ConfigureAwait(false); }
        catch (Exception ex) { log("Closing bridge: " + ex.Message); }
    }

    // MD's "Select card type." Select (system texts 440/441/442: Monster,
    // Spell, Trap; no card of its own) goes to the bridge like any other
    // prompt. The adapter puts it to the policy as YGOPro's first card of the
    // group and answers the row of that card's type (type_dialog.py).

    // MD's confirm list (RunList type 5) shows cards to the local player, e.g.
    // Card of the Soul showing the Deck, and waits for its End button; YGOPro's
    // MSG_CONFIRM_CARDS takes no response, so the policy has no prompt for it.
    // With confirmLocal the button is pressed once the list, for the local
    // seat, has been open and settled with nothing to select and one button
    // shown for 1.5 s. Not a policy decision: no ack event; logged and counted.
    // Any other list with an empty menu is left alone, i.e. it stalls.
    bool CloseConfirm(Game game, object worker, int me, long now)
    {
        if (confirm!.A != me)
        {
            confirm = null;
            return false;
        }
        Game.ConfirmState state;
        try { state = game.ConfirmList(worker); }
        catch (Exception e)
        {
            confirm = null;
            log("Confirm list not read: " + e.GetBaseException().Message);
            return false;
        }
        if (!state.Open)
        {
            confirmOpen = confirmReady = null;
            return false;
        }
        confirmOpen ??= now;
        if (state.Button == null)
        {
            confirmReady = null;
            if (!confirmReported && now - confirmOpen.Value >= 3000)
            {
                confirmReported = true;
                log($"Confirm list left open: RunList 5 player {me}, {state.Detail}");
            }
            return false;
        }
        confirmReady ??= now;
        if (now - confirmReady.Value < 1500) return false;
        confirm = null;
        confirmAnswers++;
        try { game.CloseConfirmList(state.Button); }
        catch { Append(new Event("SubmitError", 0, seq)); throw; }
        log($"Non-policy answer, reason md_confirm_list: closed locally; RunList 5 player {me}, {state.Detail}; "
            + $"pressed {state.Name} after {now - confirmOpen.Value} ms; {confirmAnswers} this duel");
        return true;
    }

    // Logs MD's own list behind this RunDialog prompt once it can be read. Not
    // a decision: nothing is offered, submitted or sent to the service.
    void ExportDialog(Game game, object worker, int subtype, long now)
    {
        exportSince ??= now;
        var export = game.ExportDialog(worker, subtype);
        if (export.Ready)
        {
            exported = prompt;
            log("RunDialog export: " + export.Text);
        }
        else if (!exportReported && now - exportSince.Value >= 3000)
        {
            exportReported = true;
            log($"RunDialog export not read: RunDialog/{subtype}; {export.Text}");
        }
    }

    // Called synchronously by OnUpdate. A new snapshot fences even unlabelled changes.
    internal void Tick(Game game, object worker, bool armed, long now)
    {
        if (armed != wasArmed)
        {
            epoch++;
            last = null;
            wasArmed = armed;
        }
        // 0.1.14: what the seat is asked: the prompt, or the question that comes before it in YGOPro's order.
        var asking = prompt;
        if (told != null && prompt != null && ReferenceEquals(told.Asked?.Real ?? told.Asked, prompt))
        {
            if (!ReferenceEquals(opened, prompt))
            {
                opened = prompt;
                placed = told.Open(prompt);
            }
            asking = told.Asked;
        }
        var sample = game.Capture(worker, asking, told);
        while (game.TakeNote() is string note) log(note);
        var frame = sample.Frame;
        latest = frame.board;
        bool okWaiting = frame.window == "RunDialog" && frame.subtype == 0;
        if (okWaiting)
        {
            if (okSince == 0) okSince = now;
        }
        else okSince = 0;
        OkNeedsClick = okWaiting && now - okSince >= 1200;
        bool drawWaiting = frame.window == "WaitInput" && frame.subtype == 1
            && frame.choices.Count == 0;
        if (drawWaiting)
        {
            if (drawSince == 0) drawSince = now;
        }
        else drawSince = 0;
        DrawNeedsClick = drawWaiting && now - drawSince >= 2500;
        if (frame.window != "" && armed)
        {
            waitingSince ??= now;
            if (!reportedStall && now - waitingSince.Value >= 12000)
            {
                reportedStall = true;
                Append(new Event("Stalled"));
                log($"No progress at {frame.window}/{frame.subtype}, choices={frame.choices.Count}");
                game.Trace?.Invoke("Client state: " + game.State(worker));  // 0.1.26
            }
        }
        else waitingSince = null;
        // 0.1.22: a prompt that is kept and that the sample does not read asks nothing, so the clock above never ran: the
        // duel of t15 g432 stood for 18 minutes and no line said so. It is reported the same way, with what the sample saw.
        if (armed && prompt != null && !consumed && frame.window == "")
        {
            unreadSince ??= now;
            if (!reportedUnread && now - unreadSince.Value >= 12000)
            {
                reportedUnread = true;
                Append(new Event("Stalled"));
                log($"Prompt not read: {prompt.Name}/{(prompt.Name == "RunList" ? prompt.B : prompt.A)} for 12 s, {frame.gate}");
                game.Trace?.Invoke("Client state: " + game.State(worker));
            }
        }
        else unreadSince = null;
        if (frame.window == "RunDialog" && Game.ExportedDialogs.Contains(frame.subtype)
            && prompt != null && !ReferenceEquals(exported, prompt))
            ExportDialog(game, worker, frame.subtype, now);
        if (confirmLocal && armed && confirm != null && CloseConfirm(game, worker, frame.board.my_player, now))
            return;
        // Readiness/diagnostic gate can change while a policy request is in
        // flight (e.g. input false->true). It does not change the legal menu,
        // so exclude it from reply/candidate identity.
        var fingerprint = JsonSerializer.Serialize(frame with { gate = null });
        if (candidate != fingerprint || candidateEpoch != epoch || !sample.Ready)
        {
            candidate = sample.Ready ? fingerprint : null;
            candidateSince = now;
            candidateEpoch = epoch;
            candidateDelay = stableMs;
        }
        if (pending != null)
        {
            var old = pending;
            if (old.Fingerprint != fingerprint || !old.Keys.SequenceEqual(sample.LocalKeys))
                epoch++;
            if (!old.Task.IsCompleted) return;
            pending = null;
            Reply? reply;
            try { reply = old.Task.GetAwaiter().GetResult(); }
            catch (Exception e)
            {
                log("No response: " + e.Message);
                Append(new Event("Gap"));
                retryAfter = now + 2000;
                consumed = true;
                return;
            }
            // The service has the log this request carried, also where its answer comes too late to be used.
            if (reply != null && reply.duel == duel && reply.seq == old.Request.seq && old.Request.facts != null)
                told?.Heard(old.LogEnd);
            if (reply?.index is int index && !consumed && armed && old.Request.armed && sample.Ready
                && reply.duel == duel && reply.seq == old.Request.seq
                && old.Epoch == epoch && now - old.Started < 8000
                && index >= 0 && index < frame.choices.Count)
            {
                var choice = frame.choices[index];
                var (window, subtype) = (frame.window, frame.subtype);
                if (told != null && ReferenceEquals(told.Asked, asking))
                {
                    // A card picked of several, or the question before the prompt answered: there is more to ask.
                    // "No" to that question is the prompt's own item that leaves the effect unused.
                    bool before = asking!.Real != null;
                    if (told.Answer(choice) is not Game.Choice row)
                    {
                        waitingSince = now;
                        Append(new Event(choice.api == "pick" ? "Picked" : "Submitted", index, reply.seq));
                        return;
                    }
                    if (before) (window, subtype) = (prompt!.Name, prompt.A);
                    choice = row;
                }
                else if (choice.api == "pick")
                {
                    prompt!.Picks.Add(choice.args.Single());
                    waitingSince = now;
                    Append(new Event("Picked", index, reply.seq));
                    return;
                }
                consumed = true;
                // 0.1.26: where the client stands as a list is answered with several cards, to set beside the state
                // that is logged where such an answer is followed by nothing.
                if (choice.api == "multi")
                    game.Trace?.Invoke($"List {subtype} answered with {choice.args.Length}: " + game.State(worker));
                try { game.Submit(choice, worker, window, subtype); }
                catch { Append(new Event("SubmitError", index, reply.seq)); throw; }
                Append(new Event("Submitted", index, reply.seq));
                return;
            }
        }
        bool eligible = armed && !consumed && sample.Ready && now - candidateSince >= candidateDelay;
        bool asks = told != null && ReferenceEquals(told.Asked, asking);
        if (eligible && now >= retryAfter && placed is Game.Choice zone)
        {
            // The zone was chosen before the position, in YGOPro's order (Told.Open); Master Duel asks for it now.
            // Not a new decision: no ack event. A zone Master Duel does not offer after all is asked for again.
            placed = null;
            if (frame.window == "WaitInput" && frame.choices.Any(c => c.api == "target" && c.args.SequenceEqual(zone.args)))
            {
                consumed = true;
                try { game.Submit(zone, worker, frame.window, frame.subtype); }
                catch { Append(new Event("SubmitError", 0, seq)); throw; }
                log($"Answered the zone chosen before the position: player {zone.args[0]} zone {zone.args[1]}");
                return;
            }
            log($"The zone chosen before the position is not offered: player {zone.args[0]} zone {zone.args[1]}; asked again");
        }
        if (eligible && now >= retryAfter && materialLocal && frame.window == "RunList"
            && frame.selection?.copies is Game.Copies copies)
        {
            // Copies of one Xyz material the service cannot tell apart: every
            // row is the same card, or a list taking several cards repeats one.
            // The first rows in MD's order are answered before the frame is
            // armed. Not a policy decision: no ack event; logged and counted.
            // 0.1.14: the service is told what was asked, with the facts of the board before the answer, and is not
            // asked: the log of its next request begins after this one, as after any other.
            var (before, end) = asks ? told!.Facts(frame.board, frame.choices) : (null, 0L);
            consumed = true;
            copyAnswers++;
            try { game.Submit(copies.answer, worker, frame.window, frame.subtype); }
            catch { Append(new Event("SubmitError", 0, seq)); throw; }
            log($"Non-policy answer, reason md_material_copies: answered locally; rows "
                + string.Join(", ", copies.items.Select((item, k) => $"item {item} card {copies.cards[k]}"))
                + $"; chose items {string.Join(",", copies.answer.api == "multi" ? copies.answer.args : copies.answer.args.Take(1))}"
                + $"; {copyAnswers} this duel");
            if (before != null) Send(frame, fingerprint, sample.LocalKeys, false, before, end, now);
            return;
        }
        // 0.1.14: a prompt that asks the seat and offers it nothing (a list that is only shown, a choice the plugin has
        // no rows for) is told once with its facts, when it has settled. A notice (Told.Notices) asks nothing.
        bool nothing = armed && !consumed && asks && frame.window != "" && frame.choices.Count == 0
            && !ReferenceEquals(unasked, prompt) && !(frame.window == "RunDialog" && Told.Notices.Contains(frame.subtype));
        if (nothing && (emptyPrint != fingerprint || emptyEpoch != epoch))
            (emptyPrint, emptyEpoch, emptySince) = (fingerprint, epoch, now);
        bool telling = nothing && now - emptySince >= stableMs;
        if (now < retryAfter || (fingerprint == last && events.Count == 0 && (!eligible || lastEligible) && !telling)) return;
        Dictionary<string, object?>? facts = null;
        long logEnd = 0;
        if ((eligible || telling) && asks) (facts, logEnd) = told!.Facts(frame.board, frame.choices);
        if (telling) unasked = prompt;
        Send(frame, fingerprint, sample.LocalKeys, eligible, facts, logEnd, now);
    }

    void Send(Game.Frame frame, string fingerprint, int[] keys, bool eligible, Dictionary<string, object?>? facts,
        long logEnd, long now)
    {
        var request = new Request("mirrorforce.md/1", duel, ++seq, frame, events.ToArray(), eligible,
            facts: facts, facts_version: told == null ? 0 : Told.Version);
        lastEligible = eligible;
        last = fingerprint;
        events.Clear();
        pending = new Pending(request, send(request), fingerprint, keys, epoch, now, logEnd);
    }
}
