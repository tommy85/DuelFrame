using MirrorForce.MD;
using System.Text.Json;

namespace Il2CppYgomSystem.UI
{
    // The desktop test assembly supplies only the public button callback.
    internal sealed class SelectionButtonFullScreen
    {
        public bool interactable { get; set; } = true;
        public SelectionButtonFullScreen gameObject => this;
        public bool activeInHierarchy { get; set; } = true;
        public int Calls { get; private set; }
        public void Click() => Calls++;
    }
}

internal static class DrawEvents
{
    sealed class Operation
    {
        public Operation drawOperation => Next ?? this;
        public Operation? Next;
        public bool finished { get; set; }
        public bool isScreenOperated { get; set; }
        public int step { get; set; } = 4;
        public int phase { get; set; } = 1;
        public int player { get; set; }
        public int uniqueID { get; set; } = 42;
        public Operation screenSelector => Selector ?? this;
        public Operation? Selector;
        public List<object> items { get; } = new();
    }

    internal static void Run(Action<bool> check)
    {
        bool before = Traced.Room;
        int me = Traced.Me;
        Traced.Room = true;
        Traced.Me = 0;
        Traced.Calls.Clear();
        Traced.Missed.Clear();
        Traced.Done.Clear();
        Traced.Calls["[\"DuelGetTurnNum\"]"] = JsonSerializer.SerializeToElement(2);
        Traced.Calls["[\"DuelWhichTurnNow\"]"] = JsonSerializer.SerializeToElement(0);
        var game = new Game(typeof(Traced)) { DesktopMode = "room" };
        var op = new Operation();
        var button = new Il2CppYgomSystem.UI.SelectionButtonFullScreen();
        int Next() => game.AdvanceDraw(op, () => true);
        check(Next() == 0);
        op.items.Add(button);
        op.items.Add(button);
        check(Next() == 0);
        op.items.RemoveAt(1);
        op.player = 1;
        check(Next() == 0);
        op.player = 0;
        op.finished = true;
        check(Next() == 0);
        op.finished = false;
        op.isScreenOperated = true;
        check(Next() == 0);
        op.isScreenOperated = false;
        op.step = 3;
        check(Next() == 0);
        op.step = 4;
        op.phase = 2;
        check(Next() == 0);
        op.phase = 1;
        button.interactable = false;
        check(Next() == 0);
        button.interactable = true;
        button.activeInHierarchy = false;
        check(Next() == 0);
        button.activeInHierarchy = true;
        check(game.AdvanceDraw(op, () => false) == 0);
        check(game.AdvanceDraw(op, () => { op.phase = 2; return true; }) == 0);
        op.phase = 1;
        check(game.AdvanceDraw(op, () => { op.Next = new(); return true; }) == 0);
        op.Next = null;
        check(game.AdvanceDraw(op, () => { op.Selector = new(); return true; }) == 0);
        op.Selector = null;
        check(game.AdvanceDraw(op, () => { op.items.Clear(); return true; }) == 0);
        op.items.Add(button);
        check(game.AdvanceDraw(op, () => { op.items[0] = new Il2CppYgomSystem.UI.SelectionButtonFullScreen(); return true; }) == 0);
        op.items[0] = button;
        check(game.AdvanceDraw(op, () => { button.interactable = false; return true; }) == 0);
        button.interactable = true;
        check(button.Calls == 0);
        check(Next() == 1 && Next() == 0 && button.Calls == 1);
        op.phase = 6;
        check(Next() == 6 && Next() == 0 && button.Calls == 2);
        op.phase = 1;
        check(Next() == 0);
        op.uniqueID = 44;
        check(Next() == 1 && button.Calls == 3);
        op.uniqueID = 42;
        check(Next() == 0 && button.Calls == 3);
        op.phase = 6;
        check(Next() == 0 && button.Calls == 3);
        check(Traced.Done.Count == 0 && Traced.Missed.Count == 0);
        Traced.Room = before;
        Traced.Me = me;
        Traced.Calls.Clear();
    }
}
