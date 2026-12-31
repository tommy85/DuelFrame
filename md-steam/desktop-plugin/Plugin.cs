using System.Collections;
using System.Reflection;
using System.Runtime.InteropServices;
using MelonLoader;
using MirrorForce.MD;

[assembly: MelonInfo(typeof(DesktopPlugin), "DuelFrame Desktop", "1.2.1", "DuelFrame")]
[assembly: MelonGame("Konami Digital Entertainment Co., Ltd.", "masterduel")]

namespace MirrorForce.MD;

public sealed class DesktopPlugin : MelonMod
{
    readonly List<object[]> listeners = new();
    Game? game;
    Bridge? solo;
    Exchange? link;
    object? hud, host;
    MethodInfo? find, remove;
    Game.Prompt? prompt;
    int consumed, reported, drawEvents;
    string? lastGate;
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    long pausedAt, pausedDuration;
    static bool InForeground()
    {
        var window = GetForegroundWindow();
        return window != IntPtr.Zero && !IsIconic(window) &&
            GetWindowThreadProcessId(window, out uint pid) != 0 && pid == Environment.ProcessId;
    }
    long next, scan;
    string? ended;
    string? listening;
    bool ready;

    public override void OnSceneWasLoaded(int index, string name)
    {
        ready = true;
        scan = 0;
    }

    public override void OnDeinitializeMelon() => Close();

    void Bind()
    {
        var asm = Assembly.Load("Assembly-CSharp");
        var hudType = asm.GetType("Il2CppYgomGame.Duel.DuelHUD", true)!;
        var resources = Assembly.Load("UnityEngine.CoreModule").GetType("UnityEngine.Resources", true)!;
        find = resources.GetMethods().Single(m => m.Name == "FindObjectsOfTypeAll"
            && m.IsGenericMethodDefinition && m.GetParameters().Length == 0).MakeGenericMethod(hudType);
        game = new Game(asm.GetType("Il2CppYgomGame.Duel.Engine", true)!);
        Game.Diagnostics = false;
        game.Trace = msg => LoggerInstance.Msg(msg);
    }

    bool Active(object obj) => (bool)game!.Read(obj, "isInitialized") && !(bool)game.Read(obj, "isTerminated")
        && (bool)game.Read(game.Read(obj, "gameObject"), "activeInHierarchy");

    void Close()
    {
        try { solo?.Close(); }
        catch (Exception error) { LoggerInstance.Warning(error.GetBaseException().Message); }
        foreach (var args in listeners)
        {
            try { remove!.Invoke(host, args); }
            catch (Exception error) { LoggerInstance.Warning(error.GetBaseException().Message); }
        }
        listeners.Clear();
        if (link != null) ended = link.Config.session;
        if (game != null) game.Pointer = null;
        prompt = null;
        consumed = reported = drawEvents = 0;
        lastGate = null;
        game?.ResetHand();
        game?.ResetDraw();
        pausedAt = pausedDuration = 0;
        hud = host = solo = null;
        link = null;
    }

    void Attach(object obj, Lease lease)
    {
        hud = obj;
        link = new Exchange(lease);
        int me = game!.Seat();
        if (!game.DesktopOnline)
        {
            if (lease.output == "mouse") game.Pointer = link.Click;
            solo = new Bridge(msg => LoggerInstance.Warning(msg), send: link.Frame, stableMs: 200,
                materialLocal: true, confirmLocal: lease.output == "engine",
                told: new Told(game, me), dialogKind: game.DialogKind);
        }
        host = game.Read(obj, "host");
        var add = host.GetType().GetMethod("AddEffectHandler")!;
        remove = host.GetType().GetMethod("RemoveEffectHandler")!;
        var viewType = add.GetParameters()[0].ParameterType;
        var handlerType = add.GetParameters()[1].ParameterType;
        var convert = handlerType.GetMethod("op_Implicit", new[] { typeof(Action<int, int, int>) })
            ?? throw new MissingMethodException("EffectHandler.op_Implicit");
        foreach (string name in Game.Views)
        {
            if (!Enum.TryParse(viewType, name, out var view)) continue;
            Action<int, int, int> handler = (a, b, c) =>
            {
                if (solo == null) game.ObserveHand(name, a, b, c, me);
                if (solo != null) solo.Effect(name, a, b, c);
                else if (name is "RunDialog" or "WaitInput" || name == "RunList" && a == me)
                    prompt = new Game.Prompt(name, name == "RunDialog" ? game.DialogKind(a) : a, b, c);
                else if (name != "CardUpdate" && !Game.LogOnly.Contains(name)) prompt = null;
            };
            object[] args = { view!, convert.Invoke(null, new object[] { handler })! };
            add.Invoke(host, args);
            listeners.Add(args);
        }
        link.Post("ready", new { mode = lease.mode, me });
        LoggerInstance.Msg($"DuelFrame connected: {lease.mode}, {lease.output}, seat {me}");
    }

