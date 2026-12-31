"""A seat's questions, from what its client is told to what it is to send: the converter's request, the follower's facts, the agent's answer, the clicks.

    player = Player(table, follower, frames, hand, say)
    player.packet(body)       # a message of the server's: returns once what it asks is answered

follower: start(me, first, counts), question(request), reply(request, wanted) for the look ahead, answer(request, ...) (follow.py). frames: post(request)
-> the row to take. hand: do(question, rows, plan, sends) -> the message the client has sent for it, notice(view, kind) for one it answers by itself.
"""

from collections import deque
import json
from secrets import randbelow
import time

from ..shadow import engine as d, needs
from ..cards import NAME_SEARCHES, matches_listing, same_declared_name
from ..shadow import token_placement
from ..shadow.client import FAILURES, OutOfSync
from ..shadow import display
from ..md_prompts import order_menu
from .packets import CANCEL, COMMAND, LIST, PHASE, RESULT
from .simulation import simulation

OWN = 39  # the kind of the list of a pile's cards, once the pile was given the command


def pile_source_row(seat, menu, rows, pile, source):
    """Find the commanded copy in a single-choice list preceding an effect menu.

    A different card with just one effect can already have a label. A row
    for the chosen copy must still be unlabeled. Multiple rows for one
    instance could instead be the effect menu itself.
    """
    pending = getattr(seat, "pile_activation", None)
    n = len(menu["items"])
    if len(rows) != n + 1 or rows[-1]["api"] != "pass" or rows[-1]["args"]:
        return None
    seen, chosen = set(), None
    for k, row in enumerate(rows[:-1]):
        uid = d.pile_activation_uid(seat, pending, row, menu)
        if not uid or uid in seen or row["args"] != [k]:
            return None
        seen.add(uid)
        text = row["text_id"]
        if uid == pile:
            if text or source != (tuple(row["candidate_slot"]), row["card_id"]):
                return None
            chosen = k
        elif text and not matches_listing(row["card_id"], text & 0xFFFF):
            return None
    return chosen


def sends(view, kind, row):
    """The message for a row: (command, value), None for a value that is not known before."""
    api, args = row["api"], list(row["args"])
    if api in ("command", "target"):
        return COMMAND, list(d.submit(None, view, kind, row)[0][1:])
    if api == "draw":
        return COMMAND, None
    if api == "phase":
        return PHASE, [args[0]]
    if api == "dialog":
        return RESULT, [row.get("value", args[0])]
    if view == "WaitInput":
        return CANCEL, [int(api == "finish")]
    if api == "pass":
        return RESULT, [0]
    if kind >= 140:
        return RESULT, [row["card_id"]]
    return LIST, dict(multi=api == "multi", res=args if api == "multi" else args[0])


def fits(want, got, ask=None):
    """Whether a message of the client's is the one that was to be sent."""
    (cmd, value), (sent, body) = want, got
    if cmd is None:
        return False
    if cmd == LIST and value == dict(multi=True, res=[]) and sent == RESULT:
        # A cancelable optional list uses its Close button for zero.
        # Do not mistake a nonempty list or a positive dialog for it.
        return body == [0]
    if cmd != sent:
        return False
    if value is None:
        return True
    if (cmd == RESULT and isinstance(ask,(tuple,list)) and len(ask)==4 and ask[0]=="RunList"
            and type(ask[2]) is int and ask[2] in NAME_SEARCHES):
        # The name catalogue and the search UI can use different art.
        # Leave ordinary dialogs and instance selections byte-exact.
        if (not isinstance(value,list) or not isinstance(body,list) or len(value)!=1 or len(body)!=1
                or type(value[0]) is not int or type(body[0]) is not int
                or type(ask[1]) is not int or ask[1] not in (0,1) or ask[3] != 0):
            return False
        if value == body:
            return True
        return bool(same_declared_name(value[0],body[0])
                    and value[0] in d.declaration_menu(ask[2])[1])
    if cmd == COMMAND and value[1] == d.NOWHERE:
        return [int(x) for x in body][1:] == value[1:]  # the client names the player whose card it is about
    return [int(x) for x in body] == value if isinstance(value, list) else body == value


class Frames:
    """What the converter hears: the requests, numbered as they are posted, with the log and the receipts of those it was not told of."""

    def __init__(self, ask):
        self.ask, self.seq, self.log, self.at, self.events = ask, 0, [], None, []
        self.pile_refs = []
        self.back_refs = []

    def keep(self, said):
        """A question the converter is not asked: what was told with it comes with the next one."""
        facts = said["facts"]
        self.at = facts["log_at"] if self.at is None else self.at
        self.log += facts["log"]
        self.pile_refs.extend(facts.get("pile_refs", ()))
        self.back_refs.extend(facts.get("back_refs", ()))
        self.events += said["events"]

    def post(self, said, ahead=None):
        self.seq += 1
        facts = said["facts"]
        if facts is not None:
            if self.pile_refs:
                facts = dict(facts, pile_refs=self.pile_refs + facts.get("pile_refs", []))
                self.pile_refs = []
            if self.back_refs:
                facts = dict(facts, back_refs=self.back_refs + facts.get("back_refs", []))
                self.back_refs = []
            facts, self.log, self.at = (
                dict(facts, **(ahead or {}), log=self.log + facts["log"], log_at=facts["log_at"] if self.at is None else self.at),
                [],
                None,
            )
        said, self.events = dict(said, seq=self.seq, facts=facts, events=self.events + said["events"]), []
        return self.ask(d.service_frame(said))