    void Room(object worker)
    {
        if (game == null || link == null || link.Pending() is not { } command || command.seq <= consumed) return;
        var observed = prompt;
        var sample = observed == null ? null : game.CaptureOrder(worker, observed, command);
        var panel = command.question == null ? null : Game.ReadConfirmation(worker);
        string? question = panel?.Message;
        if (observed == null || sample == null || !sample.Ready ||
                Exchange.Match(command, observed, sample.Frame, question) is not Game.Choice answer)
        {
            // No card names, hidden slots or game object handles in diagnostics.
            var state = new { command.seq, prompt = prompt?.Name, kind = prompt?.A,
                view = sample?.Frame.window, type = sample?.Frame.subtype,
                count = sample?.Frame.choices.Count, ready = sample?.Ready ?? false,
                disclosed = game.HasOpenHand, sameB = prompt?.B == command.b, sameC = prompt?.C == command.c,
                sameText = command.question == question, hasText = !string.IsNullOrWhiteSpace(question),
                sameAction = sample?.Frame.choices.Any(x => x.api == command.row.api && x.args.SequenceEqual(command.row.args)),
                sameLabel = sample?.Frame.choices.Any(x => x.card_id == command.row.card_id) };
            if (reported != command.seq)
            {
                link.Post("waiting-" + command.seq, state);
                reported = command.seq;
            }
            string gate = $"{state} {game.Read(worker, "currentViewType")} {game.Read(worker, "currentActType")}";
            if (lastGate != gate) LoggerInstance.Msg("DuelFrame waiting " + gate);
            lastGate = gate;
            return;
        }
        if (Exchange.Current() != link.Config || !game.DesktopOnline || !game.Allowed || !InForeground()) return;
        if (!ReferenceEquals(observed, prompt)) return;
        if (command.hand_uid != 0 && !game.CurrentHandOrder(command, observed)) return;
        if (command.question != null)
        {
            if (panel == null || game.CaptureOrder(worker, observed, command) is not { Ready:true } current ||
                    Exchange.Match(command, observed, current.Frame, question) is not Game.Choice fresh ||
                    !Game.StillAsking(worker, panel, observed, prompt) ||
                    !InForeground() || Exchange.Current() != link.Config || !ReferenceEquals(observed, prompt))
                return;
            answer = fresh;
        }
        consumed = command.seq;
        prompt = null;
        game.Submit(answer, worker, sample.Frame.window, sample.Frame.subtype);
        link.Post("accepted-" + consumed, new { seq = consumed });
    }

    public override void OnUpdate()
    {
        long now = Environment.TickCount64;
        if (!ready || now < next) return;
        next = now + (link == null ? 125 : 30);
        try
        {
            var lease = Exchange.Current();
            if (link != null && link.Config != lease) Close();
            if (lease == null || lease.session == ended) return;
            if (game == null) Bind();
            if (lease.session != listening)
            {
                var exchange = new Exchange(lease);
                try { exchange.ReadDeclarations(game!); }
                catch (Exception error)
                {
                    ended = lease.session;
                    exchange.Post("error", error.GetBaseException().Message);
                    return;
                }
                if (lease.control == null)
                    exchange.Post("listening", new { lease.pid, lease.session, lease.mode, lease.output,
                        lease.channel, lease.declarations });
                else exchange.Post("listening", lease);
                listening = lease.session;
            }
            if (lease.mode == "check" || !Exchange.Connected(lease)) return;
            game!.DesktopMode = lease.mode;
            if (hud == null)
            {
                if (now < scan) return;
                scan = now + 120;
                foreach (var obj in (IEnumerable)find!.Invoke(null, null)!)
                    if (obj != null && Active(obj) && !(bool)game.Read(obj, "duelOver") && game.Allowed)
                    {
                        Attach(obj, lease);
                        break;
                    }
            }
            if (hud == null) return;
            if (!game.Allowed) { Close(); return; }
            if ((bool)game.Read(hud, "duelOver"))
            {
                if (solo != null)
                {
                    var (result, finish) = game.Outcome();
                    solo.End(result, finish, game.FinalBoard());
                }
                Close();
                return;
            }
            if (!Active(hud)) { Close(); return; }
            if (!InForeground())
            {
                if (pausedAt == 0) pausedAt = now;
                return;
            }
            if (pausedAt != 0)
            {
                pausedDuration += now - pausedAt;
                pausedAt = 0;
            }
            object worker = game.Read(host!, "effectWorker");
            if (lease.output == "engine" && game.AdvanceDraw(worker,
                    () => Exchange.Current() == lease && InForeground() && Active(hud)) is int stage && stage > 0)
            {
                link!.Post("draw-" + ++drawEvents, new { phase = stage });
                return;
            }
            if (solo != null)
            {
                solo.Tick(game, worker, true, now - pausedDuration);
                if (solo.OkNeedsClick && lease.output == "engine") game.DismissOk(worker);
            }
            else Room(worker);
        }
        catch (Exception e)
        {
            string why = e.GetBaseException().Message;
            LoggerInstance.Warning("DuelFrame: " + why);
            try { link?.Post("error", why); } catch (IOException) { } catch (InvalidOperationException) { }
            Close();
            next = now + 1000;
        }
    }
}