class Player:
    def __init__(self, table, follower, frames, hand, say=print):
        self.t, self.follower, self.frames, self.hand, self.say = table, follower, frames, hand, say
        self.opens, self.unforeseen = None, 0  # the lines the follower expects once the card is opened; how often others came
        self.changed = 0
        self.pile_source = None
        self.planned = deque()
        self.submitting, self.zone_frame = [], None
        self.zone_receipt = None
        self.order_observed = False
        self.token_placement = None
        self.pile, self.owed, self.early, self.begun = (
            None,
            [],
            False,
            False,
        )  # the card of a pile whose list comes next; what the follower is still to be told; whether the zone of seat.placed was chosen before the command was sent, of which the follower has not heard

    def packet(self, body):
        for what, x in self.t.packet(body):
            self.take(what, x)

    def take(self, what, x):
        self.token_placement = None
        if not self.begun:
            self.begun = True
            self.follower.start(self.t.me, self.t.first, self.t.counts)
            if getattr(self.t, "opening", None) is not None:
                self.follower.initialise(self.t.opening)
            self.hand.room = self.t.room
        if what == "tell":
            # The SDK has already advanced to the last planned step.
            # Intermediate animation snapshots would rewind its board.
            if not self.planned:
                self.frames.post(x)
        elif what == "ask":
            self.question(*x)
        else:
            self.end(*x)

    def end(self, result, finish):
        if self.planned or self.zone_receipt:
            raise OutOfSync("a planned summon step was never confirmed")
        seat = self.t.seat
        seat.events += [dict(name="Outcome", result=result, finish=finish), dict(name="Detached")]
        closing = self.t.terminal()
        if getattr(self, "order_observed", False) or display.at_end(closing):
            seat.events.extend(self.public_evidence(self.follower.finish(closing)))
        said = seat.request(False)
        # The final interval may include client-only acknowledgements.
        # Send exactly the same public rows the shadow consumes, without
        # exposing any of the local engine's objects or private commands.
        said["closing"] = d.closing_interval(
            closing["log_at"], closing["log"], closing.get("pile_refs", ()),
            back_refs=closing.get("back_refs", ()), prefix_backs=self.frames.back_refs,
            prefix_at=self.frames.at, prefix=self.frames.log, prefix_refs=self.frames.pile_refs)
        self.frames.post(said)

    # One question of the server's, which may be several of the converter's ---------------------------------------------------
    def public_evidence(self, report):
        observed, self.order_observed = self.order_observed, False
        return [e for e in display.events(report) if e["name"] != "DeckBottom" or observed]

    def hears(self, said, first, *, requested=False):
        """The follower is told a request: the first at once, what is asked after it once the client has sent the answer."""
        if first or not requested:
            self.token_placement = None
        if first:
            self.follower.question(said)
            if displays := self.public_evidence(getattr(self.follower,"got",None)):
                self.frames.events.extend(displays)
        else:
            self.owed.append(("question", said))

    def ask(self, said, first):
        """The row of a request to take: the converter hears of it with the next one."""
        if self.planned:
            self.token_placement = None
            return self.confirm_step(said, first)
        self.hears(said, first, requested=True)
        wants = needs(said, self.t.seat.scales)
        if wants and not first:
            raise OutOfSync(f"missing advance menu for a nested question {wants}")
        ahead = self.follower.reply(said, wants) if wants and first else {}
        outgoing = self.name_token(said, first)
        k = self.frames.post(outgoing, ahead)
        self.submitting.append(self.frames.seq)
        row = said["frame"]["choices"][k]
        self.opens = (
            (ahead.get("opens") or {}).get(str(k)) if row["api"] == "command" else self.opens if row["api"] == "pick" else None
        )
        self.owed.append(("answer", said, dict(row=k)))
        self.t.seat.events.append(dict(name="Picked" if row["api"] == "pick" else "Submitted", choice=k, request=self.frames.seq))
        return row

    def name_token(self, said, first):
        """Only a nested position for this same zone choice shares its proof."""
        prior, self.token_placement = getattr(self, "token_placement", None), None
        if first:
            got = getattr(self.follower, "got", None)
            if not isinstance(got, dict) or not got.get("generated_token"):
                return said
            if got.get("seq") != said["seq"] or any(f in got for f in FAILURES):
                raise OutOfSync("unverified placement")
            facts = said["facts"]
            proof = token_placement.placement(said), got["generated_token"]
            outgoing = token_placement.named(said, proof)
            if tuple(facts["ask"][:2]) == ("WaitInput", 7):
                self.token_placement = (said["seq"] + 1, facts["log_at"] + len(facts["log"]), proof)
            return outgoing
        facts = said.get("facts")
        if (prior and facts and (said["seq"], facts.get("log_at")) == prior[:2]
                and tuple(facts["ask"][:2]) == ("RunDialog", 10) and not facts["log"]
                and (facts.get("placing") or {}).get("card") == 0):
            return token_placement.named(said, prior[2])
        return said

    def quiet(self, said, first, **answer):
        """A request that only the follower is told of, with what is answered."""
        self.hears(said, first)
        self.frames.keep(d.blind_observation(said))
        self.owed.append(("answer", said, answer))

    def question(self, view, a, b, c):
        seat, room, me, ask = self.t.seat, self.t.room, self.t.me, (view, a, b, c)
        if view == "RunDialog" and a in d.NOTICES or view == "RunList" and b == d.AUTO:
            self.hand.notice(view, a)
            return
        if timing := simulation(self.hand):
            timing.begin()
        earlier, (placed, chosen), early = seat.earlier(), seat.placed or (0, None), self.early
        if self.zone_receipt and ask[:2] == ("WaitInput", 7) and b != self.zone_receipt[0]:
            raise OutOfSync("the server requested a different card for the early placement")
        seat.prompt = earlier or seat.prompt
        if early and (view == "WaitInput" and a <= 6 or view == "RunDialog" and a == 4):
            if self.zone_receipt:
                raise OutOfSync("the client submitted a placement the server did not request")
            self.say("the zone is not asked for", chosen, "but", ask)
            self.zone_frame = None
            early = False
        now = (
            ask[:3] == ("WaitInput", 7, placed) or early and earlier and view == "RunDialog" and a == 10 and c & 0xFFFF == placed
        )  # the zone is asked for; else, where it was chosen before the command, a cost is to be paid first
        if now or not early:
            seat.placed, self.early = None, False
        if now and not early:
            if self.zone_frame is not None:
                self.submitting.append(self.zone_frame)
                self.zone_frame = None
            return self.done(ask, [chosen], [chosen], sends(view, a, chosen))  # the client answers with the zone chosen before
        plan, first, (pile, self.pile) = [], True, (self.pile, None)
        source,self.pile_source = self.pile_source,None
        while True:
            said = seat.request(True)
            kind, rows = said["frame"]["subtype"], said["frame"]["choices"]
            if first and getattr(self.hand, "attacking", None) and hasattr(self.hand, "confirm_battle"):
                self.hand.confirm_battle(said)
            if self.opens and first and pile and view == "RunList" and b == OWN:
                # RunList 39 selects either a card in a pile or an
                # effect. The former still owes the effect question.
                # Require the original slot and local instance before
                # dispatching. Keep the prediction until the next menu.
                k = pile_source_row(seat, room.list(), rows, pile, source)
                if ask != ("RunList",me,OWN,0) or kind != OWN or k is None:
                    raise OutOfSync("the activation source changed before the effect menu")
                self.quiet(said,first,row=k)
                plan.append(rows[k])
                break
            if self.opens and first and view == "RunList" and b == OWN:
                self.foreseen(ask, [r["text_id"] for r in rows if r["api"] == "list"])
            elif self.opens and first and (view == "WaitInput" and a <= 6 or view == "RunDialog" and a in (4, 6)):
                self.foreseen(ask, [r["text_id"] for r in rows] if view == "RunDialog" and a == 6 else self.opens[:1])
            if now:  # the converter has answered this one already
                now, k = False, next((k for k, r in enumerate(rows) if r["args"] == chosen["args"]), None)
                if k is None:
                    raise OutOfSync("the zone selected before payment is no longer available")
                if self.planned:
                    if self.confirm_step(said, first) != chosen:
                        raise OutOfSync("the preselected zone changed")
                else:
                    self.quiet(said, first, row=k)
                    if self.zone_frame is not None:
                        self.submitting.append(self.zone_frame)
                        self.zone_frame = None
                plan.append(rows[k])
                first = False
                if not earlier:
                    break
                # The position dialog is confirmed first. Its RESULT
                # cannot acknowledge the following placement COMMAND.
                if self.submitting:
                    self.zone_frame = self.submitting.pop()
                seat.prompt, earlier, seat.zones, seat.placed = ask, None, 0, (placed, rows[k])
                continue
            if not rows:
                self.hears(said, first)
                self.frames.keep(said)
                return self.done(ask, [], [], None, said)
            if (first and view == "RunList" and (a,b,c) == (me,138,0) and kind == 138
                    and not self.planned and not self.submitting and hasattr(self.hand,"blind_reply")):
                sel = said["frame"]["selection"]
                n,low,high = sel["count"],sel["min"],sel["max"]
                if (any(type(v) is not int for v in (n,low,high)) or n < 1 or high < 1
                        or not 0 <= low <= min(n,high) or sel["multi"] is not False or sel["picked"]
                        or len(rows) != n + int(low == 0)
                        or low == 0 and (rows[-1]["api"] != "pass" or rows[-1]["args"])
                        or any(r["api"] != "blind" or r["args"] != [i] or r.get("card_id")
                               or r.get("candidate_slot") is not None for i,r in enumerate(rows[:n]))):
                    raise OutOfSync("unexpected blind list")
                receipt = self.hand.blind_reply(n,(low,high))
                if receipt is not None:
                    # Preserve all preceding public displays. Do not ask
                    # the policy to answer a selection already submitted.
                    k = receipt[1]["res"]
                    self.quiet(said,True,row=k)
                    return self.done(ask,rows,[rows[k]],sends(view,kind,rows[k]),received=receipt)
                if d.blind_count(said["frame"]):
                    # The HUD asks for a blind pick. Sample once, before
                    # either output path starts. Never sample on a repaint.
                    k = randbelow(n)
                    self.say("local blind selection",dict(count=n,index=k))
                    self.quiet(said,True,row=k)
                    return self.done(ask,rows,[rows[k]],sends(view,kind,rows[k]),local_blind=True)
            if first and view == "RunDialog" and a == 4 and hasattr(self.hand, "automatic"):
                answer = self.hand.automatic()
                if answer is not None:
                    # On entry the client can send its own timing response
                    # before the activation toggle is ready. Keep the exact
                    # receipt. Never ask the agent a question already closed.
                    k = next((i for i, r in enumerate(rows) if r["api"] == "dialog" and r["args"] == [answer]), None)
                    if k is None:
                        raise OutOfSync("the automatic timing response was not offered")
                    self.quiet(said, True, row=k)
                    return self.done(ask, rows, [rows[k]], sends(view, kind, rows[k]))
            if (
                view == "RunDialog"
                and a == 4
                and not c
                and (k := next((k for k, r in enumerate(rows) if r["args"] == [0]), None)) is not None
            ):  # there is nothing to respond with: the client does not show it
                self.quiet(said, first, row=k)
                plan.append(rows[k])
                break
            if copies := seat.copies if view == "RunList" and kind < 138 else None:  # cards nobody can tell apart
                self.quiet(said, first, copies=copies)
                plan.append(dict(api=copies[0], args=copies[1]))
                break
            if pile and view == "RunList" and kind == OWN:  # the pile's cards: the one it was about
                k = next(
                    (k for k, r in enumerate(rows) if r["api"] == "list" and room.list()["items"][r["args"][0]][1] == pile), None
                )
                if k is not None:
                    self.quiet(said, first, row=k)
                    plan.append(rows[k])
                    break
                raise OutOfSync(f"the selected card is missing from the pile at {said['seq']}")
            row = self.ask(said, first)
            first = False
            args = row["args"]
            plan.append(row)
            if earlier:
                seat.prompt, earlier = ask, None
                if seat.zones:
                    self.zone_frame = self.submitting.pop()
                    seat.zones, seat.placed = 0, (c & 0xFFFF, row)
                elif args == [0]:
                    plan = [dict(row, args=[seat.unused()])]
                    break  # no effect: the line of the dialog that says so
                continue
            if row["api"] == "pick":
                seat.picks.append(args[0])
                continue
            command = row["api"] == "command"
            seat.scales = command and args[1] in d.SCALES and args[3] == 2
            if (
                command and view == "WaitInput" and a in (1, 2, 3) and args[1] in d.PILES and args[2]
            ):  # the client gives the command to the pile, and the server lists its cards
                own = next(
                    (n for n, r in enumerate(rows) if r["api"] == "command" and r["args"] == [me, args[1], 0, args[3]]), None
                )
                if own is None:
                    break
                self.pile = seat.subject(args)
                if self.opens:
                    self.pile_source = (args[0],args[1],args[2]-1),row["card_id"]
                self.owed[-1] = "answer", said, dict(row=own)
                plan[-1] = dict(rows[own], card=self.pile)
            break
        answers = [r for r in plan if r["api"] != "pick"]
        self.done(ask, rows, plan, sends(view, kind, answers[-1] if view == "RunDialog" else answers[0]))

    def foreseen(self, ask, got):
        """The lines of a card's effects against those the follower expected before the card was chosen. A card with one effect goes on without them."""
        want, self.opens = [x for x in self.opens if x != d.UNUSED], None
        got = [x for x in got if x != d.UNUSED]
        if sorted(want) != sorted(got):
            self.unforeseen += 1
            self.say("OTHER EFFECTS THAN FORESEEN", ask, "foreseen", want, "offered", got)

    def confirm_step(self, said, first):
        """Check the actual room prompt before using an already chosen
        cost or zone. The follower only gets the real prompt and action.
        """
        expected, k, seq = self.planned[0]
        for key in ("frame", "facts", "armed", "gy_command", "ed_command", "attack_targets"):
            left, right = expected[key],json.loads(json.dumps(said[key]))
            if key == "facts" and "players" in left and "players" in right:
                # A predicted step belongs to a different engine. Keep
                # exact row order for the choices and all card references.
                for records in (left["players"],right["players"]):
                    if (not isinstance(records,list) or any(not isinstance(r,list) or len(r)!=4
                            or any(type(x) is not int or not 0 <= x <= 65535 for x in r) for r in records)):
                        raise OutOfSync(f"invalid player effects at SDK step {seq}")
                left = dict(left,players=d.effect_keys(left["players"]))
                right = dict(right,players=d.effect_keys(right["players"]))
            if left != right:
                raise OutOfSync(f"hand summon {key} changed at SDK step {seq}")
        self.planned.popleft()
        self.submitting.append(seq)
        self.hears(said, first)
        self.owed.append(("answer", said, dict(row=k)))
        self.t.seat.events.append(dict(name="Submitted", choice=k, request=seq))
        self.say("confirmed summon step", seq, said["facts"]["ask"], k)
        return said["frame"]["choices"][k]

    def plan_placement(self, uid, zones):
        """The HUD offers occupied monster zones that a cost may free.
        Ask the SDK for the payments in native order before selecting
        the resulting zone. Never propose a payment on the agent's behalf.
        """
        if self.planned:
            raise OutOfSync("a hand summon is already awaiting confirmation")
        if len(self.owed) != 1 or self.owed[0][0] != "answer":
            return None
        _, command, how = self.owed[0]
        k = how.get("row")
        if k is None or command["facts"]["ask"][:2] != ["WaitInput", 2]:
            return None
        action, me = command["frame"]["choices"][k], self.t.me
        if action["api"] != "command" or action["args"][:2] != [me, d.HAND] or action["args"][3] not in (2, 4, 6):
            return None
        counts = command["frame"]["board"]["counts"]
        offered = [(p, z) for p in (me, 1-me) for z in range(7) if zones & (1 << (16*p + z))]
        if not any(counts[p][z] for p, z in offered):
            return None
        events = list(self.t.seat.events)
        seen = set()
        while True:
            q = self.follower.summon(command, k)
            if q is None:
                if not self.planned:
                    return None
                raise OutOfSync("unconfirmed step after a hand summon cost")
            ask = q["facts"]["ask"]
            placing = ask[:2] == ["WaitInput", 7]
            if placing and not self.planned:
                return None
            if placing:
                if (q["facts"].get("placing") or {}).get("card") != action["card_id"]:
                    raise OutOfSync("a different monster would be placed")
                ask[2] = uid  # the room and private engine allocate their own UIDs
                if any(tuple(r["args"][:2]) not in offered for r in q["frame"]["choices"]):
                    raise OutOfSync("the HUD does not offer the resulting placement")
            elif ask[:2] not in (["WaitInput", 8], ["RunDialog", 3]):
                raise OutOfSync("unexpected hand summon step")
            key = json.dumps([q["frame"], ask], sort_keys=True)
            if key in seen:
                raise OutOfSync("the summon payment did not advance")
            seen.add(key)
            q = dict(q, duel=command["duel"], events=events + q["events"])
            k = self.frames.post(q)
            row = q["frame"]["choices"][k]
            self.planned.append((q, k, self.frames.seq))
            events = [dict(name="Submitted", choice=k, request=self.frames.seq)]
            if placing:
                self.t.seat.placed, self.early = (uid, row), True
                return row
            if row["api"] == "pass" or row["api"] == "dialog" and row["args"] == [0]:
                # The agent declined the cost. Open the payment window
                # to deliver that answer, with no placement committed.
                return dict(api="target", args=[*offered[0], 0, 12], card_id=0, text_id=0)

    def place(self, uid, zones):
        """The zone for a card of the hand, where the client asks for it before it sends the command: the question the server will ask then."""
        if (planned := self.plan_placement(uid, zones)) is not None:
            return planned
        seat = self.t.seat
        prompt, seat.prompt, seat.zones = seat.prompt, ("WaitInput", 7, uid, -1), zones
        owed, self.owed = self.owed, []
        row = self.ask(seat.request(True), False)
        self.zone_frame = self.submitting.pop()
        self.owed, self.early = owed, True
        seat.prompt, seat.zones, seat.placed = prompt, 0, (uid, row)
        return row

    def placed_early(self, ask, plan, want, got):
        """A hand command and its placement can share a single visible receipt.

        Keep the command. Consume the observed target only when the server
        opens the matching zone prompt for that same card and SDK frame.
        """
        if (not got or not self.early or self.planned or not self.zone_frame
                or len(plan) != 2 or len(self.owed) != 1 or self.owed[0][0] != "answer"
                or ask[0] != "WaitInput" or ask[1] not in (2, 3, 4, 5)
                or getattr(self.hand, "delivered_zone", None) is not plan[1]):
            return False
        command, zone = plan
        _, question, how = self.owed[0]
        k = how.get("row")
        if (command["api"] != "command" or command["args"][:2] != [self.t.me, d.HAND]
                or not command["card_id"] or type(k) is not int or not 0 <= k < len(question["frame"]["choices"])
                or list(ask) != question["facts"]["ask"]
                or question["frame"]["choices"][k] != command
                or want != sends(*ask[:2], command) or zone["api"] != "target"
                or not fits(sends("WaitInput", 7, zone), got)):
            return False
        uid, chosen = self.t.seat.placed or (0, None)
        if not uid or uid != self.t.seat.subject(command["args"]) or chosen is not zone:
            return False
        if self.zone_receipt:
            raise OutOfSync("two placements claimed the same hand command")
        self.zone_receipt = uid, self.zone_frame, got
        self.say("early placement receipt", dict(frame=self.zone_frame, actual=got))
        # The physical target was observed by the driver. Only the
        # preceding command advanced without a separate receipt.
        self.hand.counts["answered unseen"] += 1
        return True

    def done(self, ask, rows, plan, want, said=None, *, received=None, local_blind=False):
        """Has it done, and tells the follower what came of it."""
        self.hand.zone = lambda zones: self.place(
            self.t.seat.subject(plan[0]["args"]) if plan and plan[0]["api"] == "command" else ask[2], zones
        )  # the client asks for one by itself
        # Pin the submitted frames *before* a placement overlay can
        # request a later cost or zone. Their receipts arrive separately.
        submitted, self.submitting = self.submitting, []
        seq = submitted[-1] if submitted else 0
        self.say("dispatch", dict(frames=submitted))
        start = time.monotonic()
        if received is not None:
            if submitted or not fits(want,received):
                raise OutOfSync("the received answer is not this automatic selection")
            got = received
        elif self.zone_receipt and ask[:2] == ("WaitInput", 7):
            uid, frame, got = self.zone_receipt
            if uid != ask[2] or submitted != [frame] or not want or not fits(want, got):
                raise OutOfSync("the early placement is for a different card, frame or zone")
            self.zone_receipt = None
        else:
            got = self.hand.do(ask, rows, plan, want)
            if self.placed_early(ask, plan, want, got):
                got = ()
        if local_blind and (not isinstance(got,tuple) or len(got) != 2 or got[0] != LIST
                            or not isinstance(got[1],dict) or got[1].keys() != {"multi","res"}
                            or got[1]["multi"] is not False or type(got[1]["res"]) is not int
                            or not 0 <= got[1]["res"] < len(rows)):
            raise OutOfSync("no confirmed response for the local blind selection")
        matched = fits(want,got,ask) if got and want is not None else None
        status = ("advanced" if got == () else "automatic" if want is None else
                  "matched" if matched else "different")
        self.say("receipt", dict(seq=seq, frames=submitted, status=status, ms=round((time.monotonic() - start) * 1000),
                                 expected=want, actual=got))
        seat = self.t.seat
        if hasattr(self.follower, "journal"):
            self.follower.journal(receipt=dict(
                frame=seq, frames=submitted, ask=list(ask), observed=bool(got),
                command=got[0] if got else None, advanced=got == (),
                expected=want, actual=got,
                matched=matched,
            ))
        if want is None:
            self.say("a question without a row that we know", ask, got)
            self.owed.append(("answer", said, dict(unoffered=list(ask), calls=self.calls(got))))
        elif got == ():
            self.say("client advanced before a local receipt was visible", ask)
        elif not matched:
            if self.planned:
                raise OutOfSync("the client submitted a different hand summon step")
            self.changed += 1
            self.opens = None
            self.say("the client has sent something else", ask, "wanted", want, "sent", got)
            seat.placed = self.pile = self.pile_source = self.zone_frame = None
            self.early = False
            seat.events = [e for e in seat.events if e["name"] not in ("Picked", "Submitted")] + [dict(name="ManualInput")]
            if (n := next((n for n, x in enumerate(self.owed) if x[0] == "answer"), None)) is not None:
                self.owed = [*self.owed[:n], ("answer", self.owed[n][1], self.real(self.owed[n][1], ask, got))]
        if (status == "matched" and seq and ask[0] == "RunList" and got[0] == LIST
                and isinstance(got[1], dict) and got[1].get("multi") is True and self.owed
                and self.owed[-1][0] == "answer"):
            # The clicks were planned before the hand acted. Certify the
            # final multi-submit only when the actual LIST includes every
            # ordered index. Progress without a local receipt is insufficient.
            _, request, how = self.owed[-1]
            result = got[1].get("res")
            if (request and order_menu(ask[2], (request.get("facts") or {}).get("said"))
                    and isinstance(result, list) and all(type(i) is int for i in result)
                    and len(result) >= 2 and sorted(result) == list(range(len(result)))
                    and plan and plan[-1].get("api") == "multi" and plan[-1]["args"] == result
                    and type(how.get("row")) is int):
                marks = [e for e in seat.events if e["name"] == "Submitted" and e["request"] == seq]
                if len(marks) == 1 and marks[0]["choice"] == how["row"]:
                    marks[0]["receipt"] = "matched"
                    self.order_observed = True
        # The source of the next effect dialog belongs to the receipt.
        # A pile command may have been collapsed to a header, or the
        # operator may have selected a different identical copy.
        if ask[0] == "WaitInput" or ask[:3] == ("RunList",self.t.me,OWN):
            actual = next((q["frame"]["choices"][how["row"]]
                           for what,q,how in (x for x in self.owed if x[0] == "answer")
                           if type(how.get("row")) is int),None)
            if actual is None:
                seat.commanded,seat.pile_activation,seat.from_pile = 0,None,False
            else:
                kind = ask[1] if ask[0] == "WaitInput" else ask[2]
                seat.commanded = d.activation_uid(seat,ask[0],kind,actual)
        else:
            seat.commanded,seat.pile_activation,seat.from_pile = 0,None,False
        for what, q, *more in self.owed:
            if what == "question":
                self.follower.question(q)
            else:
                self.follower.answer(q, **more[0])
        if (hasattr(self.follower,"trigger")
                and ask[:3] == ("RunList",self.t.me,39)
                and len(self.owed) == 1 and self.owed[0][0] == "answer"
                and len(plan) == 1 and plan[0].get("api") == "list"
                and (status == "matched" or status == "advanced" and getattr(self.hand,"delivered_row",None) is plan[0])):
            _, observed, how = self.owed[0]
            self.t.remember_trigger(observed,how.get("row"),self.follower.trigger)
        if (hasattr(self.follower,"trigger") and ask[:3] == ("RunList",self.t.me,6)
                and len(self.owed) == 1 and self.owed[0][0] == "answer" and len(plan) == 1
                and plan[0].get("api") == "list" and status in ("matched","advanced")):
            _, observed, how = self.owed[0]
            self.t.remember_target(observed,how.get("row"),self.follower.trigger)
        self.owed = []

    def real(self, said, ask, got):
        """The answer by what was sent: its row, else the calls it stands for."""
        rows, kind = said["frame"]["choices"], said["frame"]["subtype"]
        k = next((k for k, r in enumerate(rows) if got and r["api"] != "pick" and fits(sends(ask[0], kind, r), got, ask)), None)
        return dict(row=k) if k is not None else dict(unoffered=list(ask), calls=self.calls(got))

    def calls(self, got):
        if not got:
            return []
        cmd, v = got
        if cmd == COMMAND:
            return [["DuelComDoCommand", *v]]
        if cmd == CANCEL:
            return [["DuelComCancelCommand2", int(v[0])]]
        if cmd == RESULT:
            return [["DuelDlgSetResult", v[0]]]
        if cmd == PHASE:
            return [["DuelComMovePhase", v[0]]]
        return [
            list(x)
            for x in d.submit(
                self.t.room,
                "RunList",
                self.t.seat.prompt[2],
                dict(api="multi" if v["multi"] else "list", args=list(v["res"]) if v["multi"] else [v["res"]]),
            )
        ]
