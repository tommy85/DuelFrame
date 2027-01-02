"""What the other player did, by the rows of the log that come next: each question of the engine's to that player has its rule."""

import collections
import itertools

from ..md_prompts import SHOW_CARDS
from . import engine as d
from . import pending as queued
from . import targets as declared
from . import values as observed_values
from . import control
from . import piles, eligibility, payments, coin, continuation, extra, display, battle
from .base import CARD_TYPES, DECK, EXTRA, EXTRA_MONSTERS, FIRST, GRAVE, HAND, OUT, RITUAL_MONSTERS, SYNCHROS, SYSTEM, TUNERS
from .ledger import paid_hand_action, place, returned_top

# What a question's text says of the card: the reason of its move (CardMove), 3 Special Summoned, 8 Tributed
ROLE = {**dict.fromkeys((26, 36, 37, 48, 91, 151, 233, 234, 240, 285, 286, 381, 415, 478, 740), 3), **dict.fromkeys((18, 19, 116, 207), 8)}
SUMMON = 47, 53  # "Special Summon it?"
ONLY = {
    53: (3,),
    335: (8,),
    336: (8,),
    338: (8,),
    500: (2, 5),
    72: (13,),
    487: (1,),
    497: (6,),
}  # questions he says yes to where the log moves a card for one of these reasons next, and no to anywhere else
SOME = 291, 321, 775  # those he says no to where the link ends
LATER_COMMAND = object()


class Rules:
    def rows(self, n=80):
        return self.want[self.cursor : self.cursor + n]

    def flip_position(self, uid):
        """The position dialog can concern an existing monster rather
        than one about to move. Keep the position shown by this flip."""
        if (not uid or self.next >= len(self.asked)
                or not 0 <= self.cursor < self.asked[self.next]["end"] <= len(self.want)):
            return None
        view, address, up, why, card = self.want[self.cursor]
        if view != "CardFlipTurn" or up != 1 or why or not address >> 14 & 1 or not card:
            return None
        p,z,i = place(address)
        if (z < 7 and not i and self.uid(p,z,i) == uid and self.card(uid) == card
                and not self.e("DuelGetCardFace",p,z,i) & 255):
            return address

    def replayed_attacker(self, declaration):
        """Require an uninterrupted attacking instance across a replay."""
        attacker = declaration[1]
        p,z = attacker&255,attacker>>8
        for n in range(self.cursor-1,0,-1):
            view,a,b,c,_ = row = self.want[n]
            if view == "BattleAttack":
                return (row[:3]==declaration[:3] and 0 <= c <= 7 and not row[4]
                        and self.want[n-1]==declaration)
            if (view in ("BattleRun","BattleEnd","TurnChange","PhaseChange","DuelEnd")
                    or view in ("CardMove","CardSwap") and (p,z,0) in (place(b),place(c))
                    or view=="CardFlipTurn" and place(a)==(p,z,0)
                    or view=="MonstShuffle" and a&1==p and b & 1<<z):
                return False
        return False

    def placed_before_priority(self,facts,board):
        """A face-up placement while resolving a link can report a
        zero-effect CardHappen. It does not start an optional link."""
        active = self.public.activating
        seen = facts.get("activating")
        if not active:
            return seen is None
        p,z,uid,mid,effect = (active.get(k) for k in ("player","zone","uid","card","effect"))
        start = facts.get("log_at")
        if (p!=self.me or not 7<=z<=11 or not uid or not mid or effect!=0 or self.public.chain
                or not self.next or type(start) is not int or not 2<=start<=self.cursor-3
                or facts.get("log")!=self.want[start:self.cursor]
                or seen not in (None,dict(player=p,zone=z,card=mid,effect=0,now=[p,z,0]))
                or eligibility.visible_object(self,board,(p,z,0),uid)!=mid):
            return False
        previous = self.asked[self.next-1]
        if (previous["end"]!=start or previous.get("ask",[])[:2]!=["WaitInput",7]
                or not previous.get("said")):
            return False
        packet = previous["said"][0]
        proof,frame = packet["facts"],packet["frame"]
        chain,level = proof.get("chain",()),proof.get("resolving")
        options = [i for i,x in enumerate(frame["choices"])
                   if x["api"]=="target" and x["args"]==[p,z,0,12]]
        if (type(level) is not int or not 1<=level<=len(chain)
                or any(c["number"]!=i or c["state"]!=(0 if i<level else 1 if i==level else 2)
                       for i,c in enumerate(chain,1))
                or proof.get("ask")!=previous["ask"] or frame["board"]["my_player"]!=p
                or len(options)!=1 or "row" in packet and (type(packet["row"]) is not int or options!=[packet["row"]])):
            return False
        link = chain[level-1]
        slot = p | z<<1 | 1<<14
        zone,source = link["zone"],link["card"]
        log = facts["log"]
        end = next((i+1 for i,r in enumerate(log) if r[0]=="ChainEnd" and r[3]==1),None)
        if end is None or declared.snapshot(log[:end],chain[:level])!=[]:
            return False
        # Used spells may leave the field after ChainEnd. Check their
        # particular movement and final public grave stay separately.
        gone = set()
        for n in range(start+end,self.cursor):
            moved = eligibility.spent_backrow(self,board,n,start,start+end)
            if not moved or moved in gone:
                return False
            gone.add(moved)
        return (link["player"]==p and self.want[start-2:start+2]==[
                    ["ChainRun",257*p,zone,level,source],["ChainStep",257*p,zone,0,source],
                    ["CardMove",0,p | DECK<<1,slot,mid],["CardHappen",slot,mid,0,mid]]
                and self.uids[start:start+2]==[uid,uid]
                and self.same_monster(self.want[start+2:self.cursor],(p,z)))

    def published_priority(self, q):
        """Has this seat already received priority without another
        activation on the current interval? Never read its answer."""
        if not q.get("said") or q.get("end") != self.cursor:
            return False
        packet = q["said"][0]
        facts,frame = packet["facts"],packet["frame"]
        ask,board = q.get("ask"),frame["board"]
        if (not ask or len(ask) != 4 or facts.get("ask") != ask
                or (frame.get("window"),frame.get("subtype")) != tuple(ask[:2])
                or board.get("my_player") != self.me or board.get("turn") != self.e("DuelGetTurnNum")
                or board.get("turn_player") != self.e("DuelWhichTurnNow")
                or board.get("phase") != self.e("DuelGetCurrentPhase")
                or self.public.resolving or facts.get("locked") != []
                or not self.placed_before_priority(facts,board) or facts.get("resolving") is not None):
            return False
        # An optional trigger list can close on a response to an
        # existing link. Check that there is no additional link. Any
        # prior targets and locations are checked at the actual prompt.
        chain = facts.get("chain")
        keys = ("number","player","zone","card","effect","state")
        if (not isinstance(chain,list) or len(chain) != len(self.public.chain)
                or any(x.get("number")!=i or x.get("state")!=0
                       or any(x.get(k) != y.get(k) for k in keys)
                       for i,(x,y) in enumerate(zip(chain,self.public.chain),1))):
            return False
        if ask == ["WaitInput",3,0,2]:
            return not chain and board["phase"] == 3 and board["turn_player"] == self.me
        return (ask[:3] == ["RunDialog",4,1] and ask[3] in (0,1,2,3,4)
                and (facts.get("asking") or {}).get("text")==1)

    def attack_target_prompt(self,q,declaration):
        """The attacking seat can receive a target list immediately
        after the declaration, with no separate replay confirmation."""
        if (q.get("ask")!=["WaitInput",8,49,-1] or not q.get("said")
                or q["end"]!=self.cursor+1 or declaration[1]&255!=self.me):
            return False
        packet = q["said"][0]
        frame,facts = packet["frame"],packet["facts"]
        board = frame["board"]
        p,z = self.me,declaration[1]>>8
        start = facts.get("log_at")
        if (facts.get("ask")!=q["ask"] or facts.get("said")!=dict(text=222,mix=[])
                or type(start) is not int or not 0<=start<=self.cursor or facts.get("log")!=self.want[start:q["end"]]
                or frame.get("window")!="WaitInput" or frame.get("subtype")!=8
                or board.get("my_player")!=p or board.get("turn_player")!=p or board.get("phase")!=3
                or board.get("turn")!=self.e("DuelGetTurnNum") or not frame["choices"]
                or facts.get("chain")!=[] or facts.get("locked")!=[]
                or facts.get("activating") is not None or facts.get("resolving") is not None
                or not eligibility.visible_object(self,board,(p,z,0),self.uid(p,z,0))):
            return False
        seen = {self.uid(p,z,0)}
        for item in frame["choices"]:
            args = item.get("args",())
            if (item.get("api")!="target" or len(args)!=4 or args[0]!=self.him or not 0<=args[1]<7
                    or args[2:]!=[0,12] or not item.get("card_id")
                    or (uid:=self.uid(*args[:3])) in seen
                    or eligibility.visible_object(self,board,args[:3],uid)!=item["card_id"]):
                return False
            seen.add(uid)
        return True

    def public_card_type(self, rows):
        """A type declaration can be followed by sending a whole group
        of that type from hand or field. Require every name up to ChainEnd."""
        group = list(itertools.takewhile(lambda r: r[0] == "CardMove" and not (r[1] >> 16 & 255)
                                         and place(r[2])[0] == self.him and place(r[2])[1] <= HAND
                                         and place(r[3])[1] == GRAVE, rows))
        if not group or len(group) == len(rows) or rows[len(group)][0] != "ChainEnd":
            return None
        types = {CARD_TYPES.get(r[4]) for r in group}
        if len(types) == 1:
            return {1: 440, 2: 441, 4: 442}.get(types.pop())

    def automatic_after_draw(self):
        """A mandatory effect can follow the free response to a draw.
        Confirm the engine's immediate callback on the same instance
        before passing that response, without committing a command."""
        at = self.cursor
        if (not at or self.next >= len(self.asked) or self.public.chain or self.public.resolving
                or not at+2 <= self.asked[self.next]["end"] <= len(self.want)
                or self.e("DuelGetCurrentPhase") != 0 or self.e("DuelWhichTurnNow") != self.me):
            return False
        drawn, action, link = self.want[at-1:at+2]
        owner, zone, index = place(action[1])
        if (drawn[:3] != ["CardMove",9 << 16,self.me | DECK << 1]
                or place(drawn[3])[:2] != (self.me,HAND) or action[0] != "CardHappen"
                or not action[3] >> 16 or action[3] & 65535 or not action[4] or action[4] != action[2] or owner != self.him
                or zone >= 7 or index or not action[1] >> 14 & 1
                or link != ["ChainSet",owner*257,zone,1,action[4]]
                or not (uid := self.uid(owner,zone,0)) or self.card(uid) != action[4]
                or not self.e("DuelGetCardFace",owner,zone,0) & 255):
            return False
        # The automatic notice is dispatched to dialog user zero for
        # either owner. The upper half of its argument names the owner.
        notice = ("RunDialog",2,1,owner << 16 | uid)
        mark = ("CardHappen",action[1],action[2],action[3] | uid)
        expected = [("CardUpdate",0,0,0),("CutinActivate",owner,uid,action[3] | 0x204),mark,notice]
        with d.aside(self.e):
            events = []
            prompt = d.after(self.e,[("DuelDlgSetResult",0)],events)
            return events == expected and prompt == notice and self.e.waiting == (*notice,0)

    def extra_summon(self, row, items):
        """An already face-up Extra Deck monster retains its public
        index on leaving. A face-down source has no usable index."""
        if (row[0] != "CardMove" or row[1] >> 16 & 255 != 3 or not row[2] >> 14 & 1
                or place(row[2])[1] != EXTRA or place(row[3])[1] >= 7 or not row[4]):
            return None
        slot = place(row[2])
        if not self.e("DuelGetCardFace", *slot) & 255:
            return None
        if piles.extra_receipt(self,getattr(self,"cursor",0)):
            uid = piles.extra_source(self,self.cursor)
            if not uid or row != self.want[self.cursor]:
                return None
        else:
            uid = self.uid(*slot)
        indices = [i for i,x in enumerate(items) if x[1] == uid]
        if uid and len(indices) == 1 and tuple(items[indices[0]][:3]) == (row[4],uid,EXTRA):
            return indices[0]

    def inclusive_payment(self, paid, prompt=None):
        """Require the source, exact cost and resulting public activation."""
        prompt = self.waiting if prompt is None else prompt
        if (not self.cursor or not prompt or prompt[:3] != ("RunDialog", 13, 97)
                or prompt[3] & 0xffff != 331 or prompt[4] != self.him or not 0 < paid < 16):
            return False
        return self.grave_source_paid(paid)

    def grave_source_paid(self, paid):
        """The activating instance leaves first and its same-name
        copies are separate candidates for the rest of the payment."""
        end = self.cursor + paid
        if not self.cursor or paid <= 0 or end >= len(self.want):
            return False
        source, link = self.want[self.cursor - 1], self.want[end]
        group = self.want[self.cursor:end]
        active = self.public.activating or {}
        if (source[0] != "CardHappen" or not source[4] or source[1] != group[0][2]
                or source[4] != group[0][4] or link[0] != "ChainSet"
                or link[3] != len(self.public.chain) + 1 or not active.get("uid")
                or (link[1] & 1, link[2], link[4]) != (self.him, GRAVE, source[4])
                or (active.get("player"), active.get("zone"), active.get("card")) != (self.him, GRAVE, source[4])):
            return False
        grave = self.pile(self.him, GRAVE)
        start = self.e("DuelGetCardNum", self.him, OUT)
        if (paid > len(grave) or grave[-1] != active["uid"] or self.card(grave[-1]) != source[4]
                or len(set(grave)) != len(grave)
                or collections.Counter(r[4] for r in group) - collections.Counter(map(self.card, grave))):
            return False
        return all(v == "CardMove" and a == 1 << 24 and name
                   and place(b) == (self.him, GRAVE, len(grave) - 1 - i)
                   and place(c) == (self.him, OUT, start + i) and b & c & 1 << 14
                   for i, (v, a, b, c, name) in enumerate(group))

    def confirmed_source(self, paid):
        """The source was just acknowledged, with no intervening action."""
        if len(self.stack) < 2 or self.next >= len(self.asked) or self.cursor + paid >= self.asked[self.next]["end"]:
            return False
        before, current = self.stack[-2:]
        prompt = before.waiting
        uid = (self.public.activating or {}).get("uid")
        # The automatic notice is sent to dialog user zero. The upper
        # half of its argument identifies the acting player.
        return bool(uid and current.waiting == self.waiting and current.next == before.next == self.next
                    and before.cursor == current.cursor == self.cursor and 1 <= before.n <= len(before.ways)
                    and prompt == ("RunDialog", 2, 1, self.him << 16 | uid, 0)
                    and before.ways[before.n-1] == [("DuelDlgSetResult", 1)])

    def payment_members(self, cards, count, about, *, fixed=False):
        """An inclusive grave cost pays the active card automatically.
        Its list is for the remaining public exits, in their actual order."""
        if (not self.stack or not count or self.next >= len(self.asked)
                or self.cursor + count + 1 >= self.asked[self.next]["end"]):
            return None
        # In either cost list the source can leave automatically.
        # Only the other public departures correspond to list entries.
        history = getattr(self, "arrivals", None)
        if history and any(n in history.by_row for n in range(self.cursor-1,self.cursor+count+1)):
            if ((self.public.said or {}).get("text") != 86 or self.public.resolving
                    or self.waiting not in (("RunList",self.him,8,0,self.him),("RunList",self.him,9,0,self.him))
                    or not self.grave_source_paid(count+1)):
                return None
            p, source = self.him, self.public.activating["uid"]
            event = self.want[self.cursor-1]
            if (event[2] != event[4] or not event[3] >> 16
                    or event[3] >> 16 != self.public.activating.get("effect")
                    or piles.current(self,self.cursor-1) != source or piles.current(self,self.cursor) != source
                    or any(uid == source for _,uid,_ in cards)
                    or self.want[self.cursor+count+1] != ["ChainSet",p*257,GRAVE,len(self.public.chain)+1,event[4]]):
                return None
            picks = []
            for n in range(self.cursor+1,self.cursor+count+1):
                uid, name = piles.current(self,n), self.want[n][4]
                if not uid or history.by_row[n][1:] != (p,GRAVE,name):
                    return None
                matches = [i for i,card in enumerate(cards) if card[1] == uid]
                if (len(matches) != 1 or matches[0] in picks
                        or tuple(cards[matches[0]]) != (name,uid,GRAVE)):
                    return None
                picks.append(matches[0])
            return picks
        if fixed:
            if (self.public.said or {}).get("text") != 86 or not self.grave_source_paid(count+1):
                return None
        else:
            previous = self.stack[-1]
            if (previous.cursor != self.cursor or not previous.n or not previous.waiting
                    or previous.waiting[:3] != ("RunDialog", 13, 97)
                    or previous.ways[previous.n-1] != [("DuelDlgSetResult", count + 1)]
                    or not self.inclusive_payment(count + 1, previous.waiting)):
                return None
        source = self.public.activating["uid"]
        if not about or about[0] != source or any(uid == source for _, uid, _ in cards):
            return None
        grave = self.pile(self.him, GRAVE)[:-1]
        names = [self.card(u) for u in grave]
        picks = []
        for n in range(1, count + 1):
            name = self.want[self.cursor+n][4]
            if len(about) <= n or about[n] not in grave or self.card(about[n]) != name:
                return None
            uid = about[n]
            if names.count(name) > 1:
                # A promoted exit can denote any copy. The first
                # payment already took the source off the top.
                gone = self.departed_copy(self.him, GRAVE, name, names, after_source=True)
                if gone is None:
                    return None
                uid = grave[gone]
            entry = name, uid, GRAVE
            matches = [i for i, card in enumerate(cards) if tuple(card) == entry]
            if len(matches) != 1 or matches[0] in picks:
                return None
            picks.append(matches[0])
        return picks

    def paid_count(self):
        if queued.empty_cost(self):
            return 0
        def paid(row):
            return (row[0] == "CardMove" and row[1] >> 24 & 1 and
                    place(row[2])[:2] == (self.him, GRAVE) and place(row[3])[:2] == (self.him, OUT))
        group = list(itertools.takewhile(paid, self.rows()))
        # An activating card can banish itself and then N other cards.
        # Its own fixed payment is outside the numeric selection.
        if group and self.cursor:
            source = self.want[self.cursor - 1]
            if source[0] == "CardHappen" and source[1] == group[0][2] and source[4] == group[0][4]:
                # The graveyard count selector includes the activating
                # monster itself. The private deck may offer different
                # levels. The public cost and link close the whole group.
                if self.inclusive_payment(len(group)):
                    return len(group)
                return len(group) - 1
        return len(group)

    def counts(self, uid, rows, about):
        """Whether a Link Monster counts as as many Link Materials as its rating is, by how many materials the log shows and what they have to add up
        to."""
        end = next((n for n, r in enumerate(rows) if r[0] == "CardMove" and r[1] >> 16 & 255 == 3), 0)
        rate = self.e.d.DLL_CardGetLinkNum
        # Equipment that falls off a material has its own movement
        # reason (6) and contributes no Link rating.
        gone = [u for r, u in zip(rows[:end], about) if r[0] == "CardMove" and r[1] >> 16 & 255 != 6
                and place(r[2])[1] <= HAND and (place(r[2])[1] == HAND or not place(r[2])[2])]
        more = rate(rows[end][4]) - len(gone)
        if more <= 0:
            return False
        # Accumulate only attainable ratings, with one canonical set
        # of material indices per rating. Prefer fewer full ratings,
        # then the earlier material in the public movement order.
        totals = {0: ()}
        for index, u in enumerate(gone):
            extra = rate(self.card(u)) - 1 if u else 0
            if not 0 < extra <= more:
                continue
            for total in sorted(totals, reverse=True):
                target = total + extra
                if target <= more:
                    chosen = totals[total] + (index,)
                    old = totals.get(target)
                    if old is None or (len(chosen), chosen) < (len(old), old):
                        totals[target] = chosen
        if more in totals:
            return any(gone[i] == uid for i in totals[more])
        return more > 0

    def was(self, spot, n):
        """Where a card lay before the next n rows: what went out of its pile, or came in, moved it up or down."""
        p, z, i = spot
        for view, _, b, c, _ in reversed(self.rows(n)):
            if view != "CardMove":
                continue
            (p1, z1, i1), (p2, z2, i2) = place(b), place(c)
            if (p2, z2) == (p, z) and i2 < i:
                i -= 1
            if (p1, z1) == (p, z) and i1 <= i:
                i += 1
        return p, z, i

    def opposing_tribute(self, mix):
        """A hand summon to this seat's field asks permission to Tribute
        its monsters. The complete payment and summon prove the answer."""
        if (len(mix) != 2 or mix[0] != [1,337] or len(mix[1]) != 2 or mix[1][0] != 8
                or type(mix[1][1]) is not int or not 1 <= mix[1][1] <= 7
                or self.next >= len(self.asked) or not self.stack or self.public.chain
                or self.public.activating or self.public.resolving):
            return False
        count = mix[1][1]
        me,him = self.me,self.him
        end = self.cursor+count
        prev = self.stack[-1]
        if (not 0 <= self.cursor < end+3 <= self.asked[self.next]["end"] <= len(self.want)
                or prev.next != self.next or prev.cursor != self.cursor or not prev.waiting or prev.waiting[:2] != ("WaitInput",2)
                or prev.waiting[-1] != him or not 1 <= prev.n <= len(prev.ways)
                or self.e("DuelWhichTurnNow") != him or self.e("DuelGetCurrentPhase") not in (2,4)):
            return False
        move,summon,success = self.want[end:end+3]
        src,dest,mid = place(move[2]),place(move[3]),move[4]
        hand, pile = self.pile(him,HAND),self.pile(me,GRAVE)
        if (move[:2] != ["CardMove",3 << 16] or not mid or src[:2] != (him,HAND)
                or mid in EXTRA_MONSTERS or src[2] >= len(hand) or not all(hand) or len(hand) != len(set(hand))
                or set(hand).intersection(pile) or hand[src[2]] != self.uid(*src)
                or dest[0] != me or not 0 <= dest[1] < 7 or dest[2] or not move[3] >> 14 & 1
                or prev.ways[prev.n-1] != [("DuelComDoCommand",*src,2)]
                or not (uid := self.uid(*src)) or uid & 1 != him or self.card(uid) != mid
                or summon != ["RunSpSummon",move[3],0,1,mid]
                or success != ["CutinSuccess",him,0,0x4015,mid]):
            return False
        grave = len(pile)
        paid,zones = set(),set()
        for j,(view,flags,old,new,name) in enumerate(self.want[self.cursor:end]):
            p,z,i = place(old)
            if (view != "CardMove" or flags != 8 << 16 or not name or p != me or z >= 7 or i
                    or z in zones or not old & new & (1 << 14) or place(new) != (me,GRAVE,grave+j)
                    or not (member := self.uid(p,z,0)) or member in paid or member in pile or member & 1 != me
                    or not self.e("DuelGetCardFace",p,z,0) & 255 or self.card(member) != name):
                return False
            paid.add(member)
            zones.add(z)
        return dest[1] in zones or not self.e("DuelGetCardNum",me,dest[1])

    def public_transfer(self, text, rows):
        """For an optional transfer, the next public destination can
        settle the question before the opponent is asked for a name."""
        if not rows or text not in (9, 28, 57, 191, 208, 350):
            return None
        view, reason, before, after, _ = rows[0]
        if view == "DeckShuffle" and reason == self.him and text in (28, 208, 350):
            return 0  # finished looking without adding a card
        if view != "CardMove":
            return None
        frm, to = place(before), place(after)
        why = reason >> 16 & 255
        if text == 9 and why == 10 and frm[:2] == (self.him, HAND) and to[1] == GRAVE:
            return 1  # the offered discard was paid
        if text == 57 and frm[:2] == (self.him, DECK) and to[1] == GRAVE and why == 0:
            return 1
        if (text in (28, 208, 350) and to[:2] == (self.him, HAND)
                and ((frm[1] == DECK and why == 11) or (text == 208 and frm[1] in (GRAVE, EXTRA) and why == 0))):
            return 1
        if text == 191:  # activate a Field Spell
            if (len(rows) >= 3 and why == 0 and frm[:2] == (self.him, 12)
                    and to[1] == GRAVE and rows[1][0] == "CardMove"):
                # Moving the prior Field Spell out of the way is part
                # of the activation. Match the subsequent face-up move.
                _, reason, _, after, _ = rows[1]
                to, why, rows = place(after), reason >> 16 & 255, rows[1:]
            if to[:2] == (self.him, HAND):
                return 0
            if (why == 0 and to[:2] == (self.him, 12) and after >> 14 & 1
                    and len(rows) > 1 and rows[1][:2] == ["CardHappen", after]):
                return 1
        return None

    def newly_negated(self, rows):
        """A card protected from destruction can still acquire the
        public negated flag. Only use an unchanged field across the end
        of the current link, with exactly one newly affected card."""
        if (not rows or rows[0][0] != "ChainEnd" or self.next >= len(self.asked)
                or rows[0][3] != self.public.resolving):
            return None
        question = self.asked[self.next]
        events = self.want[self.cursor:question["end"]]
        if not events or any(x[0] not in ("ChainRun", "ChainStep") for x in events[1:]):
            return None
        changed = [tuple(x["at"]) for x in question["said"][0]["facts"]["field"]
                   if x["negated"] and not self.e.negated(*x["at"], self.me)]
        if len(changed) == 1:
            return (*changed[0], 0)

    def yes(self, words, rows):
        """What he said to a question of these words, by what the log says next: 1 or 0; None where that is not told by the words alone."""
        r = rows[0] if rows else ("ChainEnd", 0, 0, 0, 0)
        view, text = r[0], words[0] if words else 0
        why = r[1] >> 16 & 255 if view == "CardMove" else None
        frm, to = (place(r[2]), place(r[3])) if view == "CardMove" else (None, None)
        if text == 500 and view == "CardHappen" and not r[3] >> 16:
            # A continuous effect can grant an extra Normal Summon
            # or impose an LP cost before the actual move from hand.
            move = next((x for x in rows[1:] if x[0] != "LifeDamage"), None)
            if (move and move[0] == "CardMove" and place(move[2])[:2] == (self.him, HAND)
                    and move[1] >> 16 & 255 in ONLY[text]):
                return 1
        if text == 768 and why == 0:
            # A Synchro procedure uses monsters on the field. The
            # alternative procedure can spend cards from another pile.
            moves = list(itertools.takewhile(lambda x: x[0] == "CardMove" and not x[1] >> 16 & 255, rows))
            if (len(moves) < len(rows) and rows[len(moves)][0] == "CardMove"
                    and rows[len(moves)][1] >> 16 & 255 == 3 and place(rows[len(moves)][2])[1] == EXTRA
                    and all(place(x[2])[1] < 7 and not place(x[2])[2] for x in moves)):
                return 1
        if text == 749:
            if view == "LifeDamage" and r[1] == self.him and r[2] < 0:
                return 0
            if why == 0 and frm[1] < 7 and frm[2]:
                return 1  # detach a material
        if text in (335, 336, 338) and view == "CardHappen" and not r[3] >> 16:
            # A summon tax or a continuous effect using a material
            # can be applied immediately before the Tribute.
            move = next((x for x in rows[1:] if x[0] != "LifeDamage" and not (
                x[0] == "CardMove" and not x[1] >> 16 & 255 and place(x[2])[1] < 7 and place(x[2])[2])), None)
            if move and move[0] == "CardMove" and move[1] >> 16 & 255 == 8:
                return 1
        if text == 270 and (view in ("CardLockon", "RunDialog") or why is not None and r[1] >> 24 & 1):
            # Costs and declared options are evidence for the effect
            # even if the link is negated or has no result at resolution.
            if self.public.activating and self.public.activating["player"] == self.him:
                link = next((x for x in rows if x[0] in ("ChainSet", "ChainRun", "ChainEnd", "CardHappen")), None)
                if link and link[0] == "ChainSet" and link[1] & 1 == self.him and link[4] == self.public.activating["card"]:
                    return 1
        if text == 270 and view == "LifeDamage" and r[1] == self.him and r[2] < 0 and r[3] >> 8 == 2:
            return 1  # applying the optional effect already incurred its LP cost
        if text in ONLY:
            return int(why in ONLY[text] or text == 53 and view == "RunSpSummon")
        if text in SOME:
            return int(view != "ChainEnd")
        if text == 501:
            return int(
                sum(1 for _ in itertools.takewhile(lambda r: r[0] == "CardMove" and r[1] >> 16 & 255 == 8, rows)) == 1
            )  # by Tributing one: another way takes more
        link = list(itertools.takewhile(lambda x: x[0] != "ChainEnd", rows))  # what this link still does
        if text == 47:
            return int(
                any(
                    x[0] == "CardMove"
                    and x[1] >> 16 & 255 == 3
                    and self.him in (place(x[2])[0], place(x[3])[0])
                    or x[0] == "RunSpSummon"
                    and x[1] & 1 == self.him
                    for x in link
                )
            )  # Special Summon it?
        if text in (85, 365):
            return int(
                any(x[0] == "CardMove" and (place(x[2])[1] == GRAVE if text == 85 else place(x[2])[1] < HAND) for x in link)
            )  # one of the Graveyard, one of the field
        if text in (52, 165):
            return int(why in (11, 13) and to[1] < HAND)  # Set it, or have it in the hand
        if text == 305:
            return int(why == 11 and to[1] == HAND)
        if text == 35:
            # A group can be selected from several piles before any
            # summon is shown. Count selections at this log position.
            if why == 3:
                group = itertools.takewhile(lambda x: x[0] in ("CardMove", "RunSpSummon", "CutinSuccess"), rows)
                moves = [x for x in group if x[0] == "CardMove" and x[1] >> 16 & 255 == 3]
                selected = sum(p.why == f"RunList {self.him} 6" for p in itertools.takewhile(
                    lambda p: p.cursor == self.cursor and p.why != "mine", reversed(self.stack)))
                if selected:
                    return int(len(moves) > selected)
            return int(why == 3 and frm[1] == HAND)
        if text == 74:
            if (view == "CardLockon" and r[3] == 1 and len(rows) > 1 and rows[1][0] == "CardMove"
                    and place(rows[1][2]) == (r[1] & 1, r[2] & 255, r[2] >> 8)
                    and place(rows[1][3])[1] == OUT):
                return 1  # the highlighted card was banished
            return int(why is not None and to[1] == OUT or view == "CardLockon" and r[2] & 255 == HAND)
        if text == 353:
            if self.newly_negated(rows):
                return 1
            return int(
                any(
                    x[0] == "CardLockon" and x[3] == 1 or x[0] == "CardMove" and x[1] >> 16 & 255 == 6
                    for x in itertools.takewhile(lambda x: x[0] != "ChainEnd", rows)
                )
            )
        if text == 772 and view == "CardLockon" and r[1] & 1 == self.him and r[3] == 1 and 0 <= r[2] < 7:
            return 1  # a monster was highlighted for the optional Level change
        if text == 93:  # another one: what is aimed at the log says at once, what is only chosen once all of it is
            if view != "CardLockon":
                return 0
            if not r[3]:
                return 1
            made = sum(
                1
                for p in itertools.takewhile(lambda p: p.cursor == self.cursor and p.why != "mine", reversed(self.stack))
                if p.why.startswith(("WaitInput 8", "WaitInput 9", "RunList"))
            )
            # A group can include both a public indication and a reveal
            # from the hand. The client logs the two with different flags.
            locks = itertools.takewhile(lambda x: x[0] == view and x[3] in (1, 2) and x[1] & 1 == r[1] & 1, rows)
            return int(sum(1 for _ in locks) > made)
        if text in (33, 426):
            return int(view == "CardLockon")
        if text == 351:
            return int(view == "CardLockon" and r[2] & 255 == HAND and r[3] == 2)
        if text == 755:
            return int(view == "CardLockon" and r[2] & 255 == HAND)
        if text == 166:
            return int(view == "ManaSet")
        if text == 66:
            if view == "PhaseChange":
                if self.soon() and self.asked[self.next]["ask"][:3] == ["RunDialog", 4, 1]:
                    # We were asked again before the requested exit
                    # took effect. The opponent continued the Main Phase.
                    return 1
                # A response can make the turn player change their mind
                # about ending the Main Phase. Compare the announced phase
                # with the pending transition, not just the next row type.
                for p in reversed(self.stack):
                    if self.want[p.cursor:self.cursor] and any(
                            x[0] in ("TurnChange", "PhaseChange") for x in self.want[p.cursor:self.cursor]):
                        break
                    if p.why == "WaitInput 2 0" and p.n:
                        move = p.ways[p.n - 1]
                        if move and move[0][0] == "DuelComMovePhase":
                            return int(move[0][1] != r[2])
                        break
            return int(
                view not in ("PhaseChange", "TurnChange") or self.next < len(self.asked) and self.asked[self.next]["end"] == self.cursor
            )  # to go on with the Main Phase; if he does not I am not asked anything before the next one
        if text == 225:
            return int(view == "BattleAttack" and r[3] == 7)  # at the player
        if text == 223:
            # A negative target starts a new declaration, including
            # when the same monster attacks again after a replay.
            return int(
                view == "BattleAttack" and r[3] >= 0
                and r[1] == next((x[1] for x in reversed(self.want[: self.cursor]) if x[0] == "BattleAttack"), None)
            )  # the same monster's attack goes on
        if text == 226 and view != "CardHappen":
            return 0
        if text == 777:
            return int(view == "CardHappen")
        if text == 108 and why == 8:
            # Which player supplies the Tributes?
            return int(frm[0] != self.him)
        if text == 345:
            return int(
                any(
                    x[0] == "CardMove" and x[1] >> 16 & 255 == 8
                    for x in itertools.takewhile(lambda x: x[0] not in ("ChainSet", "ChainRun", "ChainEnd"), rows)
                )
            )
        if text in (463, 472):
            changed = {slot for slot,(x,y) in self.shown_(3 if text == 472 else 0).items() if x != y}
            if text == 463 and changed:
                changed -= observed_values.later_targets(rows)
            if changed or text == 472:
                return int(bool(changed))
            # A later effect may target a material and change its Level.
            # A different activation (e.g. a revival) alone says nothing
            # about the Levels of the monsters already on the field.
            return int(self.tuned(rows, untargeted=True) != 0)
        return None

    def tuned(self, rows, *, untargeted=False):
        """By how much a Level was changed, by what is summoned with the monsters after that: a Synchro Monster of the Levels together, an Xyz Monster
        of the Rank they have."""
        dll = self.e.d
        # Other effects may resolve before the summon. Only its own
        # materials count, including a material used from the hand.
        for n, (view, a, b, _, card) in enumerate(rows):
            if view == "TurnChange" or view == "PhaseChange" and b == 5:
                break
            if view != "CardMove" or a >> 16 & 255 != 3 or place(b)[:2] != (self.him, EXTRA) or not card:
                continue
            rank = dll.DLL_CardGetRank(card)
            if not rank and self.kind(card)[0] not in (17, 18, 19, 21, 36):
                continue
            levels, on_field = [], False
            targets = {(p & 1, z & 255) for name, p, z, flags, _ in rows[:n]
                       if name == "CardLockon" and not flags} if untargeted else set()
            for j in range(n-1,-1,-1):
                r = rows[j]
                if r[0] == "CardHappen":
                    continue
                if r[0] != "CardMove" or r[1] >> 16 & 255 or not r[4]:
                    break
                p, z, i = place(r[2])
                if z < 7 and not i:
                    here = self.card(self.uid(p, z, i)) == r[4]
                    # A later summon can use a newly arrived material,
                    # even a namesake on the same square. Its eventual
                    # Level sum is not evidence of this earlier change.
                    if not here or (p,z) in targets or not self.same_monster(rows[:j],(p,z)):
                        return 0
                    on_field = True
                    levels.append(self.e.basic(p,z,i)[9])
                elif z == HAND:
                    levels.append(dll.DLL_CardGetLevel(r[4]))
            if on_field and len(levels) >= 2:
                return max(abs(rank - v) for v in levels) if rank else abs(sum(levels) - dll.DLL_CardGetLevel(card))
        return 0

    @staticmethod
    def same_monster(rows,slot):
        """Only a continuous public stay supports a before/after comparison."""
        for view,a,b,c,_ in rows:
            if (view == "CardMove" and any(place(word) == (*slot,0) for word in (b,c))
                    or view == "CardSwap" and slot in (place(b)[:2],place(c)[:2])
                    or view == "CardFlipTurn" and place(a) == (*slot,0)
                    or view == "MonstShuffle" and (a&1) == slot[0] and b & (1<<slot[1])):
                return False
        return True

    def resolved_level(self, offered=None):
        return self.resolved_change(offered, race=False)

    def summoned_level(self, uid, rows, *, rank=False):
        """A resolving effect just summoned a monster. The level prompt
        refers to the monster while the link keeps the source's zone.
        A later Synchro group can include a new arrival, whose printed
        Level must not be attributed to another earlier occupant.
        """
        p,at = self.him,self.cursor
        if (not uid or at < 3 or not rows or rows[0][0] != "ChainEnd"
                or self.next >= len(self.asked)
                or at+len(rows) > self.asked[self.next]["end"] or self.want[at:at+len(rows)] != rows
                or self.waiting != ("RunDialog",3,1,uid,p) or getattr(self.e,"waiting",None) != self.waiting):
            return None
        link = piles.resolving_link(self.public,p)
        move,summon,success = self.want[at-3:at]
        printed,dst = move[4],move[3]
        slot = place(dst)
        if not link or not printed:
            return None
        source = self.public.chain[link[2]-1]["uid"]
        from_grave = (rank and at>=5 and link[1]==GRAVE and source and source!=uid
                      and self.card(source)==link[3] and self.uids[at-5]==source
                      and self.want[at-5:at-3]==[["ChainRun",*link],["ChainStep",257*p,GRAVE,0,link[3]]]
                      and place(move[2])[:2]==(p,HAND) and not move[2]>>14
                      and success==["CutinSuccess",p,0,132,printed])
        own = (7<=link[1]<=HAND and link[3]==printed and source==uid
               and place(move[2])[:2]==(p,link[1]) and success==["CutinSuccess",p,0,4,printed]
               and (link[1]==HAND or move[2]==(1<<14 | link[1]<<1 | p)))
        if (not (own or from_grave)
                or slot[0] != p or slot[1] >= 7 or slot[2]
                or self.uids[at-3:at] != [uid]*3
                or rows[0] != ["ChainEnd",*link] or self.e.dialog()["mix"] != [[1,463],[5,printed]]
                or move[:2] != ["CardMove",3<<16] or not dst>>14&1
                or summon != ["RunSpSummon",dst,0,0,printed]
                or self.uid(*slot) != uid or self.card(uid) != printed or not self.e("DuelGetCardFace",*slot)&255):
            return None
        total = (observed_values.material_rank(self,slot,printed,rows,allow_activation=from_grave) if rank
                 else self.public_synchro_gap(rows,slot,printed))
        if not total:
            return None
        # The public materials require a specific level, not a general
        # indication that some card changed. Verify the local operation
        # in isolation and restore the engine before answering.
        calls = [("DuelDlgSetResult",1)]
        with d.aside(self.e):
            seen = []
            d.after(self.e,calls,seen,stop_at="ChainEnd")
            close = ("ChainEnd",257*p,link[1],source<<16 | link[2])
            if ([v for v in seen if v[0]!="CardUpdate"] != [close]
                    or self.uid(*slot) != uid or self.card(uid) != printed
                    or not self.e("DuelGetCardFace",*slot)&255 or self.e.basic(*slot)[9] != total):
                return None
        return calls

    def lower_material(self,rows,k,mid):
        """A lower link can supply its own face-up source or its public
        grave target. Identify the actual instance before the move."""
        p = self.him
        if (k<2 or k+4>len(rows) or not self.public.resolving
                or not piles.resolving_link(self.public,p)
                or declared.snapshot(rows[:k+4],self.public.chain[:self.public.resolving]) is None):
            return False
        run,step,move,_,_,close = rows[k-2:k+4]
        old = place(move[2])
        if (run[0]!="ChainRun" or run[1]!=257*p or not 1<=run[3]<self.public.resolving
                or old[0]!=p or move[2]>>14!=1
                or step!=["ChainStep",run[1],run[2],0,run[4]] or close!=["ChainEnd",*run[1:]]):
            return False
        link = self.public.chain[run[3]-1]
        if (link["state"]!=0 or link["number"]!=run[3] or link["player"]!=p
                or link["zone"]!=run[2] or link["card"]!=run[4]):
            return False
        if 7 <= old[1] < HAND:
            if (old != (p,run[2],0) or run[4]!=mid or link.get("targets")!=[]
                    or not self.same_monster(rows[:k],old[:2])):
                return False
            uid = self.uid(*old)
            return (bool(uid) and uid==link.get("uid") and self.card(uid)==mid
                    and self.e("DuelGetCardFace",*old)&255 != 0)
        if old[1]!=GRAVE or any(r[0]=="CardMove" and (p,GRAVE) in (place(r[2])[:2],place(r[3])[:2])
                                for r in rows[:k]):
            return False
        uid = piles.current(self,self.cursor+k)
        return (bool(uid) and self.card(uid)==mid and self.uid(*old)==uid
                and link.get("targets")==[dict(slot=old,uid=uid)])

    def material_arrival(self, rows, k, slot, mid):
        """Verify the original summon into a previously empty cell.
        A Normal Summon publishes the monster. Its hand position can
        confirm the count but cannot establish a hidden identity."""
        p = self.him
        if k+3 > len(rows) or not self.same_monster(rows[:k]+rows[k+1:],slot[:2]):
            return False
        move,summon,success = rows[k:k+3]
        origin,cell = move[2:4]
        if not cell>>14&1 or place(cell)!=slot or move[4]!=mid:
            return False
        if move[:2] == ["CardMove",2<<16]:
            player,zone,index = place(origin)
            return ((player,zone)==(p,HAND) and not origin>>14 and slot[1]<5 and cell>>14==1
                    and index < self.e("DuelGetCardNum",p,HAND)
                    and not any(r[0]=="CardMove" and (p,HAND) in (place(r[2])[:2],place(r[3])[:2])
                                for r in rows[:k])
                    and k>0 and rows[k-1][0]=="ChainEnd" and rows[k-1][3]==1
                    and summon==["RunSummon",cell,0,0,mid]
                    and success==["CutinSuccess",p,0,0,mid])
        return (move[:2] == ["CardMove",3<<16] and summon==["RunSpSummon",cell,0,0,mid]
                and success==["CutinSuccess",p,0,4,mid]
                and (origin==p | DECK<<1 or self.lower_material(rows,k,mid)))

    def public_synchro_gap(self,rows,slot,printed):
        """Return the one required Level for this still-present source.
        Require a complete contiguous group and the actual summon, all
        before the next prompt. No hand or face-down material is inferred.
        """
        p = self.him
        for n,row in enumerate(rows):
            if row[0] in ("TurnChange","PhaseChange"):
                return None
            if row[:3] != ["CardMove",3<<16,p | EXTRA<<1]:
                continue
            product = row[4]
            if (product not in SYNCHROS or n+2 >= len(rows) or not row[3]>>14&1
                    or place(row[3])[0] != p or place(row[3])[1] >= 7 or place(row[3])[2]
                    or rows[n+1] != ["RunSpSummon",row[3],0,0,product]
                    or rows[n+2] != ["CutinSuccess",p,0,0x805,product]):
                return None
            materials = {}
            for j in range(n-1,-1,-1):
                part = rows[j]
                if part[:2] != ["CardMove",0]:
                    break
                pos,name = place(part[2]),part[4]
                if (pos[0] != p or pos[1] >= 7 or pos[2] or not part[2]>>14&1 or not name or pos in materials
                        or place(part[3])[:2] != (p,GRAVE) or not part[3]>>14&1):
                    return None
                materials[pos] = name
            if len(materials) < 2 or materials.get(slot) != printed:
                return None
            before = rows[:n-len(materials)]
            if not eligibility.material_timing(self,before):
                return None
            destination = place(row[3])
            if destination not in materials and (self.uid(*destination) or not self.same_monster(before,destination[:2])):
                return None
            if destination[1] >= 5:
                other = 1-p,11-destination[1]
                if self.uid(*other,0) or not self.same_monster(before,other):
                    return None
            size = self.e("DuelGetCardNum",p,GRAVE)
            for prior in rows[:n]:
                if prior[0] != "CardMove":
                    continue
                src,dst = place(prior[2]),place(prior[3])
                if src[:2] == (p,GRAVE):
                    if not src[2] < size:
                        return None
                    size -= 1
                if dst[:2] == (p,GRAVE):
                    if dst[2] != size or prior[3]>>14 != 1:
                        return None
                    size += 1
            if any(r[0]=="CardLockon" and not r[3] and (r[1]&1,r[2]&255,r[2]>>8) in materials for r in before):
                return None
            need = self.e.d.DLL_CardGetLevel(product)
            for where,mid in materials.items():
                u = self.uid(*where)
                if u:
                    if (self.card(u) != mid or not self.e("DuelGetCardFace",*where)&255
                            or not self.same_monster(before,where[:2])):
                        return None
                    level = self.e.basic(*where)[9]
                else:
                    arrivals = [k for k,r in enumerate(before) if r[0] == "CardMove" and place(r[3]) == where]
                    if len(arrivals) != 1 or not self.material_arrival(before,arrivals[0],where,mid):
                        return None
                    level = self.e.d.DLL_CardGetLevel(mid)
                if not 1 <= level <= 255:
                    return None
                if where != slot:
                    need -= level
            if 1 <= need <= 255 and need != self.e.basic(*slot)[9]:
                return need
            return None
        return None

    def resolved_change(self, offered=None, *, race):
        """Verify one action from the observed change at this link.

        A level transfer identifies the monster changed, even if it
        leaves before the next question. Never enumerate possible targets.
        """
        if self.next >= len(self.asked):
            return False
        q = self.asked[self.next]
        level = q.get("level_changes",{}).get(self.cursor)
        kind = q.get("race_changes",{}).get(self.cursor)
        sample = kind if race else level
        if not sample or self.cursor >= q["end"]:
            return False
        p,z,number,mid,_,after = sample
        origin = d.resolution_zone(self.want,self.cursor,p,z,number,mid)
        if (p != self.him or origin is None
                or level and kind and level[:4] != kind[:4]
                or piles.resolving_link(self.public,p) != [p*257,origin,number,mid]
                or not (uid := self.uid(p,z,0)) or self.card(uid) != mid
                or origin != z and (offered is not None or self.uids[self.cursor-3:self.cursor] != [uid]*3)
                or not self.e("DuelGetCardFace",p,z,0) & 255):
            return False
        # A single resolution can change both properties. Both must
        # match the same instance at the same two observation boundaries.
        def matches(i):
            value = self.e.basic(p,z,0)
            return ((not level or len(value) > 9 and value[9] == level[i])
                    and (not kind or len(value) > 6 and value[6] == kind[i]))

        active = self.public.chain[number-1]
        if (any(active.get(k) != v for k,v in dict(player=p,zone=origin,number=number,
                card=mid,uid=uid,state=1).items()) or not matches(-2)):
            return False
        numeric = not race and offered is None and self.waiting[:3]==("RunDialog",13,362)
        if numeric:
            # Other links can change other monsters before our next
            # question. This receipt measures only the resolving source.
            packed = self.waiting[3]
            delta = abs(level[-2]-level[-1])
            if (self.e.waiting!=self.waiting or self.waiting[-1]!=p or origin!=z
                    or self.public.locked or self.public.activating or not delta
                    or active.get("targets")!=[dict(slot=(p,z,0),uid=uid)]
                    or delta not in range(packed>>16&15,(packed>>24&255)+1,packed>>20&15 or 1)):
                return False
            calls = [("DuelDlgSetResult",delta)]
        elif offered is None:
            wording = 724 if race else 463
            if self.waiting == ("RunDialog",3,1,uid,p):
                if (self.e.waiting != self.waiting
                        or self.e.dialog()["mix"] != [[1,wording],[d.INS_CARD,mid]]):
                    return False
            elif self.waiting != ("RunDialog",3,wording,0,p):
                return False
            calls = [("DuelDlgSetResult",1)]
        else:
            # One visible source and its one original target. The two
            # different levels must be the observed before/after pair.
            source = (p,z,0)
            targets = active.get("targets", ())
            if (race or self.waiting != ("WaitInput",9,mid,0,p) or self.public.said != dict(text=392,mix=[])
                    or self.public.locked or len(targets) != 1 or len(offered) != 2 or source not in offered):
                return False
            other, = offered.keys() - {source}
            target = self.uid(*other) if other[0] == p and 0 <= other[1] < 7 and other[2] == 0 else None
            if (not target or uid == target or targets[0].get("uid") != target
                    or targets[0].get("slot") != other or not self.e("DuelGetCardFace",*other) & 255
                    or self.e.basic(*other)[9] != after):
                return False
            calls = [("DuelComDoCommand",*source,12)]
        with d.aside(self.e):
            seen = []
            try:
                ask = d.after(self.e,calls,seen)
            except ValueError:
                if not numeric:
                    raise
                # An inconclusive preview cannot eliminate legal numbers.
                return False
            if not ask or not seen or seen[-1] != ask:
                return False
            rows = [x for x in seen[:-1] if x[0] != "CardUpdate"]
            if (race and ask==("RunList",p,39,0) and self.e.waiting==(*ask,p)
                    and rows[-2:]==[("RunDialog",5,0,0),("RunDialog",0,403,p)]):
                # The engine already opened a trigger list. The two notices
                # carry no game event or answer. Check the old link only.
                rows = rows[:-2]
            elif ask[:3] != ("RunDialog",4,1):
                return False
            if (not rows or rows[0] != ("ChainEnd",p*257,origin,uid<<16 | number)
                    or self.cursor+len(rows) > q["end"]):
                return False
            for at,event in enumerate(rows[1:],self.cursor+1):
                if event[0] not in ("HandShuffle","DeckShuffle") or self.want[at] != [*event,0]:
                    return False
            if (self.uid(p,z,0) != uid or not self.e("DuelGetCardFace",p,z,0) & 255
                    or not matches(-1)):
                return False
            if (offered is not None and (self.uid(*other) != target
                    or not self.e("DuelGetCardFace",*other) & 255 or self.e.basic(*other)[9] != after)):
                return False
            return calls

    def shown_(self, k):
        """The Levels (0) or the ATK (3) of the monsters here and on the board of my next question, by their place: what a number he chose came to."""
        if self.next >= len(self.asked):
            return {}
        out = {}
        q = self.asked[self.next]
        interval = self.want[self.cursor:q["end"]]
        for x in q["said"][0]["frame"]["board"]["cards"]:
            at = x["player"], x["locate"]
            if (at[1] < 7 and not x["index"] and x["card_id"] and self.card(self.uid(*at,0)) == x["card_id"]
                    and self.same_monster(interval,at)):
                v = self.e.basic(*at, 0)
                out[at] = (v[2], x.get("atk", v[2])) if k else (v[10] or v[9], x.get("rank") or x.get("level") or v[10] or v[9])
        return out

    def soon(self):
        """Whether I am asked before the log tells anything more: he does nothing then that leaves a row."""
        real = self.asked[self.next] if self.next < len(self.asked) else None
        return real is not None and real["end"] <= self.cursor and tuple(real["ask"][:2]) != ("RunDialog", 2)

    def return_pair(self, first, second, actor):
        """A delayed effect can return two other monsters. Require the
        very same public stays from one observed resolution this turn."""
        entered = getattr(self.arrivals,"entered",{})
        when = []
        for uid in (first,second):
            stay = self.seat.stays.get(uid)
            if not stay or stay[1:] != (uid&1,OUT,self.card(uid)):
                return False
            at = entered.get(stay[0],0)-1
            if not 2 <= at < self.cursor or self.uids[at] != uid:
                return False
            v,a,b,c,mid = self.want[at]
            if (v != "CardMove" or a or mid != stay[3] or not b >> 14 & 1 or not c >> 14 & 1
                    or place(b)[0] != stay[1] or place(b)[1] >= 7 or place(b)[2]
                    or place(c)[:2] != stay[1:3]):
                return False
            when.append(at)
        i,j = sorted(when)
        if j != i+1 or j+1 >= self.cursor or any(r[0]=="TurnChange" for r in self.want[j+1:self.cursor]):
            return False
        run,step = self.want[i-2:i]
        p,z,n = run[1:4]
        return (0 < self.uids[i-2] == self.uids[j+1]
                and run == ["ChainRun",self.him*257,z,n,actor] and 0 <= z < 7 and n > 0
                and step == ["ChainStep",p,z,0,actor] and self.want[j+1] == ["ChainEnd",p,z,n,actor])

    def returning_stay(self, question, source, card, *, actor=None):
        """Resolve the pre-promotion slot from the public arrival.
        Check the full sequence that remains after the return."""
        p, at = self.him, self.cursor+2
        packet = question["said"][0]
        facts, board = packet["facts"],packet["frame"]["board"]
        counts = board.get("counts")
        if (question["end"] != at+1 or source[:2] != (p,OUT) or not counts or len(counts) != 2
                or len(counts[p]) <= OUT or facts.get("chain") != [] or facts.get("locked") != []
                or facts.get("activating") is not None or facts.get("resolving") is not None
                or not facts.get("happened") or facts["happened"][-1] !=
                   dict(turn=board["turn"],player=p,zone=d.NOWHERE,card=actor or card,effect=0)
                or self.e("DuelGetCurrentPhase") != 2):
            return None
        uid = piles.current(self,at)
        if (not uid or uid & 1 != p or self.arrivals.by_row[at][1:] != (p,OUT,card)
                or [r for r in facts.get("pile_refs",()) if self.cursor <= r[0] <= at] !=
                    [[at,self.arrivals.by_row[at][0]]]):
            return None
        order = self.pile(p,OUT)
        after = [u for u in order if u != uid]
        backs = {u for i,u in enumerate(order) if u != uid and not self.up(p,i)}
        if (uid not in order or len(order) != self.e("DuelGetCardNum",p,OUT)
                or not all(order) or len(set(order)) != len(order)
                or source[2] not in (order.index(uid),len(order)-1)
                or not piles.visible_order(self,packet,p,OUT,after,backs=backs)):
            return None
        return p,OUT,order.index(uid)

    def end_return_response(self, question, source, destination, card):
        """An automatic return can be complete before the next
        response window. Match the exact public stay and all survivors."""
        p,z,_ = destination
        at = self.cursor+2
        packet = question["said"][0]
        facts, frame = packet["facts"], packet["frame"]
        board = frame.get("board",{})
        counts = board.get("counts")
        if (p != self.him or z >= 7 or question["end"] != at+1
                or question.get("ask") != ["RunDialog",4,1,1] or facts.get("ask") != question["ask"]
                or facts.get("placing") or self.e("DuelGetCardNum",p,z)
                or not counts or len(counts)!=2 or len(counts[p])<=OUT or counts[p][z] != 1
                or [(x["index"],x["card_id"],x["face_up"] is True) for x in board.get("cards",())
                    if (x["player"],x["locate"]) == (p,z)] != [(0,card,True)]):
            return False
        return self.returning_stay(question,source,card) is not None

    def return_label(self,facts,slot,uid,card):
        """Any renamed copy must have the same public movement number
        in the placement snapshot and both arrival histories."""
        labels = [r for r in facts.get("pile_names",()) if tuple(r[:3]) == tuple(slot)]
        if not labels:
            return True
        row = labels[0]
        if (len(labels) != 1 or len(row) not in (5,6) or any(type(v) is not int for v in row)
                or row[3] != card or row[4] <= 0):
            return False
        if len(row) == 5:
            return True
        stamp = row[5]
        stay = self.seat.stays.get(uid)
        return bool(stamp > 0 and row[3] != row[4] and stay and stay[1:] == (slot[0],OUT,card)
                    and getattr(self.arrivals,"movement",{}).get(stay[0]) == stamp
                    and getattr(self.seat,"pile_entry",{}).get(uid) == stamp)

    def first_return_placement(self,event,question):
        """The opponent's delayed effect asks us to place our own
        face-up banished monster before any other return has happened."""
        p,me = self.him,self.me
        packet = question["said"][0]
        f,frame = packet["facts"],packet.get("frame",{})
        board = frame.get("board",{})
        card,ask = event[4],question.get("ask")
        if (question["end"] != self.cursor+2 or not card or event != ["CardHappen",2*d.NOWHERE+p,card,0,card]
                or not ask or ask[:2] != ["WaitInput",7] or len(ask) != 4 or ask != f.get("ask")
                or type(ask[2]) is not int or not 0 < ask[2] <= 65535 or ask[3] != -1
                or (frame.get("window"),frame.get("subtype")) != ("WaitInput",7)
                or (board.get("my_player"),board.get("turn_player"),board.get("phase")) != (me,p,5)
                or self.e("DuelGetCurrentPhase") != 2 or self.e("DuelWhichTurnNow") != p
                or board.get("turn") != self.e("DuelGetTurnNum")
                or f.get("chain") != [] or f.get("locked") != [] or f.get("activating") is not None
                or f.get("resolving") is not None or not f.get("happened")
                or f["happened"][-1] != dict(turn=board["turn"],player=p,zone=d.NOWHERE,card=card,effect=0)):
            return False
        placing = f.get("placing") or {}
        where,mid = placing.get("at"),placing.get("card")
        counts = board.get("counts")
        if (not counts or len(counts) != 2 or any(len(x) <= OUT for x in counts)
                or placing.get("seen") is not True or not mid or not isinstance(where,list) or len(where) != 3
                or any(type(x) is not int for x in where) or where[:2] != [me,OUT]
                or not 0 <= where[2] < counts[me][OUT] or not self.up(me,where[2])
                or not (uid := self.uid(*where)) or uid & 1 != me
                or not eligibility.visible_source(self,board,where,uid,mid)):
            return False
        # Use the existing public stay. A handle in the live prompt
        # and the local engine's handle need not have the same value.
        stay = self.seat.stays.get(uid)
        if not stay or stay[1:] != (me,OUT,mid) or not self.return_label(f,where,uid,mid):
            return False
        enter = self.arrivals.entered.get(stay[0],0)-1
        if not 0 <= enter < self.cursor or self.uids[enter] != uid:
            return False
        kind,why,src,dst,name = self.want[enter]
        if (kind != "CardMove" or why or place(src)[0] != me or place(src)[1] >= 7 or place(src)[2]
                or not src >> 14 & 1 or place(dst)[:2] != (me,OUT) or not dst >> 14 & 1 or name != mid):
            return False
        return self.return_zones(frame,ask)

    def return_zones(self,frame,ask):
        """Validate the local placement handle and the empty zones
        offered by this seat. Handles can differ between processes."""
        counts = frame["board"].get("counts")
        me = self.me
        if (not counts or len(counts) != 2 or len(counts[me]) < 7 or not ask or len(ask) != 4
                or ask[:2] != ["WaitInput",7] or type(ask[2]) is not int
                or not 0 < ask[2] <= 65535 or ask[3] != -1):
            return False
        offered = frame.get("choices") or []
        zones = set()
        for row in offered:
            args = row.get("args")
            if (row.get("api") != "target" or not isinstance(args,list) or len(args) != 4
                    or any(type(x) is not int for x in args) or args[0] != me or not 0 <= args[1] < 7
                    or args[1] in zones or args[2:] != [0,12] or counts[me][args[1]]
                    or self.e("DuelGetCardNum",me,args[1])):
                return False
            zones.add(args[1])
        return bool(zones)

    def end_return_placement(self, rows, question):
        """End can return the turn player's banished monster before we
        are asked where to put ours. Check both public instances and
        the empty destination before using this phase boundary."""
        if len(rows) == 1:
            return self.first_return_placement(rows[0],question)
        if len(rows) != 2:
            return False
        event, move = rows
        _, reason, old, new, card = move
        source, destination = place(old), place(new)
        discard = destination[1] == GRAVE
        actor = event[4]
        if (not card or not actor or event != ["CardHappen", 2*d.NOWHERE+self.him, actor, 0, actor]
                or move[0] != "CardMove" or reason or source[:2] != (self.him, OUT)
                or not old >> 14 & 1 or not new >> 14 & 1 or destination[0] != self.him
                or not discard and (destination[1] >= 7 or destination[2])
                or discard and destination[2] != self.e("DuelGetCardNum", self.him, GRAVE)
                or self.uid(*destination)):
            return False
        packet = question["said"][0]
        facts, frame = packet["facts"], packet.get("frame", {})
        board = frame.get("board", {})
        if (question.get("ask") != facts.get("ask")
                or (board.get("my_player"), board.get("turn_player"), board.get("phase")) != (self.me, self.him, 5)
                or board.get("turn") != self.e("DuelGetTurnNum") or self.e("DuelWhichTurnNow") != self.him):
            return False
        if (frame.get("window"),frame.get("subtype")) == ("RunDialog",4):
            return actor == card and not discard and self.end_return_response(question,source,destination,card)
        if (frame.get("window"),frame.get("subtype")) != ("WaitInput",7):
            return False
        placing = facts.get("placing") or {}
        remaining = placing.get("at")
        if (facts.get("ask", [])[:2] != ["WaitInput", 7] or facts.get("chain")
                or not placing.get("seen") or not placing.get("card")
                or not isinstance(remaining, (list, tuple)) or len(remaining) != 3
                or any(type(k) is not int for k in remaining)
                or remaining[0] not in (self.me, self.him) or remaining[1] != OUT or remaining[2] < 0):
            return False
        # A monster changing control can be placed by us from the
        # same banished pile. Undo only the proved removal from it.
        p, _, i = remaining
        at = self.cursor + 2
        tracked = (at in getattr(getattr(self,"arrivals",None),"by_row",{})
                   or any(pos == at for pos,_ in facts.get("pile_refs",())))
        if actor != card and (not tracked or discard or p != self.me
                              or not self.return_zones(frame,question.get("ask"))):
            return False
        if tracked:
            source = self.returning_stay(question,source,card,actor=actor)
            if source is None:
                return False
        elif discard:
            # The move promotes the departing card to the end of the
            # banished pile first. Resolve its former place from the
            # complete, still-public sequence of survivors.
            amount = self.e("DuelGetCardNum", self.him, OUT)
            if source[2] != amount-1 or not amount or not all(self.up(self.him, j) for j in range(amount)):
                return False
            names = [self.card(self.uid(self.him, OUT, j)) for j in range(amount)]
            if names.count(card) != 1 or not all(names):
                return False
            source = self.him, OUT, names.index(card)
            visible = [x for x in board.get("cards", ()) if (x["player"], x["locate"]) == (self.him, OUT)]
            if (not all(x["face_up"] for x in visible)
                    or sorted((x["index"], x["card_id"]) for x in visible)
                    != list(enumerate(names[:source[2]] + names[source[2]+1:]))):
                return False
        original = p, OUT, i + int(p == source[0] and i >= source[2])
        for slot, code in ((source, card), (original, placing["card"])):
            uid = self.uid(*slot)
            if not uid or not self.up(slot[0], slot[2]) or self.card(uid) != code:
                return False
        if tracked:
            # Only the addressed face-up card is relevant. Other cards
            # banished face-down are not required to have public names.
            uid = self.uid(*original)
            if (original == source or uid == self.uid(*source)
                    or not self.return_label(facts,remaining,uid,placing["card"])):
                return False
            if actor != card and not self.return_pair(self.uid(*source),uid,actor):
                return False
        cards, counts = board.get("cards", ()), board.get("counts")
        if counts is not None:
            if (not isinstance(counts, (list, tuple)) or len(counts) != 2
                    or any(not isinstance(row, (list, tuple)) or len(row) <= OUT for row in counts)
                    or counts[self.him][destination[1]] != destination[2]+1
                    or counts[self.him][OUT] != self.e("DuelGetCardNum", self.him, OUT) - 1
                    or counts[self.me][OUT] != self.e("DuelGetCardNum", self.me, OUT)
                    or i >= counts[p][OUT]):
                return False
        for slot, code in ((destination, card), (tuple(remaining), placing["card"])):
            here = [x for x in cards if (x["player"], x["locate"], x["index"]) == slot]
            if len(here) != 1 or not here[0]["face_up"] or here[0]["card_id"] != code:
                return False
        return True

    def end_discard(self, rows, question):
        """A public hand-limit discard is not an intervening effect.
        Require the complete, ordered grave append before our draw."""
        if (len(rows) < 3 or rows[-2:] != [["TurnChange", self.me, 0, 0, 0], ["PhaseChange", self.me, 0, 0, 0]]
                or any(v != "CardMove" or a != 10 << 16 for v,a,*_ in rows[:-2])):
            return False
        q = question["said"][0]
        frame = q.get("frame", {})
        board = frame.get("board", {})
        if (question.get("ask", [])[:2] != ["WaitInput", 1] or q["facts"].get("ask") != question["ask"]
                or (frame.get("window"), frame.get("subtype")) != ("WaitInput", 1) or q["facts"].get("chain")
                or (board.get("my_player"), board.get("turn_player"), board.get("phase")) != (self.me, self.me, 0)
                or board.get("turn") != self.e("DuelGetTurnNum")+1 or self.e("DuelWhichTurnNow") != self.him):
            return False
        p = self.him
        counts = board.get("counts", [])
        hand = self.e("DuelGetCardNum", p, HAND)
        grave = self.e("DuelGetCardNum", p, GRAVE)
        number = len(rows)-2
        if (len(counts) != 2 or len(counts[p]) <= GRAVE or counts[p][HAND] != hand-number
                or counts[p][GRAVE] != grave+number):
            return False
        visible = [v for v in board["cards"] if v["player"] == p and v["locate"] == GRAVE]
        names = {v["index"]: v["card_id"] for v in visible if v["face_up"]}
        if len(visible) != len(names) or set(names) != set(range(grave+number)):
            return False
        if any(names[k] != self.card(self.uid(p, GRAVE, k)) for k in range(grave)):
            return False
        slots = list(range(hand))
        for k, (_, _, old, new, card) in enumerate(rows[:-2]):
            if (not card or place(old)[:2] != (p,HAND) or place(old)[2] >= hand-k
                    or place(new) != (p,GRAVE,grave+k) or not new >> 14 & 1 or names[grave+k] != card):
                return False
            # Resolve later indices in the hand after preceding removals.
            # A placeholder's simulated name is not evidence.
            original = slots.pop(place(old)[2])
            uid = self.uid(p, HAND, original)
            if (not uid or self.real(uid) not in (0, card) or self.shown.get(uid, card) != card
                    or bool(self.e("DuelGetHandCardOpen", p, original) & 255) != bool(old>>14 & 1)
                    or self.e("DuelGetHandCardOpen", p, original) & 255 and self.card(uid) != card):
                return False
        return True

    def end_phase_chain(self, rows, question):
        """An existing face-up card can trigger before the first prompt
        in End. Follow a single public link across that gap. A draw and
        a set can finish before the other seat first gets control."""
        if len(rows) < 2 or rows[0][0] != "CardHappen" or rows[1][0] != "ChainSet":
            return False
        p, zone, i = source = place(rows[0][1])
        card, effect = rows[0][4], rows[0][3] >> 16
        if (p != self.him or zone >= HAND or i or not card or not effect
                or rows[0] != ["CardHappen", 0x4000 | 2*zone | p, card, effect << 16, card]
                or rows[1] != ["ChainSet", 257*p, zone, 1, card]):
            return False
        packet = question["said"][0]
        frame, facts = packet.get("frame", {}), packet["facts"]
        board, ask = frame.get("board", {}), question.get("ask")
        if (not ask or facts.get("ask") != ask or (frame.get("window"),frame.get("subtype")) != tuple(ask[:2])
                or board.get("my_player") != self.me or self.e("DuelWhichTurnNow") != p
                or self.e("DuelGetCurrentPhase") != 2):
            return False
        counts = board.get("counts", [])
        if len(counts) != 2 or len(counts[p]) <= DECK:
            return False
        def matches(z, name, up):
            states = [(c["index"],c["card_id"],c["face_up"]) for c in board.get("cards", [])
                      if (c["player"],c["locate"]) == (p,z)]
            return states == [(0,name,up)]
        uid = self.uid(*source)
        if (not uid or self.card(uid) != card or not self.e("DuelGetCardFace",*source) & 255
                or not counts[p][zone] or counts[p][zone] != self.e("DuelGetCardNum",p,zone)
                or not matches(zone,card,True)):
            return False
        when = board.get("turn"), board.get("turn_player"), board.get("phase")
        turn, chain = self.e("DuelGetTurnNum"), facts.get("chain")
        if len(rows) == 2:
            return bool(when == (turn,p,5) and ask[:3] == ["RunDialog",4,1] and chain and len(chain)==1
                        and all(chain[0].get(k)==v for k,v in dict(player=p,zone=zone,number=1,
                                card=card,effect=effect,state=0,now=list(source)).items()))
        if (ask[:2] != ["WaitInput",1] or when != (turn+1,self.me,0) or chain != []
                or rows[2:4] != [["ChainRun",257*p,zone,1,card],["ChainStep",257*p,zone,0,card]]
                or rows[-3:] != [["ChainEnd",257*p,zone,1,card],["TurnChange",self.me,0,0,0],
                                 ["PhaseChange",self.me,0,0,0]]):
            return False
        # The public counts and positions prove where the unnamed cards
        # went. Do not assign an identity to any of them.
        hand, deck = (self.e("DuelGetCardNum",p,z) for z in (HAND,DECK))
        occupied = set()
        it = iter(rows[4:-3])
        for event in it:
            if event == ["CardMove",9<<16,2*DECK+p,2*HAND+p+64*hand,0]:
                hand, deck = hand+1, deck-1
                continue
            if event[0] != "CardLockon" or event[1] != p or event[3:] != [1,0]:
                return False
            b,slot = event[2]&255,event[2]>>8
            moved, placed = next(it,None), next(it,None)
            if (b != HAND or not 0 <= slot < hand or not placed or placed[0] != "CardSet"
                    or placed[1] != p or not 7 <= placed[2] < 12 or placed[3:] != [0,0]
                    or placed[2] in occupied or self.e("DuelGetCardNum",p,placed[2]) or counts[p][placed[2]] != 1
                    or not matches(placed[2],0,False)
                    or moved != ["CardMove",5<<16,2*HAND+p+64*slot,2*placed[2]+p,0]):
                return False
            occupied.add(placed[2])
            hand -= 1
        return deck >= 0 and counts[p][HAND] == hand and counts[p][DECK] == deck

    def skip_survives_end(self, card):
        """Prove that simply ending would keep this skip. Observe an
        isolated no-action End Phase through the next draw prompt."""
        e,p = self.e,self.him
        if (self.waiting != ("WaitInput",2,0,2,p) or e.waiting != self.waiting
                or not e("DuelComGetMovablePhase") & (1<<5)):
            return False
        with d.aside(e):
            seen = []
            try:
                ask = d.after(e,[("DuelComMovePhase",5)],seen)
                for side in (self.me,p,self.me):
                    if ask is None or ask[:3]!=("RunDialog",4,1) or e.waiting!=(*ask,side):
                        return False
                    ask = d.after(e,[("DuelDlgSetResult",0)],seen)
            except ValueError:
                return False
            events = [r for r in seen if r[0] not in
                      ("RunDialog","WaitInput","CutinTurnEnd","CardUpdate","WaitFrame")]
            return (ask==("WaitInput",1,0,-1) and e.waiting==(*ask,self.me)
                    and events==[("PhaseChange",p,5,0),("TurnChange",self.me,0,0),
                                 ("PhaseChange",self.me,0,0)]
                    and [r[1] for r in d.player_effects(e) if r[0]==p and r[2]==0x400]==[card])

    def renewed_battle_skip(self, rows, question, before, after):
        """An old skip was consumed before a fresh End Phase activation.
        Require a different, publicly identified source and its full link."""
        p = self.him
        if (len(before)!=1 or sum(before.values())!=1 or len(after)!=1 or sum(after.values())!=1
                or not all(after) or before.keys() & after.keys() or len(rows)<10
                or rows[0][0]!="CardMove" or rows[0][1]!=4<<16):
            return False
        card, = after
        hand,spot = rows[0][2:4]
        _,z,_ = place(spot)
        if (not 7<=z<12 or spot!=1<<14 | z<<1 | p or rows[0][4]!=card
                or place(hand)[:2]!=(p,HAND) or hand>>14
                or rows[1]!=["CardHappen",spot,card,rows[1][3],card]
                or not rows[1][3]>>16 or rows[1][3]&65535):
            return False
        start = 2
        if rows[start]==["RunDialog",p,4,card,0]:
            start += 1
        if (rows[start:start+3] != [["ChainSet",257*p,z,1,card],["ChainRun",257*p,z,1,card],
                                    ["ChainStep",257*p,z,0,card]]
                or rows[-2:] != [["TurnChange",self.me,0,0,0],["PhaseChange",self.me,0,0,0]]):
            return False
        body = rows[start+3:-2]
        end = ["ChainEnd",257*p,z,1,card]
        if end not in body:
            return False
        close = body.index(end)
        # Only the activating player's own deck can add to their hand.
        # A banish must come from its owner's deck and append to that pile.
        counts = {(side,loc): self.e("DuelGetCardNum",side,loc)
                  for side in (p,self.me) for loc in (HAND,DECK,OUT,GRAVE)}
        if place(hand)[2]>=counts[p,HAND]:
            return False
        uid = self.uid(*place(hand))
        if not uid or self.real(uid)!=card:
            return False
        counts[p,HAND] -= 1
        counts[p,GRAVE] += 1
        for view,flags,old,new,_ in body[:close]:
            if view=="CardMove":
                side,loc,i = place(new)
                if (old!=side | DECK<<1 or loc not in (HAND,OUT) or flags>>24
                        or loc==HAND and side!=p or i!=counts[side,loc] or not counts[side,DECK]):
                    return False
                counts[side,DECK] -= 1
                counts[side,loc] += 1
            elif view not in ("CardLockon","DeckShuffle"):
                return False
        tail = body[close+1:]
        if tail[:1]==[["HandShuffle",p,0,0,0]]:
            tail = tail[1:]
        if len(tail)!=1:
            return False
        packet = question["said"][0]
        facts,frame = packet["facts"],packet.get("frame",{})
        board = frame.get("board",{})
        base = facts.get("log_at")
        ask = question.get("ask")
        if ((frame.get("window"),frame.get("subtype")) != ("WaitInput",1)
                or type(base) is not int or not 0<=base<=self.cursor or facts.get("log")!=self.want[base:question["end"]]
                or not ask or ask[:2]!=["WaitInput",1] or facts.get("ask")!=ask
                or facts.get("chain")!=[] or facts.get("resolving") or facts.get("activating")
                or board.get("my_player")!=self.me or board.get("turn_player")!=self.me
                or board.get("turn")!=self.e("DuelGetTurnNum")+1 or board.get("phase")!=0
                or self.e("DuelWhichTurnNow")!=p or self.e("DuelGetCurrentPhase")!=2
                or self.e("DuelGetCardNum",p,z) or board["counts"][p][z]
                or any(board["counts"][side][loc]!=n for (side,loc),n in counts.items())):
            return False
        top = board["counts"][p][GRAVE]-1
        return (top>=0 and tail[0]==["CardMove",12<<16,spot,1<<14 | top<<6 | GRAVE<<1 | p,card]
                and [(c["card_id"],c["face_up"]) for c in board["cards"]
                     if (c["player"],c["locate"],c["index"])==(p,GRAVE,top)]==[(card,True)]
                and self.skip_survives_end(next(iter(before))))

    def battle_skipped(self):
        """A requested Battle Phase can be consumed without a phase row.
        Only an expired skip recorded on the turn player distinguishes
        that transition from choosing End directly."""
        if self.cursor >= len(self.want) or self.want[self.cursor][:3] != ["PhaseChange", self.him, 5]:
            return False
        k = self.next
        while k < len(self.asked) and self.asked[k]["end"] == self.cursor:
            k += 1
        if k >= len(self.asked):
            return False
        question = self.asked[k]
        if not self.cursor < question["end"] <= len(self.want) or not question["said"]:
            return False
        rows = self.want[self.cursor + 1:question["end"]]
        packet = question["said"][0]
        after = packet["facts"].get("players")
        if after is None:
            return False

        def skips(effects):
            # Attached effect kind 0x400 belongs to the player who
            # must skip Battle. The source distinguishes stacked effects.
            return collections.Counter(x[1] for x in effects if x[0] == self.him and x[2] == 0x400)

        before = skips(d.player_effects(self.e))
        remaining = skips(after)
        if not before or not all(before):
            return False
        if not (remaining < before):
            if not self.renewed_battle_skip(rows,question,before,remaining):
                return False
        elif ([r[:3] for r in rows] not in ([], [["TurnChange", self.me, 0]],
                                          [["TurnChange", self.me, 0], ["PhaseChange", self.me, 0]])
                and not self.end_return_placement(rows, question) and not self.end_discard(rows, question)
                and not self.end_phase_chain(rows, question)):
            return False
        # A restored simulation can have a stale attachment. Every
        # observed prompt at this boundary must agree on the source(s).
        while k and self.asked[k-1]["end"] == self.cursor:
            k -= 1
            for packet in self.asked[k]["said"]:
                visible = packet["facts"].get("players")
                if visible is None or skips(visible) != before:
                    return False
        return True

    def paid_flip_timing(self,at):
        """A face-up monster's continuous tax can be announced between a
        trap's flip and its activation. Both public steps must agree."""
        if (self.next>=len(self.asked) or at<0 or not at+6<=self.asked[self.next]["end"]<=len(self.want)
                or self.next and self.asked[self.next-1]["end"]>at
                or self.public.chain or self.public.resolving):
            return None
        flip,mark,charge,paid,action = self.want[at:at+5]
        timing = self.battle_steps.get(at+1)
        if (flip[0]!="CardFlipTurn" or timing is None or timing!=self.battle_steps.get(at+4)):
            return None
        p,z,i = place(flip[1])
        owner,zone,index = place(mark[1])
        uid = self.uid(owner,zone,0) if owner==self.me and zone<7 else 0
        if (p!=self.him or not 7<=z<=11 or i or not flip[4] or flip[1]>>14!=1 or flip[2:4]!=[1,0]
                or not (trap:=self.uid(p,z,0)) or trap==uid or self.card(trap)!=flip[4]
                or self.e("DuelGetCardFace",p,z,0)&255
                or not uid or index or mark!=["CardHappen",owner | zone<<1,mark[4],0,mark[4]]
                or not mark[4] or not self.e("DuelGetCardFace",owner,zone,0)&255 or self.card(uid)!=mark[4]
                or charge[:2]!=["LifeDamage",p] or charge[2]>=0 or charge[3:]!=[513,0]
                or self.e("DuelGetLP",p)<=-charge[2] or paid!=["LifeDamage",p,charge[2],512,0]
                or action[1]!=flip[1] or action[2]!=flip[4] or action[4]!=flip[4]
                or not self.visible_activation(at+4,1,same_zone=True)):
            return None
        return timing

    def later_battle_window(self, at):
        """An effect used in the Damage or End Step may already be
        legal at attack declaration. The Battle Step can recur."""
        target = self.battle_steps.get(self.activation_at(at))
        if (not target and at<len(self.want) and self.want[at][0]=="CardFlipTurn"
                and at+1 in self.battle_steps):
            target = self.paid_flip_timing(at)
        if not target:
            return False
        now = d.battle_step(self.e)
        return bool(now and (now < target or now[0] == 3 and target[0] == 2))

    def start_step_response(self):
        """There can be two response menus in the same Start Step.
        Observe the command mask in isolation. Opening the earlier
        menu must not commit an input or advance the live engine."""
        p,at,e = self.him,self.cursor,self.e
        act = self.want[at]
        slot = place(act[1])
        if (self.waiting!=("RunDialog",4,1,1,p) or act[0]!="CardHappen" or slot[0]!=p
                or slot[1]>=7 or slot[2] or act[1]>>14!=1 or not act[4] or not act[3]>>16
                or e.waiting is not self.waiting or not self.visible_activation(at,1,same_zone=True)
                or not (uid:=self.uid(*slot)) or self.card(uid)!=act[4] or not e("DuelGetCardFace",*slot)&255):
            return True
        with d.aside(e):
            seen = []
            prompt = d.after(e,[("DuelDlgSetResult",1)],seen)
            if (prompt!=("WaitInput",4,0,2) or e.waiting!=(*prompt,p)
                    or seen!=[("RunDialog",0,275,3),prompt] or d.battle_step(e)!=(1,0)
                    or self.uid(*slot)!=uid or self.card(uid)!=act[4] or not e("DuelGetCardFace",*slot)&255):
                return True
            return bool(e("DuelComGetCommandMask",*slot)&(1<<3))

    def end_step_announced(self):
        """After a chain, the visible prompt asking us to respond in
        the End Step means the turn player declined to resume battle.
        No phase change is logged between these two questions."""
        if self.next >= len(self.asked) or d.battle_step(self.e) != (2, 0):
            return False
        question = self.asked[self.next]
        if question["end"] != self.cursor or question["ask"][:3] != ["RunDialog", 4, 1]:
            return False
        asked = question["said"][0]["facts"].get("asking") or {}
        return [1, 68] in asked.get("mix", ())

    def discarded_source(self, rows, frm, cid, n):
        """A monster summoned from the grave can have been discarded
        as part of its own summoning procedure. Its command was in hand."""
        if (not n or not cid or frm[:2] != (self.him, GRAVE)
                or self.next >= len(self.asked) or self.cursor+n >= self.asked[self.next]["end"]):
            return None
        first = self.e("DuelGetCardNum", self.him, GRAVE)
        at = frm[2] - first
        if (not 0 <= at < n or rows[at][4] != cid
                or any(view != "CardMove" or reason != 10 << 16 or not name
                       or place(src)[:2] != (self.him, HAND) or place(dest) != (self.him, GRAVE, first+k)
                       for k, (view, reason, src, dest, name) in enumerate(rows[:n]))):
            return None
        origin = self.was(place(rows[at][2]), at)
        if self.card(self.uid(*origin)) != cid or not self.e("DuelComGetCommandMask", *origin) & (1 << 2):
            return None
        # An older copy can move to the top of the grave immediately
        # before being summoned. Do not displace its legal command.
        if any(self.card(self.uid(self.him, GRAVE, i)) == cid
               and self.e("DuelComGetCommandMask", self.him, GRAVE, i+1) & (1 << 2) for i in range(first)):
            return None
        return origin

    def set_link(self, effect, end):
        """Only the next uninterrupted link can confirm this flip."""
        current = self.public.chain
        if (self.public.resolving or [item["number"] for item in current] != list(range(1, len(current)+1))
                or any(item["state"] != 0 for item in current)):
            return False
        _, spot, _, _, name = self.want[effect]
        p, z, _ = place(spot)
        for row in self.want[effect+1:end]:
            if row[0] == "ChainSet":
                return row == ["ChainSet", p*257, z, len(current)+1, name]
            if row[0] not in ("LifeDamage", "CardMove", "CardFlipTurn", "CardLockon", "RunDialog"):
                return False
        return False

    def permitted_flip(self, at, *, flipped=False):
        """One or more face-up cards permit a set card to activate.
        Each permission is announced, but only the flip opens a link."""
        if self.next >= len(self.asked) or at < 0 or self.public.resolving:
            return None
        end = self.asked[self.next]["end"]
        if at+4 > end or end > len(self.want):
            return None
        pos, sources = at, set()
        while pos < end and self.want[pos][0] == "CardHappen":
            giver = self.want[pos]
            player, zone, index = source = place(giver[1])
            if (player != self.him or zone >= HAND or index or giver[1] != player | zone << 1
                    or not giver[4] or giver[2:] != [giver[4], 0, giver[4]]):
                return None
            uid = self.uid(*source)
            if (not uid or uid in sources or self.card(uid) != giver[4]
                    or not self.e("DuelGetCardFace", *source) & 255):
                return None
            sources.add(uid)
            pos += 1
        if not sources or pos+3 > end:
            return None
        flip, effect = self.want[pos:pos+2]
        p, z, i = slot = place(flip[1])
        if (p != self.him or not 7 <= z < HAND or i or not flip[4]
                or flip != ["CardFlipTurn", 1 << 14 | z << 1 | p, 1, 0, flip[4]]
                or effect[:3] != ["CardHappen", flip[1], flip[4]] or effect[4] != flip[4]
                or not self.set_link(pos+1, end)):
            return None
        target = self.uid(*slot)
        if (not target or target in sources or flipped and self.cursor != pos+1
                or bool(self.e("DuelGetCardFace", *slot) & 255) != flipped
                or flip[4] in self.excluded.get((pos, target), ())
                or self.card(target) != flip[4] and (flipped or not self.free(target))):
            return None
        return slot, (3,), flip[4], pos-at

    def own_activation_cost(self, mix, uid):
        """Using the set card's own permission reveals a separate set
        card as cost. A public grant in its place declines that prompt."""
        if (not uid or len(mix) != 2 or mix[0] != [1, 738] or mix[1] != [5, self.card(uid)]
                or self.next >= len(self.asked)):
            return None
        if grant := self.permitted_flip(self.cursor):
            return 0 if self.uid(*grant[0]) == uid else None
        end = self.asked[self.next]["end"]
        if self.cursor+6 > end or end > len(self.want):
            return None
        flip, effect, reveal, lock, close = self.want[self.cursor:self.cursor+5]
        p, z, i = source = place(flip[1])
        other = place(reveal[1])
        card = self.card(uid)
        if (p != self.him or not 7 <= z < HAND or i or flip != ["CardFlipTurn", flip[1], 1, 0, card]
                or not flip[1] >> 14 & 1 or not card or self.uid(*source) != uid
                or effect[:3] != ["CardHappen", flip[1], card] or effect[4] != card
                or reveal[0] != "CardFlipTurn" or reveal[2:4] != [1, 4] or not reveal[1] >> 14 & 1 or not reveal[4]
                or other[0] != p or not 7 <= other[1] < HAND or other[2] or other == source
                or lock != ["CardLockon", p, other[1], 2, reveal[4]]
                or close != ["CardFlipTurn", 2*other[1]+p, 0, 4, 0]
                or not effect[3] >> 16 or not self.set_link(self.cursor+1, end)):
            return None
        peer = self.uid(*other)
        if (not peer or peer == uid or self.e("DuelGetCardFace", *source) & 255 or self.e("DuelGetCardFace", *other) & 255
                or card in self.excluded.get((self.cursor, uid), ())
                or reveal[4] in self.excluded.get((self.cursor+2, peer), ())
                or self.card(peer) != reveal[4] and not self.free(peer)):
            return None
        return 1

    def deed(self, free):
        """What he does next by the log, if that is an act of his own: (the place of its card, the commands it may be, the card, the rows before it),
        or None. free: in a phase of his where he does what he likes, not in answer to something."""
        him, rows, was = self.him, self.rows(), self.was
        if free and rows and rows[0][0] == "LifeDamage":
            return payments.hand_summon(self)
        if rows and rows[0][0] == "CardHappen" and not rows[0][3] and (grant := self.permitted_flip(self.cursor)):
            return grant
        paid = False
        for n, (view, a, b, c, cid) in enumerate(rows):
            spot = place(a)
            if view == "CardHappen":
                if (not a >> 14 & 1 and not c >> 16 and n + 1 < len(rows)
                        and rows[n + 1][0] == "BattleRun"):
                    return None  # a replacement at damage calculation, not an activation
                if not a >> 14 & 1 and not c >> 16 and (
                    free or n + 1 < len(rows) and (
                        rows[n + 1][0] == "LifeDamage" and rows[n + 1][3] >> 8
                        or spot[1] == d.NOWHERE and not cid and rows[n + 1][0] == "CardFlipTurn"
                    )
                ):
                    continue  # an effect that applies to the summon that follows
                return (spot, (3,), cid, n) if spot[0] == him else None
            if view == "LifeDamage" and n and a == him and c >> 8 and rows[n - 1][0] in ("CardHappen", "LifeDamage"):
                # Both the declaration and application of a continuous
                # cost precede the command that incurred it. The source
                # can be controlled by either player.
                continue
            if view == "RunSummon" and free and c == 2 and spot[0] == him:
                return spot, (4,), cid, n  # summoned again in its own zone
            if view == "CardFlipTurn" and spot[0] == him:
                if free and c == 4:
                    continue  # a face-down material is revealed before it is returned
                if b == 1 and c == 0:
                    return spot, (3,), cid, n
                if free and b == 0 and c in (2, 3):
                    return spot, (5,) if c == 3 else (9, 10), cid, n
                return None
            if view == "BattleAttack":
                return ((him, a >> 8, 0), (0,), 0, n) if free and a & 1 == him else None
            if free and (view == "CardLockon" and c in (1, 2) or view in ("DeckShuffle", "HandShuffle")):
                continue  # what is paid for a summon is shown before
            if view != "CardMove":
                return None
            why, frm, to = a >> 16 & 255, place(b), place(c)
            if frm[0] == him and frm[1] == HAND and why == 4:
                return was(frm, n), (8, 3) if to[1] in d.SCALES and cid and not self.back_row(self.first(cid)) else (3,), cid, n
            if free and frm[0] == him and frm[1] != DECK:
                if frm[1] == HAND and why == 2:
                    return was(frm, n), (4,), cid, n
                if frm[1] == HAND and why == 5:
                    return was(frm, n), (6,) if to[1] < 7 else (7,), cid, n
                if why == 3 and to[1] < 7:
                    if source := self.discarded_source(rows, frm, cid, n):
                        return source, (2,), cid, n
                    return was(frm, n) if frm[1] in (HAND, EXTRA) else frm, (2,), cid, n
            paid = paid or why in (0, 1, 8) and (frm[1] < 7 or frm[1] == 12)
            if why not in (0, 1, 8, 10) and not (paid and why == 6):
                return None  # materials, tributes, costs and a Field Spell replaced go before; with a monster what it was equipped with
        return None

    def return_command(self):
        """An expiring control change asks the owner for a zone before
        the move is logged. Match the phase list's affected UID to the
        occupied slot in that public placement prompt.
        """
        if self.next >= len(self.asked):
            return None
        question = self.asked[self.next]
        if question["end"] != self.cursor or question["ask"][:2] != ["WaitInput", 7]:
            return None
        shown = question["said"][0]["facts"].get("placing") or {}
        at = shown.get("at")
        if not at or at[0] != self.him or not 0 <= at[1] < 7 or at[2]:
            return None
        uid = self.uid(*at)
        if not uid or shown.get("card") != self.card(uid):
            return None
        matches = [k for k, item in enumerate(self.e.list()["items"]) if item[4] >> 16 & 7 == 4 and item[5] == uid]
        if len(matches) == 1:
            return [("DuelComDoCommand", self.him, d.NOWHERE, matches[0], 3)]
        return None

    def maintenance_source(self, rows):
        """Recognize a public continuous LP payment and its source."""
        if len(rows) < 3 or rows[0][0] != "CardHappen" or rows[0][3] >> 16 or rows[0][1] >> 14 & 1:
            return None
        _, spot, _, _, name = rows[0]
        player, zone, index = place(spot)
        if (not name or player != self.him or zone >= HAND or index
                or rows[1][:2] != ["LifeDamage", player] or rows[1][2] >= 0 or rows[1][3] != 513
                or rows[2][:4] != ["LifeDamage", player, rows[1][2], 512]
                or self.e("DuelGetCurrentPhase") not in (1, 5)):
            return None
        return player, zone, name

    def maintenance(self, rows):
        """A later activation can be available in this window as well."""
        source = self.maintenance_source(rows)
        if not source:
            return None
        player, zone, name = source
        uid = self.uid(player, zone, 0)
        matches = [i for i, x in enumerate(self.items()) if x[4] >> 16 & 7 == 2
                   and x[0] == name and x[1] == uid and x[2] == zone]
        if uid and len(matches) == 1:
            return [("DuelComDoCommand", player, d.NOWHERE, matches[0], 3)]

    def paid_maintenance(self, uid, mix):
        """The source announcement can precede an automatic response.
        Require the public debit pair from this exact face-up instance."""
        at,p = self.cursor,self.him
        if (not uid or self.waiting != ("RunDialog",3,1,uid,p) or self.e.waiting != self.waiting
                or self.public.chain or self.next >= len(self.asked) or not 0 < at <= len(self.uids)
                or self.uids[at-1] != uid or not at+2 <= self.asked[self.next]["end"] <= len(self.want)):
            return False
        events = self.want[at-1:at+2]
        source = self.maintenance_source(events)
        if not source:
            return False
        _,z,mid = source
        amount = -events[1][2]
        return (events[0] == ["CardHappen",p | z<<1,mid,0,mid]
                and not events[1][4] and not events[2][4]
                and mix == [[1,232],[8,amount],[d.INS_CARD,mid]]
                and self.uid(p,z,0) == uid and self.card(uid) == mid
                and bool(self.e("DuelGetCardFace",p,z,0)&255)
                and self.e("DuelGetLP",p) > amount)

    def owed(self):
        """The calls for what the time itself offers him: what an effect has left to be done in the phase need not leave a row before I am asked."""
        if self.waiting[0] != "WaitInput" or self.waiting[1] not in (4, 5):
            return []
        if command := self.return_command():
            return [command]
        u = next((self.whose(self.cursor + n) for n, r in enumerate(self.rows(6)) if r[0] == "CardMove"), 0)  # what comes of it says which one
        return [
            [("DuelComDoCommand", self.him, d.NOWHERE, k, 3)]
            for k, x in sorted(enumerate(self.e.list()["items"]), key=lambda x: not (u and u in (x[1][1], x[1][5])))
        ]

    def pass_advances_link(self, event):
        """Use an isolated pass only to rule out an immediate public
        contradiction. A different prompt leaves the decision open."""
        with d.aside(self.e):
            seen = []
            try:
                ask = d.after(self.e,[("DuelDlgSetResult",0)],seen,stop_at=event[0])
            except ValueError:
                return False
            return ask is None and [r for r in seen if r[0] not in ("CardUpdate","WaitFrame")]==[event]

    def disclosed_continuation(self, act):
        """An extra visible link followed by our response rules out a pass.
        The first preview can lack an offer when a private cost is unknown.
        """
        p,at,chain = self.him,self.cursor,self.public.chain
        if (not chain or self.waiting!=("RunDialog",4,1,2,p)
                or getattr(self.e,"waiting",None)!=self.waiting
                or self.public.activating or self.public.resolving or self.public.locked
                or not (proof:=declared.current_interval(self))):
            return False
        facts,end = proof
        if (end!=at+2 or facts.get("ask")!=["RunDialog",4,1,3]
                or facts.get("log_at")!=at or chain[-1].get("player")!=p
                or not chain[-1].get("uid")):
            return False
        action,link = self.want[at:end]
        source,_,mid,_ = act
        _,z,_ = source
        effect = action[3]>>16
        if (not mid or not effect or act!=(source,(3,),mid,0) or source!=(p,z,0) or not 0<=z<7
                or action!=["CardHappen",1<<14 | z<<1 | p,mid,effect<<16,mid]
                or link!=["ChainSet",257*p,z,len(chain)+1,mid]
                or not (uid:=self.uid(p,z,0)) or self.card(uid)!=mid
                or not self.e("DuelGetCardFace",p,z,0)&255):
            return False
        published = facts.get("chain",[])
        if (len(published)!=len(chain)+1
                or (facts.get("asking") or {}).get("mix")!=[[1,7],[d.INS_CARD,mid]]
                or published[-1]!=dict(number=len(chain)+1,player=p,zone=z,card=mid,
                                      effect=effect,state=0,targets=[],now=list(source))):
            return False
        if not all(old.get("state")==0 and old.get("number")==j
                   and all(old.get(k)==new.get(k) for k in ("player","zone","card","effect","number","state"))
                   for j,(old,new) in enumerate(zip(chain,published),1)):
            return False
        top = chain[-1]
        return self.pass_advances_link(("ChainRun",p*257,top["zone"],top["uid"]<<16 | len(chain)))

    def replacement_before_close(self):
        """A face-up protection effect was published before resolution
        ended. Declining cannot be right if it immediately closes this link.
        """
        at,p,e = self.cursor,self.him,self.e
        if (self.waiting!=("RunDialog",3,353,0,p) or getattr(e,"waiting",None)!=self.waiting
                or self.public.activating or self.public.locked
                or not (link:=piles.resolving_link(self.public,p))
                or not (proof:=declared.current_interval(self)) or at+2>proof[1]):
            return False
        active = self.public.chain[link[2]-1]
        targets = active.get("targets",())
        if len(targets)!=1 or not active.get("uid"):
            return False
        target = targets[0]
        owner,zone,i = target["slot"]
        row,close = self.want[at:at+2]
        side,z,offset = place(row[1])
        if (owner!=self.me or not 0<=zone<7 or i or not target.get("uid")
                or self.uid(owner,zone,0)!=target["uid"]
                or side!=owner or not 7<=z<HAND or offset or not row[4]
                or row!=["CardHappen",side | z<<1,row[4],0,row[4]] or close!=["ChainEnd",*link]
                or not (uid:=self.uid(side,z,0)) or self.card(uid)!=row[4]
                or not e("DuelGetCardFace",side,z,0)&255):
            return False
        return self.pass_advances_link(("ChainEnd",*link[:2],active["uid"]<<16 | link[2]))

    def later_command(self, prompt, act, calls, seen):
        """Reject an early response only when it cannot reach our recorded
        priority window. Continue the isolated offer check with the one
        already published target. Do not try another target or timing.
        """
        p,at,e = self.him,self.cursor,self.e
        if (not at or self.waiting not in (("RunDialog",4,1,1,p),("RunDialog",4,1,3,p)) or prompt != ("WaitInput",4,0,2,p)
                or self.next >= len(self.asked) or self.public.chain or self.public.activating
                or self.public.resolving or self.public.locked or e("DuelWhichTurnNow") != p
                or e("DuelGetCurrentPhase") not in (2,4)):
            return False
        q = self.asked[self.next]
        if (q["end"] != at+3 or q["end"] > len(self.want)
                or q["ask"] != ["RunDialog",4,1,3] or not q.get("said")):
            return False
        packet = q["said"][0]
        facts = packet["facts"]
        start = facts.get("log_at")
        if (type(start) is not int or not 0 <= start < at or facts.get("log") != self.want[start:at+3]
                or self.next and self.asked[self.next-1]["end"] != start
                or facts.get("ask") != q["ask"] or packet["frame"]["board"]["my_player"] != self.me):
            return False
        # Only an immediately preceding completed chain and its cleanup
        # qualify. The turn player can open a new command after both pass.
        k = at-1
        while k >= start and self.want[k][:2] == ["CardMove",12<<16]:
            k -= 1
        if k < start or self.want[k][0] != "ChainEnd" or self.want[k][3] != 1:
            return False
        action,lock,link = self.want[at:at+3]
        owner = lock[1]
        _,z,i = source = place(action[1])
        mid,effect = action[4],action[3]>>16
        if (not mid or not effect or z>=7 or i or act != (source,(3,),mid,0)
                or action != ["CardHappen",p | z<<1 | 1<<14,mid,effect<<16,mid]
                or calls != [("DuelComDoCommand",p,z,0,3)]
                or link != ["ChainSet",257*p,z,1,mid]
                or owner not in (0,1) or lock != ["CardLockon",owner,lock[2],0,0] or lock[2]&255 != GRAVE
                or not (uid:=self.uid(*source)) or self.card(uid)!=mid or not e("DuelGetCardFace",*source)&255):
            return False
        target = piles.current(self,at+1)
        index = lock[2]>>8
        proof = self.arrivals.by_row.get(at+1) if target else None
        if (not proof or proof[1:3] != (owner,GRAVE) or not 0 <= index == e("DuelGetCardNum",owner,GRAVE)-1
                or [x for x in facts.get("pile_refs",()) if x[0]==at+1] != [[at+1,proof[0]]]
                or facts.get("chain") != [dict(player=p,zone=z,number=1,card=mid,effect=effect,state=0,
                                               now=list(source),targets=[[owner,GRAVE,index]])]
                or (facts.get("asking") or {}).get("mix") != [[1,7],[d.INS_CARD,mid]]):
            return False
        notice = ("RunDialog",2,1,p<<16 | uid)
        if (e.waiting != (*notice,0) or len(seen)!=3 or seen[0][:3]!=("CutinActivate",p,uid)
                or seen[1:] != [("CardHappen",action[1],mid,effect<<16 | uid),notice]):
            return False
        events = []
        menu = ("RunList",p,6,0)
        ask = d.after(e,[("DuelDlgSetResult",1)],events)
        via_header = ask == ("WaitInput",8,mid,0)
        if via_header:
            if (owner!=p or e.waiting!=(*ask,p)
                    or events!=[("CardUpdate",0,0,0),("RunDialog",0,274,2),ask]
                    or not e("DuelComGetCommandMask",p,GRAVE,0)&d.TARGET):
                return False
            menu = ("RunList",p,39,0)
            events = []
            ask = d.after(e,[("DuelComDoCommand",p,GRAVE,0,12)],events)
        expected = [menu] if via_header else [("CardUpdate",0,0,0),("RunDialog",0,94,1-owner),menu]
        if ask != menu or e.waiting != (*menu,p) or events!=expected:
            return False
        group=e.list()
        rows=[j for j,x in enumerate(group["items"]) if x[1]==target]
        if (group["multi"] or group["min"]!=1 or group["max"]!=1 or len(rows)!=1
                or tuple(group["items"][rows[0]][:3])!=(proof[3],target,GRAVE)):
            return False
        empty = ("RunDialog",4,1,0)
        events=[]
        selected=[("DuelListSetCardExData",rows[0],1),("DuelListSetIndex",rows[0])]
        if via_header:
            selected.insert(0,("DuelDlgSetResult",1))
        prefix = [("RunDialog",19,0,0)] if via_header else []
        if (d.after(e,selected,events)!=empty or e.waiting!=(*empty,self.me)
                or events!=[*prefix,("GraveTop",owner,GRAVE,target),tuple(lock[:4]),
                             ("ChainSet",257*p,z,uid<<16 | 1),empty]):
            return False
        # Neither empty window permits a response. If the link starts
        # resolving here, this timing cannot produce our public question.
        decline=[("DuelDlgSetResult",0)]
        events=[]
        if d.after(e,decline,events)!=empty or e.waiting!=(*empty,p) or events!=[empty]:
            return False
        events=[]
        return (d.after(e,decline,events,stop_at="ChainRun") is None
                and events==[("ChainRun",257*p,z,uid<<16 | 1)])

    def offers(self, act):
        """Whether the window he is asked about offers that act: looked up in the engine, which is put back."""
        was = self.waiting
        with d.aside(self.e):
            same_window = self.e.waiting == was
            ask = d.after(self.e, [("DuelDlgSetResult", 1)])
            if not ask or ask[0] != "WaitInput" or ask[1] not in (4, 5):
                return None
            prompt = self.waiting = (*ask, self.him)
            verified_offer = same_window and self.e.waiting == prompt
            try:
                calls = self.offered(act)
            finally:
                self.waiting = was
            out = int(bool(calls))
            row = self.want[self.cursor + act[3]]
            if out and act[1] == (8, 3):
                out = int(calls[0][-1] == 8)  # as a Spell, not the effect it has in the hand
            if out and row[0] == "CardHappen" and row[3] >> 16:  # with a choice between its effects the log says which one
                seen = []
                then = d.after(self.e, calls, seen)
                if verified_offer and then and then[:2] == ("RunDialog",2) and self.cursor:
                    try:
                        if self.later_command(prompt,act,calls,seen):
                            return LATER_COMMAND
                    except ValueError:
                        # The isolated continuation did not establish a
                        # timing conflict. Retain the ordinary offer check.
                        pass
                if (then and then[:3] == ("RunList", self.him, 39) and row[2] and row[4]
                        and self.first(row[2]) != self.first(row[4])):
                    # The same source offers its own quick effect and
                    # a copied effect at different timings. Only the
                    # displayed effect name can distinguish them.
                    listed = self.e.list()["items"]
                    if listed and all(x[3] & 0xFFFF and self.first(x[3] & 0xFFFF) != self.first(row[2]) for x in listed):
                        out = 0
                said = self.want[self.cursor + act[3] + 1][:3] == ["RunDialog", self.him, 4] if self.cursor + act[3] + 1 < len(self.want) else None
                if then and said is not None and (then[:2] == ("RunDialog", 6)) != said:
                    # An effect selector can precede the activation log.
                    # The activation itself then identifies the item and
                    # there need not be a separate public option event.
                    effect = row[3] >> 16
                    out = int(then[:2] == ("RunDialog", 6) and any(
                        enabled and text >= SYSTEM and (text >> 16) + 1 == effect
                        for text, enabled in self.e.dialog()["items"]))
                # Being able to use this card now does not establish
                # which effect it would use. Compare the first public
                # event already emitted by the command, ignoring its UID.
                first = next((r for r in seen if r[0] in d.LOGGED and not (
                    r[0] == "CardLockon" and r[3] == 2)), None)
                if (first and first[0] == "CardHappen" and first[1] == row[1]
                        and first[2] == row[2] and first[3] >> 16
                        and (first[3] >> 16 != row[3] >> 16
                             or act[3] and self.want[self.cursor][0] == "CardMove")):
                    out = 0
        if out:  # as I end a phase: if he does something at once I am asked whether I go on with it, and later I am not
            here = list(itertools.takewhile(lambda p: p.cursor == self.cursor, reversed(self.stack)))
            mine = next((k for k, p in enumerate(here) if p.why == "mine"), None)
            if (
                mine is not None
                and here[mine].ways[here[mine].n - 1][0][0] == "DuelComMovePhase"
                and not any(p.why == "RunDialog 4 1" for p in here[:mine])
            ):
                ends = next((k for k in range(self.cursor, len(self.want)) if self.want[k][0] == "PhaseChange"), len(self.want))
                out = int(
                    any(x["end"] <= ends and x["ask"][:2] == ["RunDialog", 3] and x["ask"][2] in (66, 96) for x in self.asked[self.next :])
                    or ends == len(self.want)
                )
        return out

    @staticmethod
    def before_revival(player, card, size, events, board):
        """Undo public graveyard arrivals and revivals in reverse order.
        A graveyard activation promotes the source to the last position.
        Stop at a second unknown promotion or a hidden movement."""
        grave = player, GRAVE
        top = player, GRAVE, size - 1
        first = events[0]
        if first[0] == "CardLockon":
            if first[:4] != ["CardLockon", player, (size - 1) << 8 | GRAVE, 1] or first[4] not in (0, card):
                return None
            index = 1
            while index < len(events) and events[index][0] == "CardMove" and events[index][1] >> 16 & 255 == 8:
                index += 1
            if index + 1 >= len(events):
                return None
            move, summon = events[index:index+2]
            if (move[0] != "CardMove" or move[1] >> 16 & 255 != 3 or place(move[2]) != top
                    or move[4] != card or place(move[3])[1] >= 7 or place(move[3])[0] != player or place(move[3])[2]
                    or summon != ["RunSpSummon", move[3], 0, 0, card]):
                return None
        elif first[0] != "CardHappen" or place(first[1]) != top or first[4] != card:
            return None
        shown = sorted((x["index"], x["card_id"]) for x in board
                       if (x["player"], x["locate"]) == grave)
        if any(i != index or not name for i, (index, name) in enumerate(shown)):
            return None
        names = [name for _, name in shown]
        revived = False
        for i in range(len(events) - 1, 0, -1):
            view, a, b, c, name = events[i]
            if view == "CardLockon" and (a & 1, b & 255) == grave:
                return None
            if view == "CardHappen" and place(a)[:2] == grave:
                # The sole copy just arrived at the top. Its own
                # activation cannot have reordered any other card.
                previous = events[i - 1]
                if (not name or previous[0] != "CardMove" or previous[4] != name
                        or place(previous[3]) != place(a) or not names
                        or names[-1] != name or names.count(name) != 1):
                    return None
            if view != "CardMove":
                continue
            if place(c)[:2] == grave:
                if not name or not names or names[-1] != name or place(c)[2] != len(names) - 1:
                    return None
                names.pop()
            if place(b)[:2] == grave:
                slot = place(b)[2]
                if not name or slot > len(names) or a >> 16 & 255 != 3:
                    return None
                names.insert(slot, name)
                revived |= name == card and place(b) == top
        if revived and len(names) == size and names[-1] == card:
            return names[:-1]

    @staticmethod
    def revived_before_clear(player, card, pile, events):
        """Identify a revived copy by a later public, top-to-bottom
        transfer of the complete Graveyard. Keep its position unknown
        until the order of every survivor has been verified.
        """
        grave = player, GRAVE
        top = (*grave, len(pile) - 1)
        if (len(events) < 5 or not all(pile) or pile.count(card) < 2
                or place(events[0][1]) != top or events[0][4] != card
                or [r[0] for r in events[:4]] != ["CardHappen", "ChainSet", "ChainRun", "ChainStep"]
                or events[1][1:] != events[2][1:] or events[1][3:] != [1, card]
                or (events[1][1] & 1, events[1][2]) != grave
                or events[3][1:3] != events[1][1:3] or events[3][4] != card):
            return None
        order = list(enumerate(pile))
        revived = closed = locked = False
        for n, (view, a, b, c, name) in enumerate(events[4:], 4):
            if view in ("PhaseChange", "TurnChange", "DuelEnd"):
                return None
            if not closed and view == "ChainEnd":
                if not revived or events[n][1:] != events[1][1:]:
                    return None
                closed = True
            if view == "CardHappen" and place(a)[:2] == grave:
                return None
            if view == "CardLockon" and (a & 1, b & 255) == grave:
                if not closed or locked or c != 1 or b >> 8 != len(order) - 2:
                    return None
                locked = True
            if view != "CardMove":
                continue
            src, dst = place(b), place(c)
            if dst[:2] == grave:
                if (not closed or locked or src[:2] == grave or not name or name == card
                        or dst[2] != len(order) - 1):
                    return None
                order.append((None, name))
                continue
            if src[:2] != grave:
                continue
            if not closed:
                if (revived or src != top or dst[1] >= 7 or a >> 16 & 255 != 3 or name != card
                        or n + 1 >= len(events) or events[n + 1] != ["RunSpSummon", c, 0, 0, card]):
                    return None
                revived = True
                continue
            if locked:
                # A subsequent material selection promoted one uniquely
                # named monster to the top. It cannot be either copy.
                options = [entry for entry in order if entry[1] == name]
                if len(options) != 1 or src[2] != len(order) - 2 or name == card:
                    return None
                order.remove(options[0])
                locked = False
                continue
            # One entry still represents the unknown revived copy.
            size = len(order) - 1
            moved = events[n:n + size]
            if (size < 2 or len(moved) != size or dst[:2] != (player, OUT)
                    or any(v != "CardMove" or why or not cid or place(frm) != (*grave, size - 1 - k)
                           or place(to) != (player, OUT, dst[2] + k)
                           for k, (v, why, frm, to, cid) in enumerate(moved))):
                return None
            names = [v for _, v in order]
            actual = [r[4] for r in reversed(moved)]
            match = [i for j, (i, name) in enumerate(order) if name == card and names[:j] + names[j + 1:] == actual]
            return match[0] if len(match) == 1 else None
        return None

    def activated_copy(self, p, z, card, n, prior):
        """A graveyard activation moves the card to the top before the
        recorded cost. The remaining ordered public cards can identify
        which copy paid it, even if another link targets the other copy."""
        if not card or self.next >= len(self.asked) or z not in (GRAVE, OUT):
            return prior
        ask = self.asked[self.next]
        rows = self.want[self.cursor + n:ask["end"]]
        if not rows or rows[0][0] != "CardHappen" or place(rows[0][1])[:2] != (p, z):
            return prior
        if (uid := piles.current(self, self.cursor + n)) and self.card(uid) == card:
            return uid
        pile = self.pile(p, z)
        names = [self.card(u) for u in pile]
        if names.count(card) < 2:
            return prior
        if (z == GRAVE and rows[-1][0] == "ChainSet" and rows[-1][4] == card
                and rows[-1][1] & 1 == p and rows[-1][2] == z
                and place(rows[0][1]) == (p, z, len(pile)-1) and rows[0][4] == card
                and all(r[0] == "CardLockon" and not r[3] and (r[1] & 1, r[2] & 255) != (p, z)
                        for r in rows[1:-1])):
            packet = ask["said"][0]
            link = self.arrival_link(packet, rows[-1])
            if (link and link.get("now") == [p, z, len(pile)-1]
                    and link.get("effect") == rows[0][3] >> 16
                    and sorted(link.get("targets", ())) ==
                    sorted([r[1] & 1, r[2] & 255, r[2] >> 8] for r in rows[1:-1])):
                chosen = self.promoted_entries(p, z, pile, packet, 1)
                if chosen and self.card(chosen[0]) == card:
                    self.stats["activation bound by disclosed pile entry"] += 1
                    return chosen[0]
        board = ask["said"][0]["frame"]["board"]["cards"]
        if z == GRAVE and len(rows) > 2 and (remaining := self.before_revival(p, card, len(names), rows, board)) is not None:
            same = [u for i, u in enumerate(pile)
                    if names[i] == card and names[:i] + names[i + 1:] == remaining]
            if len(same) == 1:
                return same[0]
        if z == GRAVE and (i := self.revived_before_clear(p, card, names, rows)) is not None:
            self.stats["revival identified by a public pile transfer"] += 1
            return pile[i]
        if (z == GRAVE and card in EXTRA_MONSTERS and names.count(card) == 2 and len(rows) > 2
                and rows[1][0] == "CardMove" and rows[1][4] == card and rows[1][1] >> 24 & 1
                and place(rows[1][2]) == place(rows[0][1]) and place(rows[1][3])[:2] == (p, OUT)):
            # The activated copy banishes itself. If the other copy has
            # already been publicly revived in the received interval, it
            # cannot have gone straight from the Extra Deck to the grave.
            for view, why, frm, to, name in rows[2:]:
                if view != "CardMove":
                    continue
                if place(to)[:2] == (p, GRAVE) and name in (0, card):
                    break
                if place(frm)[:2] != (p, GRAVE) or name not in (0, card):
                    continue
                if name == card and why >> 16 & 255 == 3 and place(to)[1] < 7:
                    direct = self.direct_extra_copy(p, card, pile)
                    if direct:
                        self.stats["activation identified by surviving summon"] += 1
                        return direct
                break
        moved = False
        for view, a, b, c, cid in rows[1:]:
            if view == "CardMove":
                if place(c)[:2] == (p, z):
                    return prior
                if place(b)[:2] == (p, z):
                    if moved or cid != card:
                        return prior
                    moved = True
            if (view == "CardLockon" and (a & 1, b & 255) == (p, z)
                    or view == "CardHappen" and place(a)[:2] == (p, z)):
                return prior
        later = [x["card_id"] for x in board
                 if (x["player"], x["locate"]) == (p, z)]
        if not all(later):
            return prior
        same = [u for i, u in enumerate(pile) if names[i] == card
                and names[:i] + names[i+1:] + ([] if moved else [card]) == later]
        return same[0] if len(same) == 1 else prior

    def direct_extra_copy(self, player, card, pile):
        """A directly sent copy and a summoned one in the same graveyard."""
        copies = {u for u in pile if self.card(u) == card}
        source = {}
        for i in range(self.cursor - 1, -1, -1):
            uid = self.uids[i]
            if uid not in copies or uid in source:
                continue
            view, _, frm, to, cid = self.want[i]
            if view == "CardMove" and cid == card and place(to)[:2] == (player, GRAVE):
                source[uid] = place(frm)[1]
                if len(source) == len(copies):
                    break
        if len(source) != 2 or EXTRA not in source.values():
            return None
        summoned = next((u for u, zone in source.items() if zone < 7), None)
        if summoned and any(u == summoned and r[0] == "RunSpSummon" and r[4] == card
                            for r, u in zip(self.want[:self.cursor], self.uids)):
            return next(u for u, zone in source.items() if zone == EXTRA)

    def offered(self, act):
        """The calls for that act, if the engine offers it."""
        (p, z, i), ks, cid, n = act
        e = self.e
        extra_uid = None
        if z == EXTRA and piles.extra_receipt(self,self.cursor+n):
            extra_uid = piles.extra_source(self,self.cursor+n)
            if not extra_uid or self.card(extra_uid) != cid:
                return None
        if ks == (2,):
            # A monster with a summoning procedure of its own can also
            # come from a scale. The success event records the procedure,
            # including on a Pendulum Summon of just one monster.
            # A simultaneous summon moves all its monsters before
            # broadcasting each success. Use the first monster's stamp.
            after = self.want[self.cursor + n + 1:]
            group = itertools.takewhile(lambda r: r[0] in ("RunSpSummon", "CardMove", "CutinSuccess"), after)
            stamp = next((r for r in group if r[0] == "CutinSuccess"), None)
            if (stamp and after[0][0] == "RunSpSummon" and stamp[1] & 1 == p and stamp[3] & 0x40):
                for scale in d.SCALES:
                    if e("DuelComGetCommandMask", p, scale, 0) & (1 << 2):
                        return [("DuelComDoCommand", p, scale, 0, 2)]
        if self.waiting[0] == "WaitInput" and self.waiting[1] in (
            4,
            5,
        ):  # what the time itself offers: in the log an effect that is only finished then has no place, and its giver may be all that is said
            row = self.want[self.cursor + n]
            if extra_uid:
                k = piles.extra_trigger(self,self.cursor+n,self.items())
                return [("DuelComDoCommand",p,d.NOWHERE,k,3)] if k is not None else None
            nth = row[3] >> 16 if row[0] == "CardHappen" else 0  # which of the card's effects: it may have another one he can use then
            at = next(
                (
                    k
                    for k, x in enumerate(self.items())
                    if (
                        self.first(x[0]) == row[2]
                        if z == d.NOWHERE
                        else x[2] == z and x[0] == cid and (not nth or not x[3] or (x[3] >> 16) + 1 == nth)
                    )
                ),
                None,
            )
            if at is not None:
                return [("DuelComDoCommand", p, d.NOWHERE, at, 3)]
        mine = self.whose(self.cursor+n) if z in (GRAVE,OUT) else 0
        if 3 in ks and z in (GRAVE, OUT):
            mine = self.activated_copy(p, z, cid, n, mine)
        for i in (
            sorted(range(e("DuelGetCardNum", p, z)), key=lambda k: k != i if z == EXTRA else self.uid(p, z, k) != mine)
            if z in (EXTRA, GRAVE, OUT)
            else (i,)
        ):
            if extra_uid and self.uid(p,z,i) != extra_uid:
                continue
            if cid and self.card(self.uid(p, z, i)) != cid:
                continue
            at = i + (z in d.PILES)
            m = e("DuelComGetCommandMask", p, z, at)
            for k in ks:
                if m >> k & 1:
                    return [("DuelComDoCommand", p, z, at, k)]
        if (ks == (2,) and z == HAND and n == 2 and self.want[self.cursor][0] == "LifeDamage"
                and payments.hand_summon(self) == act):
            # The observed procedure was an LP payment by a monster in
            # hand. A scale cannot replace a missing hand command.
            return None
        if ks == (2,):  # a Pendulum Summon is the scales' command
            for z in (7, 11):
                if e("DuelComGetCommandMask", p, z, 0) >> 2 & 1:
                    return [("DuelComDoCommand", p, z, 0, 2)]
        return None

    def missing_announced_option(self, point, command):
        """A copied effect can keep a command available even though the
        real, publicly announced effect failed a private eligibility test.
        A list containing only other effects cannot answer this activation.
        """
        at = self.cursor
        if (point.cursor != at or at in self.pushed or (self.public.said or {}).get("text") != 276
                or not command or len(command) != 1 or command[0][0] != "DuelComDoCommand"
                or command[0][-1] != 3 or not self.visible_activation(at)):
            return False
        row = self.want[at]
        if row[0] != "CardHappen" or not row[2] or self.first(row[2]) != self.first(row[4]):
            return False
        slot = place(row[1])
        if (slot != command[0][1:4] or slot[1] >= HAND or slot[2] or not row[1] >> 14 & 1
                or self.card(self.uid(*slot)) != row[4]):
            return False
        items = self.items()
        return bool(items) and all(x[3] & 0xffff and self.first(x[3] & 0xffff) != self.first(row[2]) for x in items)

    def pending_sources(self, player, zone, card):
        """Instances required to move when a lower link resolves. The
        current resolution must use a different interchangeable copy."""
        active = self.public.resolving
        required = set()
        # The current source has not yet entered public.chain while its
        # targets are being chosen. At the next observation the new link
        # can distinguish it from an identically named target by slot.
        source = getattr(self.public, "activating", None)
        if (source and (source["player"], source["zone"], source["card"]) == (player, zone, card)
                and self.next < len(self.asked)):
            question = self.asked[self.next]
            events = self.want[self.cursor:question["end"]]
            if (len(events) >= 2 and events[0][0] == "CardLockon" and not events[0][3]
                    and (events[0][1] & 1, events[0][2] & 255) == (player, zone)
                    and events[1][0] == "ChainSet" and events[1][4] == card):
                slot = [player, zone, events[0][2] >> 8]
                for link in question["said"][0]["facts"]["chain"]:
                    if (link["number"] == events[1][3] and link["card"] == card and link["player"] == player
                            and link.get("now") and link["now"][:2] == slot[:2] and link["now"] != slot
                            and slot in link["targets"]):
                        required.add(source["uid"])
        if self.public.chain and self.next < len(self.asked):
            # 'now' is a public reference to the object that opened the
            # link. If it is still in the pile after a higher link has
            # taken a copy, its UID must survive that choice.
            question = self.asked[self.next]
            events = self.want[self.cursor:question["end"]]
            # Each lock brings one object to the end of its pile.
            # An active source still visible below the whole promoted
            # group cannot be one of those objects, even before it moves.
            if (len(events) > 1 and events[-1][0] == "ChainSet" and all(
                    r[0] == "CardLockon" and not r[3] and (r[1] & 1, r[2] & 255) == (player, zone)
                    and r[2] == events[0][2] for r in events[:-1])):
                first = (events[0][2] >> 8) + 2 - len(events)
                links = {x["number"] for x in question["said"][0]["facts"]["chain"]
                         if x["card"] == card and x.get("now") and x["now"][:2] == [player, zone] and x["now"][2] < first}
                required.update(x["uid"] for x in self.public.chain if x["card"] == card and x["number"] in links)
            if (not any(r[0] == "ChainEnd" and r[3] == 1 for r in events)
                    and any(r[0] == "CardMove" and r[4] == card and place(r[2])[:2] == (player, zone)
                            and place(r[3])[:2] != (player, zone) for r in events)):
                links = {(x["number"], x["player"], x["card"]) for x in question["said"][0]["facts"]["chain"]
                         if (x.get("now") or [])[:2] == [player, zone]}
                required.update(x["uid"] for x in self.public.chain if x["card"] == card
                                and (x["number"], x["player"], x["card"]) in links)
        if not active:
            return required
        if zone in (GRAVE, OUT, EXTRA):
            # A copy sent there while this chain was resolving can
            # trigger at the very next timing. A second copy may leave
            # in the meantime. Keep that event attached to its UID.
            end = next((n for n in range(self.cursor, len(self.want))
                        if self.want[n][0] == "ChainEnd" and self.want[n][3] == 1), None)
            if end is not None:
                following = next((r for r in self.want[end + 1:] if r[0] not in ("HandShuffle", "DeckShuffle")), None)
                if (following and following[0] == "CardHappen" and following[4] == card
                        and place(following[1])[:2] == (player, zone)):
                    arrivals = {self.uids[n] for n in range(self.begin(self.cursor), self.cursor)
                                if self.want[n][0] == "CardMove" and self.want[n][4] == card
                                and place(self.want[n][3])[:2] == (player, zone)
                                and (zone != EXTRA or self.want[n][3] >> 14 & 1)}
                    if len(arrivals) == 1:
                        required.update(arrivals)
        left = {x["number"]: x["uid"] for x in self.public.chain
                if x["number"] < active and not x["state"] and x["card"] == card
                and (x["player"], x["zone"]) == (player, zone)}
        if not left:
            return required
        link = None
        for view, a, b, c, cid in self.want[self.cursor:]:
            if view == "ChainRun":
                link = left.get(c)
            elif view == "ChainEnd":
                if c == 1:
                    break
                link = None
            elif link and view == "CardMove" and cid == card and place(b)[:2] == (player, zone):
                required.add(link)
        return required

    def departed_copy(self, p, z, card, names, *, after_source=False):
        """A material list promotes its selections before showing their
        moves. Match the public survivors in order. An instance that
        cannot be in any such alignment is the one that left.
        """
        if z not in (GRAVE, OUT) or self.next >= len(self.asked):
            return None
        question = self.asked[self.next]
        removed, added = [], []
        events = self.want[self.cursor + int(after_source):question["end"]]
        if (z == GRAVE and len(events) > 2 and events[0][0] == "CardLockon" and events[0][3] == 1
                and events[1][0] == "CardMove" and events[1][1] >> 16 & 255 == 8
                and place(events[1][3])[:2] == (p, GRAVE)):
            # Targeting comes before Tributes join the graveyard. Undo
            # those appends along with the public summon, then compare
            # the complete order of the remaining cards.
            board = question["said"][0]["frame"]["board"]["cards"]
            other = self.before_revival(p, card, len(names), events, board)
            if other is not None:
                hits = [i for i, name in enumerate(names) if name == card and names[:i] + names[i+1:] == other]
                return hits[0] if len(hits) == 1 else None
        for j, (view, a, b, c, cid) in enumerate(events):
            if view == "CardMove":
                if place(c)[:2] == (p, z):
                    # A resolved card may go to the pile after the
                    # selected material left. Its known append index
                    # preserves all older survivors in the same order.
                    if (not cid or not removed or place(b)[:2] == (p, z)
                            or place(c)[2] != len(names) - len(removed) + len(added)):
                        return None
                    added.append(cid)
                if place(b)[:2] == (p, z):
                    if not cid or added:
                        return None
                    removed.append(cid)
            if view == "CardLockon" and (a & 1, b & 255) == (p, z):
                # An immediate selection promotes exactly the departing
                # card. Its removal leaves all survivors in relative
                # order, even when the group spans multiple piles.
                if (c != 1 or j+1 == len(events) or events[j+1][0] != "CardMove"
                        or place(events[j+1][2]) != (p, z, b >> 8)):
                    return None
            if view == "CardHappen" and place(a)[:2] == (p, z):
                return None
        if removed.count(card) != 1:
            return None
        shown = question["said"][0]["frame"]["board"]["cards"]
        remaining = [x["card_id"] for x in sorted(
            (x for x in shown if (x["player"], x["locate"]) == (p, z)), key=lambda x: x["index"])]
        if added:
            if remaining[-len(added):] != added:
                return None
            del remaining[-len(added):]
        if not all(remaining) or collections.Counter(remaining + removed) != collections.Counter(names):
            return None

        def align(indices, survivors):
            for cid in survivors:
                i = next((i for i in indices if names[i] == cid), None)
                if i is None:
                    return
                yield i

        left = list(align(iter(range(len(names))), remaining))
        right = list(align(reversed(range(len(names))), reversed(remaining)))
        if len(left) != len(remaining) or len(right) != len(remaining):
            return None
        spans = [(lo, hi) for cid, lo, hi in zip(remaining, left, reversed(right)) if cid == card]
        absent = [i for i, cid in enumerate(names) if cid == card and not any(lo <= i <= hi for lo, hi in spans)]
        return absent[0] if len(absent) == 1 else None

    def interrupted_target(self, player, zone, card):
        """A higher link took the only target of a lower link. The lower
        link still resolved, with no move. Use its live target UID when
        the pile has multiple copies at indistinguishable indices."""
        if (self.next >= len(self.asked) or not self.public.chain or self.public.resolving
                or self.cursor >= len(self.want)):
            return None
        end = self.asked[self.next]["end"]
        events = self.want[self.cursor:min(self.cursor + 9, end)]
        if [r[0] for r in events] != ["CardLockon", "ChainSet", "ChainRun", "ChainStep", "CardMove",
                                      "ChainEnd", "ChainRun", "ChainStep", "ChainEnd"]:
            return None
        lock, new, _, _, move, _, old, _, _ = events
        slot = player, zone, lock[2] >> 8
        if (lock[3] or (lock[1] & 1, lock[2] & 255) != slot[:2] or move[4] != card
                or place(move[2]) != slot or place(move[3])[:2] == slot[:2]
                or new[3] != old[3] + 1 or events[2][3] != new[3] or events[5][3] != new[3]
                or events[8][3] != old[3]):
            return None
        link = self.public.chain[-1]
        if (link["number"] != old[3] or link["player"] != old[1] & 1 or link["zone"] != old[2]
                or len(link.get("targets", ())) != 1):
            return None
        target = link["targets"][0]
        if tuple(target["slot"]) == slot and self.uid(*slot) == target["uid"]:
            return target["uid"]

    def ritual_copy(self, player, card, pile):
        """Two disclosed revivals from the same Graveyard. The first
        is a Ritual Summon and the second is an ordinary revival. Keep
        the previously summoned copy available for the second one.
        """
        if card not in RITUAL_MONSTERS or self.cursor >= len(self.want):
            return None
        first = self.want[self.cursor]
        if first[:4] != ["CardLockon", player, (len(pile) - 1) << 8 | GRAVE, 1]:
            return None
        copies = {uid for uid in pile if self.card(uid) == card}
        if len(copies) != 2 or not all(copies):
            return None
        stamps = []
        for n in range(self.cursor + 1, len(self.want)):
            view, a, b, c, name = self.want[n]
            if view in ("TurnChange", "DuelEnd"):
                return None
            if view != "CardMove" or name not in (0, card):
                continue
            if place(c)[:2] == (player, GRAVE):
                return None
            if place(b)[:2] != (player, GRAVE):
                continue
            if (name != card or a >> 16 & 255 != 3 or place(c)[0] != player or place(c)[1] >= 7 or n + 2 >= len(self.want)
                    or self.want[n + 1] != ["RunSpSummon", c, 0, 0, card]):
                return None
            if not stamps and (place(b)[2] != len(pile) - 1 or n != self.paired(self.cursor)):
                return None
            success = self.want[n + 2]
            if success[0] != "CutinSuccess" or success[1] & 1 != player or success[4] != card:
                return None
            stamps.append(success[3])
            if len(stamps) == 2:
                break
        if stamps != [5, 4]:  # Ritual Summon, then ordinary Special Summon
            return None
        origins = {}
        properly = set()
        for i in range(self.cursor):
            uid = self.uids[i]
            if uid not in copies:
                continue
            view, a, b, c, name = self.want[i]
            if view == "CardMove" and place(c)[:2] == (player, GRAVE):
                origins[uid] = place(b)[1] if name == card else None
            if view == "CardMove" and place(c)[1] in (HAND, DECK, EXTRA):
                properly.discard(uid)
            if (view == "RunSpSummon" and name == card and place(a)[0] == player
                    and i + 1 < self.cursor and self.uids[i + 1] == uid):
                stamp = self.want[i + 1]
                if stamp[0] == "CutinSuccess" and stamp[1] & 1 == player and stamp[3:] == [5, card]:
                    properly.add(uid)
        direct = [u for u in copies if origins.get(u) == DECK and u not in properly]
        if (len(direct) == len(properly) == 1
                and any(origins.get(u) in range(7) for u in properly)):
            return direct[0]

    def shifted_grave_copy(self, player, card, names, rows):
        """A later summon from a non-top slot can prove which copy left.

        Returning promoted targets removes names but preserves the order
        of the survivors. Bound how many departures precede the summoned
        card, without assigning anonymous locks to individual copies.
        """
        locks = itertools.takewhile(lambda r: r[0] == "CardLockon" and not r[3], rows)
        if not all(names) or not any((r[1] & 1, r[2] & 255) == (player, GRAVE) for r in locks):
            return None
        pile = player, GRAVE
        old, added, gone = collections.Counter(names), collections.Counter(), collections.Counter()
        size = len(names)
        targets, sources = set(), set()
        for pos, (view, a, b, c, name) in enumerate(rows, self.cursor):
            if view in ("TurnChange", "PhaseChange", "CardSwap", "CardSet", "CardVanish"):
                return None
            if view == "CardLockon" and (a & 1, b & 255) == pile:
                if c or b >> 8 != size - 1:
                    return None
                exit_row = self.paired(pos)
                if not exit_row or exit_row <= pos or exit_row in targets:
                    return None
                targets.add(exit_row)
            if view == "CardHappen" and place(a)[:2] == pile:
                if not name or place(a)[2] != size - 1 or old[name] + added[name] - gone[name] != 1:
                    return None
                sources.add(name)
            if view == "ChainEnd" and (targets or sources):
                return None
            if view != "CardMove":
                continue
            src, dst = place(b), place(c)
            if dst[:2] == pile:
                if targets or sources or not name or src[:2] == pile or dst[2] != size:
                    return None
                added[name] += 1
                size += 1
            if src[:2] != pile:
                continue
            if not name:
                return None
            if src[2] == size - 1 and dst[1] in (DECK, EXTRA):
                gone[name] += 1
                if gone[name] > old[name] + added[name]:
                    return None
                targets.discard(pos)
                sources.discard(name)
                size -= 1
                continue
            if (targets or sources or src[2] >= size - 1 or a >> 16 & 255 != 3 or dst[1] >= 7
                    or name == card or added[name] or gone[card] != 1 or added[card]):
                return None
            # For each possible original position, compute the range of
            # lost prefix entries. Keep only positions forced by *all*
            # consistent interpretations of the later public rank.
            candidates = set()
            for j, anchor in enumerate(names):
                if anchor != name:
                    continue
                before = collections.Counter(names[:j])
                after = collections.Counter(names[j+1:]) + added
                other = {v: n for v, n in gone.items() if v != card}
                if any(n > before[v] + after[v] for v, n in other.items()):
                    continue
                lo = sum(max(0, n - after[v]) for v, n in other.items())
                hi = sum(min(n, before[v]) for v, n in other.items())
                candidates.update(i for i, v in enumerate(names) if v == card and lo <= j - src[2] - (i < j) <= hi)
            return next(iter(candidates)) if len(candidates) == 1 else None
        return None

    @staticmethod
    def arrival_board(packet, p, z, size, *, require_marks=True, closed=()):
        """A complete visible pile with unique arrival labels when supplied."""
        facts = packet.get("facts", {})
        visible = {}
        for x in packet["frame"]["board"]["cards"]:
            if (x["player"], x["locate"]) != (p, z):
                continue
            i = x["index"]
            if type(i) is not int or i in visible or not 0 <= i < size:
                return None
            if i in closed:
                # Face-down banishment hides the name from the other
                # seat. The owner can still see that same card.
                mid = x.get("card_id")
                if (z != OUT or x.get("face_up") is not False or type(mid) is not int or mid < 0
                        or mid and p != packet["frame"]["board"].get("my_player")):
                    return None
            elif not x["card_id"] or z == OUT and not x.get("face_up"):
                return None
            visible[i] = x["card_id"]
        if len(visible) != size:
            return None
        marks, occupied, stamps = {}, set(), set()
        for r in facts.get("pile_names", ()):
            if not isinstance(r, (tuple, list)) or len(r) not in (5, 6) or any(type(x) is not int for x in r):
                return None
            if len(r) == 6:
                if r[5] <= 0 or r[5] in stamps or r[3] == r[4]:
                    return None
                stamps.add(r[5])
            if tuple(r[:2]) != (p, z):
                continue
            if r[2] in occupied or r[2] in closed or visible.get(r[2]) != r[3] or r[4] <= 0:
                return None
            occupied.add(r[2])
            if len(r) == 6:
                marks[r[2]] = r[5]
        if marks or not require_marks:
            return visible, marks

    def arrival_link(self, packet, row):
        _, owner, src, number, source = row
        chain = packet.get("facts", {}).get("chain", ())
        if (not source or number != len(chain) or number != len(self.public.chain)+1
                or {x["number"] for x in chain} != set(range(1, number+1))):
            return None
        link = next(x for x in chain if x["number"] == number)
        if (link.get("player") == owner & 1 and link.get("zone") == src
                and link.get("card") == source and link.get("state") == 0):
            return link

    def promoted_entries(self, p, z, pile, packet, count, offered=None, prior=()):
        """Recover the entire promoted suffix, retaining every survivor
        in relative order. Only use current public arrival numbers."""
        serials = getattr(getattr(self, "seat", None), "pile_entry", {})
        if not serials or not 0 < count <= len(pile) or len(set(pile)) != len(pile):
            return None
        show = self.arrival_board(packet, p, z, len(pile))
        if not show:
            return None
        visible, marks = show
        positions = range(len(pile)-count, len(pile))
        if not any(i in marks for i in positions):
            return None
        def matches(i, u):
            return self.card(u) == visible[i] and (i not in marks or serials.get(u) == marks[i])

        # Removing the targets leaves an ordered prefix. Its earliest
        # and latest subsequence embeddings agree exactly when each
        # survivor is forced, without enumerating any choice of copies.
        def embed(indices, candidates):
            it = iter(candidates)
            return [next((u for u in it if matches(i, u)), None) for i in indices]

        prefix = range(len(pile)-count)
        left = embed(prefix, pile)
        right = embed(reversed(prefix), reversed(pile))[::-1]
        if None in left:
            return None
        available = set(pile) - set(left) if left == right else set(pile)
        wanted = []
        for i in positions:
            fits = [u for u in available if matches(i, u) and (offered is None or u in offered)]
            if len(fits) == 1:
                chosen = fits[0]
            elif i not in marks and len(prior) == count and prior[len(wanted)] in fits:
                # The public serials constrain only labelled choices.
                # Keep the existing selection for unlabelled duplicates.
                chosen = prior[len(wanted)]
            else:
                return None
            wanted.append(chosen)
            available.remove(chosen)
        promoted = set(wanted)
        order = [u for u in pile if u not in promoted] + wanted
        if (all(self.card(u) == visible[i] for i, u in enumerate(order))
                and all(serials.get(order[i]) == value for i, value in marks.items())):
            return wanted

    def promoted_prefix(self, p, z, pile, packet, locks, offered, prior):
        """A single group of promoted targets can cross disjoint lists.
        Keep the existing split and printed choices. Bind just the labelled
        copies in this list, without assigning equal cards in a later one."""
        shown = self.arrival_board(packet, p, z, len(pile))
        if not shown or len(set(pile)) != len(pile) or len(locks) > len(pile):
            return None
        counts = packet["frame"]["board"].get("counts")
        if (not isinstance(counts, list) or len(counts) <= p or not isinstance(counts[p], list)
                or len(counts[p]) <= z or type(counts[p][z]) is not int or counts[p][z] != len(pile)):
            return None
        visible, marks = shown
        start, stop = len(pile) - len(locks), len(pile) - len(locks) + len(prior)
        offered_names = {self.card(u) for u in offered}
        if (not any(start <= i < stop for i in marks)
                or any(visible[i] in offered_names for i in range(stop, len(pile)))
                or any(r[4] and r[4] != visible[i] for i, r in enumerate(locks, start))
                or collections.Counter(visible.values()) != collections.Counter(map(self.card, pile))):
            return None
        serials = self.seat.pile_entry
        labelled = {}
        for i, serial in marks.items():
            found = [u for u in pile if serials.get(u) == serial]
            if len(found) != 1 or self.card(found[0]) != visible[i]:
                return None
            labelled[i] = found[0]
        selected = [labelled.get(i, u) for i, u in enumerate(prior, start)]
        if (not set(selected) <= offered.keys() or len(set(selected)) != len(prior)
                or any(self.card(u) != visible[i] for i, u in enumerate(prior, start))):
            return None
        # The unmoved prefix must embed in order after excluding every
        # known target. Reserve all labels, including those in other lists.
        fixed = set(labelled.values())
        excluded = set(selected) | {u for i, u in labelled.items() if i >= stop}
        remaining = (u for u in pile if u not in excluded)
        for i in range(start):
            if not any(u == labelled[i] if i in labelled else u not in fixed and self.card(u) == visible[i]
                       for u in remaining):
                return None
        return selected

    def split_targets(self, cards, picks, multi, taken, low, high):
        """Only a complete, legal multi-selection fixes this list's size."""
        if (not multi or taken or not low <= len(picks) <= high or len(picks) < 2
                or any(type(i) is not int or not 0 <= i < len(cards) for i in picks)
                or self.next >= len(self.asked) or not getattr(getattr(self, "seat", None), "pile_entry", {})):
            return None
        rows = self.want[self.cursor:self.asked[self.next]["end"]]
        if len(rows) > len(picks)+1 and rows[-1][0] == "ChainSet":
            return self.entry_targets(cards, rows[:-1], [cards[i][1] for i in picks])

    def entry_targets(self, cards, locks, prior=()):
        """A single response can finish a chain's group of identical locks.
        The group may have started in an earlier selection window."""
        if self.next >= len(self.asked) or len(locks) < 2:
            return None
        q = self.asked[self.next]
        p, z, top = locks[0][1] & 1, locks[0][2] & 255, locks[0][2] >> 8
        if (z != GRAVE or locks[0][0] != "CardLockon" or locks[0][3]
                or any(r[:4] != locks[0][:4] for r in locks)
                or q["end"] != self.cursor + len(locks) + 1
                or not q["said"] or self.want[q["end"]-1][0] != "ChainSet"):
            return None
        packet = q["said"][0]
        link = self.arrival_link(packet, self.want[q["end"]-1])
        if not link or link.get("targets") != [[p, z, top]]:
            return None
        pile = self.pile(p, z)
        if len(pile) != top+1:
            return None
        offered = {u: i for i, (name, u, zone) in enumerate(cards)
                   if zone == z and u in pile and self.card(u) == name}
        if (len(offered) != len(cards) or prior and
                (len(prior) > len(locks) or len(set(prior)) != len(prior) or not set(prior) <= offered.keys())):
            return None
        if prior and len(prior) < len(locks):
            if selected := self.promoted_prefix(p, z, pile, packet, locks, offered, prior):
                self.stats["target list bound by disclosed pile entries"] += 1
                return [offered[u] for u in selected]
            return None
        selected = self.promoted_entries(p, z, pile, packet, len(locks), offered, prior)
        if selected and all(not r[4] or r[4] == self.card(u) for r, u in zip(locks, selected)):
            self.stats["target group bound by disclosed pile entries"] += 1
            return [offered[u] for u in selected]

    def successive_target(self, cards, taken=()):
        """A group of adjacent public locks can use one selector per
        target. The already received chain packet gives the final suffix
        even when the first lists offer cards from several piles."""
        if taken or self.next >= len(self.asked):
            return None
        current = self.asked[self.next]
        if not 0 <= self.cursor < current["end"] <= len(self.want):
            return None
        rows = self.want[self.cursor:current["end"]]
        if (len(rows) < 2 or rows[-1][0] != "ChainSet" or not current.get("said")
                or rows[0][0] != "CardLockon" or rows[0][3:] != [0, 0]
                or any(r != rows[0] for r in rows[1:-1])):
            return None
        p, z, top = rows[0][1], rows[0][2] & 255, rows[0][2] >> 8
        if p not in (0, 1) or z != GRAVE:
            return None
        start = self.cursor
        while start and self.want[start-1] == rows[0]:
            start -= 1
        count, total = len(rows)-1, current["end"]-start-1
        if not 2 <= total <= top+1:
            return None
        packet = current["said"][0]
        link = self.arrival_link(packet, rows[-1])
        if not link or link.get("targets") != [[p, z, top]]:
            return None
        pile = self.pile(p, z)
        if len(pile) != top+1 or len(pile) != len(set(pile)):
            return None
        selected = self.promoted_entries(p, z, pile, packet, count)
        if not selected:
            return None
        # An earlier promotion remains immediately before the still
        # pending suffix, and can never be picked again.
        prior = self.uids[start:self.cursor]
        if (len(prior) != total-count or not all(prior) or len(set(prior)) != len(prior)
                or prior and pile[-len(prior):] != prior or set(prior).intersection(selected)):
            return None
        uid = selected[0]
        offered = [i for i, x in enumerate(cards) if tuple(x[:3]) == (self.card(uid), uid, z)]
        return offered[0] if len(offered) == 1 else None

    def marked_exit(self, p, card, pile, events, packet, serials):
        """Identify one departure among other moves in the same interval.
        All surviving copies of this printing must have their old labels.
        No guess about other selections or about a later interval is needed."""
        zone = p, GRAVE
        start = list(itertools.takewhile(lambda r: r[0] == "CardMove", events))
        if not any(r[4] == card and place(r[2])[:2] == zone for r in start):
            return None
        old = {u: serials.get(u) for u in pile if self.card(u) == card}
        if not all(old.values()) or len(set(old.values())) != len(old) or len(old) < 2:
            return None
        counts = collections.Counter(map(self.card, pile))
        removed = 0
        arrival = getattr(self.seat, "pile_serial", None)
        later, additions = set(), []
        size = len(pile)
        for view, a, b, c, mid in events:
            if view == "CardLockon" and not c and (a & 1, b & 255) == zone:
                return None  # an unlabelled promotion would break the survivor order
            if view == "CardHappen" and place(a)[:2] == zone:
                if not mid or mid == card or place(a)[2] >= size:
                    return None
            if view != "CardMove":
                continue
            to = place(c)
            if arrival is not None and (to[1] == GRAVE or to[1] == OUT and c >> 14 & 1):
                arrival += 1
            if place(b)[:2] == zone:
                if (not mid or counts[mid] < 1 or place(b)[2] >= size or to[:2] == zone
                        or mid == card and place(b)[2] != size-1):
                    return None
                size -= 1
                counts[mid] -= 1
                removed += mid == card
            if to[:2] == zone:
                if not mid or to[2] != size or mid == card and (not removed or arrival is None):
                    return None
                if mid == card:
                    later.add(arrival)
                additions.append((mid, arrival))
                size += 1
                counts[mid] += 1
        if removed != 1:
            return None
        proof = self.arrival_board(packet, p, GRAVE, sum(counts.values()))
        if not proof:
            return None
        visible, marks = proof
        if collections.Counter(visible.values()) != counts:
            return None
        before = {serials[u]: self.card(u) for u in pile if u in serials}
        if any(value in before and before[value] != visible[i] for i, value in marks.items()):
            return None
        kept = {marks.get(i) for i, name in visible.items() if name == card}
        if not later <= kept or later & set(old.values()):
            return None
        kept -= later
        missing = [u for u, entry in old.items() if entry not in kept]
        if len(missing) != 1 or not kept < set(old.values()):
            return None
        # Removing other cards cannot invert the order of their surviving
        # copies. Require the complete public result, including fresh
        # appends, to embed in the original order minus this exact exit.
        order = [(self.card(u), serials.get(u)) for u in pile if u != missing[0]] + additions
        remaining = iter(order)
        for i in range(size):
            if not any(visible[i] == name and (i not in marks or marks[i] == stamp)
                       for name, stamp in remaining):
                return None
        return missing[0]

    def entry_copy(self, p, z, card, pile):
        """A changed name carries the public arrival number of its
        original printing. An adjacent identical copy may otherwise
        leave exactly the same visible order when removed or targeted."""
        serials = getattr(getattr(self, "seat", None), "pile_entry", {})
        if not serials or z not in (GRAVE, OUT) or not pile or self.next >= len(self.asked):
            return None
        q = self.asked[self.next]
        events = self.want[self.cursor:q["end"]]
        if not events or not q.get("said"):
            return None
        packet = q["said"][0]
        v, a, b, c, name = events[0]
        leave = (v == "CardMove" and name == card and place(b) == (p, z, len(pile)-1)
                 and place(c)[:2] != (p, z))
        lock = (v == "CardLockon" and not c and name in (0, card)
                and (a & 1, b & 255, b >> 8) == (p, z, len(pile)-1)
                and len(events) == 2 and events[1][0] == "ChainSet")
        other = any(view == "CardMove" and (p, z) in (place(y)[:2], place(t)[:2])
                    or view == "CardLockon" and (x & 1, y & 255) == (p, z)
                    or view == "CardHappen" and place(x)[:2] == (p, z)
                    for view, x, y, t, _ in events[1:])
        if not (leave or lock) or other:
            if z == GRAVE and v == "CardMove":
                return self.marked_exit(p, card, pile, events, packet, serials)
            if (z == GRAVE and len(events) >= 5 and name in (0, card) and not c
                    and (a & 1, b & 255, b >> 8) == (p, z, len(pile)-1)
                    and [r[0] for r in events[:5]] ==
                    ["CardLockon", "ChainSet", "ChainRun", "ChainStep", "CardMove"]
                    and not self.public.chain and not getattr(self.public, "resolving", 0)
                    and events[1][1:] == events[2][1:] and events[1][3] == 1 and events[1][4]
                    and events[3][1:3] == events[1][1:3] and not events[3][3] and events[3][4]
                    and (events[3][4] == events[1][4] or self.first(events[1][4]) == events[3][4])
                    and events[4][4] == card and place(events[4][2]) == (p, z, len(pile)-1)):
                return self.marked_exit(p, card, pile, events[4:], packet, serials)
            return None
        size = len(pile)-int(leave)
        if lock:
            link = self.arrival_link(packet, events[1])
            if not link or link.get("targets") != [[p, z, size-1]]:
                return None
        proof = self.arrival_board(packet, p, z, size)
        if not proof:
            return None
        visible, marks = proof
        marked = {i: value for i, value in marks.items() if visible[i] == card}
        old = {u: serials.get(u) for u in pile if self.card(u) == card}
        if (not marked or len(set(old.values())) != len(old) or not all(old.values())
                or not set(marked.values()) <= set(old.values())):
            return None
        # For a move there must be a single missing arrival. For a
        # target the last slot itself carries the selected arrival.
        if leave:
            missing = set(old.values()) - set(marked.values())
            if len(missing) != 1:
                return None
            entry = missing.pop()
        else:
            entry = marked.get(size-1)
        uid = next((u for u in old if old[u] == entry), None)
        if not uid or z == OUT and self.up(p, pile.index(uid)) != (b >> 14 & 1 if leave else 1):
            return None
        after = [u for u in pile if u != uid] + ([uid] if lock else [])
        if (len(after) == size and all(self.card(u) == visible[i] for i, u in enumerate(after))
                and all(serials.get(after[i]) == value for i, value in marks.items())):
            return uid

    def copies(self, xs, picks):
        """Of several copies of a card in a pile those are picked whose going leaves the others where the rows after that find them: the log names the
        place of the one that goes only after it has been put on the pile's end."""
        out = list(picks)
        bound = set(piles.moving_instances(self).values())
        serials = getattr(getattr(self, "seat", None), "pile_entry", {})
        batch = None
        if len(out) > 1 and serials and self.next < len(self.asked) and self.cursor < len(self.want):
            q = self.asked[self.next]
            rows = self.want[self.cursor:q["end"]]
            if (len(rows) == len(out)+1 and rows[0][0] == "CardLockon" and not rows[0][3]
                    and all(row[:4] == rows[0][:4] for row in rows[:-1])
                    and all(len(x) == 3 for x in xs)):
                if entries := self.entry_targets(xs, rows[:-1], [xs[i][1] for i in out]):
                    return entries
            if (len(rows) >= len(out) and q.get("said") and len(set(out)) == len(out)
                    and all(r[0] == "CardMove" and r[4] == xs[i][0] and place(r[2])[1] == xs[i][2]
                            for r, i in zip(rows, out))):
                batch = rows, q["said"][0]
        for n, m in enumerate(picks):
            card, uid, z = xs[m][:3]
            same = [k for k, x in enumerate(xs) if x[0] == card and x[2] == z and (k == m or k not in out)]
            if z not in (GRAVE, OUT, EXTRA) or not card or not uid or len(same) < 2:
                continue
            if (z == EXTRA and self.cursor < len(self.want) and self.want[self.cursor][0] == "CardLockon"
                    and self.want[self.cursor][3] == 2 and uid in self.public.shown[EXTRA][uid & 1]):
                continue
            p = next((p for p in (0, 1) if uid in self.pile(p, z)), None)
            pile = self.pile(p, z) if p is not None else []
            same = [k for k in same if xs[k][1] in pile]
            names = [self.card(u) for u in pile]
            if len(same) < 2:
                continue
            if len(out) == 1 and (index := piles.departing_copy(self, p, z, card, pile, xs, same)) is not None:
                self.stats["copy bound to its public departure"] += 1
                return [index]
            # Only unidentified copies need the historical ordering rules.
            # A later tie-break may never replace an identified instance.
            if uid in bound:
                continue
            same = [k for k in same if xs[k][1] not in bound]
            if len(same) < 2:
                continue
            identified = self.entry_copy(p, z, card, pile) if len(picks) == 1 else None
            if batch and z == GRAVE and place(batch[0][n][2])[0] == p:
                identified = self.marked_exit(p, card, pile, *batch, serials)
            if identified:
                hits = [k for k in same if xs[k][1] == identified]
                if hits and not any(j != n and xs[k][1] == identified for j, k in enumerate(out)):
                    out[n] = hits[0]
                    self.stats["copies bound by disclosed pile entry"] += 1
                    continue
            if z == OUT:
                # Selection promotes a card to the last slot. Its old
                # index is lost, but the move still reports the source
                # orientation, including for a card under an Xyz monster.
                moved = [r for r in itertools.takewhile(lambda r: r[0] == "CardMove", self.want[self.cursor:])
                         if r[4] == card and place(r[2])[:2] == (p, OUT)]
                if len(moved) == 1:
                    face = moved[0][2] >> 14 & 1
                    matching = [k for k in same if self.up(p, pile.index(xs[k][1])) == face]
                    if len(matching) == 1:
                        out[n] = matching[0]
                        self.stats["banished copies identified by exit face"] += 1
                        continue
            gone = self.departed_copy(p, z, card, names)
            if gone is not None:
                hit = next((i for i in same if xs[i][1] == pile[gone]), None)
                if hit is not None:
                    out[n] = hit
                    self.stats["copies identified by surviving order"] += 1
                    continue
            if (target := self.interrupted_target(p, z, card)) is not None:
                hit = next((i for i in same if xs[i][1] == target), None)
                if hit is not None:
                    out[n] = hit
                    self.stats["copies identified by interrupted target"] += 1
                    continue
            if z == GRAVE:
                old = self.shifted_grave_copy(p, card, names, self.want[self.cursor:])
                if old is not None:
                    hit = next((i for i in same if xs[i][1] == pile[old]), None)
                    if hit is not None:
                        out[n] = hit
                        self.stats["copies identified by a later grave position"] += 1
                        continue
            if z == GRAVE and len(picks) == 1 and (direct := self.ritual_copy(p, card, pile)) is not None:
                hit = next((i for i in same if xs[i][1] == direct), None)
                if hit is not None:
                    out[n] = hit
                    self.stats["ritual copies identified by successive summons"] += 1
                    continue
            score = {k: self.misplaced(p, z, card, names, pile.index(xs[k][1])) for k in same}
            # A pile does not reveal which identical copy left it. For a
            # return to hand/deck keep any properly summoned copy available
            # for a later revival when both give the same public ordering.
            moving = next((r for r in self.rows() if r[0] == "CardMove" and r[4] == card and place(r[2])[:2] == (p, z)), None)
            if (z == GRAVE and moving and place(moving[3])[1] in (HAND, DECK, OUT)
                    and (card in EXTRA_MONSTERS or self.kind(card)[0] in (4, 5, 38, 47, 52, 53))):
                summoned = {u for r, u in zip(self.want[:self.cursor], self.uids) if r[0] == "RunSpSummon" and r[4] == card}
                score = {k: (v, xs[k][1] in summoned) for k, v in score.items()}
            rest = itertools.takewhile(lambda r: r[0] != "TurnChange", self.want[self.cursor:])
            needed = any(r[0] == "CardHappen" and r[4] == card and place(r[1])[:2] == (p, z) for r in rest)
            if z == GRAVE and moving and place(moving[3])[1] == OUT and (moving[1] >> 24 & 1 or needed):
                # Copies sent this turn can still be needed at the end
                # of the turn. Pay with the earlier copy if interchangeable.
                start = next((i for i in range(self.cursor-1, -1, -1) if self.want[i][0] == "TurnChange"), 0)
                recent = {self.uids[i] for i in range(start, self.cursor)
                          if self.want[i][0] == "CardMove" and place(self.want[i][3])[:2] == (p, z)}
                score = {k: (v, xs[k][1] in recent) for k, v in score.items()}
            if (moving or self.cursor < len(self.want) and self.want[self.cursor][0] == "CardLockon") and (required := self.pending_sources(p, z, card)):
                score = {k: (xs[k][1] in required, v) for k, v in score.items()}
            if m in score and min(score.values()) < score[m]:
                out[n] = min(same, key=lambda k: score[k])
                self.stats["another copy by the later places"] += 1
        return out

    def misplaced(self, p, z, card, names, i):
        """How many rows to come name a place of the pile where another card would lie, if the copy at i is the one that goes next."""
        xs, one, bad = [[x] for x in names], None, 0
        one = xs[i]
        at = lambda k: 0 <= k < len(xs) and xs[k][0]
        rows = self.rows(150)
        promoted = bool(rows and rows[0][:4] == ["CardLockon", p, (len(xs)-1) << 8 | z, 0]
                        and (move := self.paired(self.cursor)) and self.want[move][4] == card)
        if promoted:
            # A target is already on top when another link takes a
            # different object from the middle of the pile.
            xs.append(xs.pop(i))
        for n, (view, a, b, c, cid) in enumerate(rows):
            if view == "CardMove":
                frm, to = place(b), place(c)
                if frm[:2] == (p, z):
                    if one and cid == card:
                        xs = [x for x in xs if x is not one]
                        one = None
                    elif at(frm[2]) == cid:
                        xs.pop(frm[2])
                    else:
                        k = next((k for k in range(len(xs) - 1, -1, -1) if at(k) == cid), None)
                        # A later cost promotes the chosen object just
                        # before moving it. The reported top index is
                        # then no evidence against the earlier choice.
                        if not (a >> 24 & 1 and frm[2] == len(xs) - 1 and k is not None):
                            bad += 1
                        if k is not None:
                            xs.pop(k)
                if to[:2] == (p, z):
                    xs.insert(min(to[2], len(xs)), [cid])
            elif promoted and one and view == "CardHappen" and place(a)[:2] == (p, z):
                src = next((k for k in reversed(range(len(xs))) if at(k) == cid and xs[k] is not one), None)
                if src is not None:
                    xs.append(xs.pop(src))
            elif not one and (
                view == "CardLockon" and (a & 1, b & 255) == (p, z) or view == "CardHappen" and place(a)[:2] == (p, z)
            ):  # one that is aimed at or used is put on the end first: which one it was the next move from there names
                card = (
                    cid or next((r[4] for r in rows[n : n + 16] if r[0] == "CardMove" and place(r[2]) == (p, z, b >> 8)), 0)
                    if view == "CardLockon"
                    else cid
                )
                k = next((k for k in range(len(xs) - 1, -1, -1) if card and at(k) == card), None)
                if k is None:
                    break
                xs.append(xs.pop(k))
        return bad

    def picked(self, why):
        """The places he picked already for the question that is asked on."""
        out = []
        for p in reversed(self.stack):
            if p.why != why or p.cursor != self.cursor:
                break
            out += [call[1:4] for call in p.ways[p.n - 1] if call[0] == "DuelComDoCommand" and call[-1] == 12]
        return out

    def counter_quantity(self, *, offered=True):
        """Bind a numeric payment only to consecutive removals on public
        cards. The current link and the observed balances must agree."""
        if (not self.cursor or self.next >= len(self.asked) or self.public.resolving):
            return None
        if offered:
            dialog = self.waiting
            if (not dialog or len(dialog) != 5 or dialog[:3] != ("RunDialog",13,317)
                    or dialog[4] != self.him or type(dialog[3]) is not int or dialog[3] & 65535 != 318):
                return None
            spec = dialog[3]
            low, step, high = spec >> 16 & 15, spec >> 20 & 15 or 1, spec >> 24 & 255
        q = self.asked[self.next]
        end = q["end"]
        if not (self.cursor+1 < end <= len(self.want)) or not q.get("said"):
            return None
        if self.want[self.cursor][0] != "ManaSet":
            return None
        source = self.want[self.cursor-1]
        p, z, i = place(source[1])
        active = self.public.activating or {}
        if (source[0] != "CardHappen" or p != self.him or z >= HAND or i or not source[1] >> 14 & 1
                or source[2] != source[4] or not source[4] or not source[3] >> 16 or not active.get("uid")
                or active["uid"] != self.uid(p,z,0) or self.card(active["uid"]) != source[4]
                or (active.get("player"),active.get("zone"),active.get("card"),active.get("effect")) !=
                   (p,z,source[4],source[3] >> 16)):
            return None
        number = len(self.public.chain)+1
        if self.want[end-1] != ["ChainSet",p*257,z,number,source[4]]:
            return None
        packet = q["said"][0]
        facts, board = packet["facts"], packet.get("frame",{}).get("board",{})
        field, counts = facts.get("field"), board.get("counts")
        if (not isinstance(field, list) or not all(isinstance(v,dict) for v in field)
                or board.get("my_player") != self.me or not isinstance(board.get("cards"), list)
                or not isinstance(counts,list) or len(counts) != 2 or not isinstance(counts[p],list)
                or len(counts[p]) < HAND):
            return None
        chain = facts.get("chain", ())
        if (not isinstance(chain,list) or len(chain) != number or not isinstance(chain[-1],dict)
                or not all(chain[-1].get(k) == v for k,v in
                dict(number=number, player=p, zone=z, card=source[4], effect=source[3] >> 16,
                     now=[p,z,0],state=0).items())):
            return None
        for expected, (prior, observed) in enumerate(zip(self.public.chain, chain[:-1]), 1):
            if (not isinstance(observed,dict) or prior.get("number") != expected
                    or any(key not in prior or prior[key] != observed.get(key)
                           for key in ("number","state","player","zone","card","effect"))):
                return None
        origin = [x for x in board["cards"] if isinstance(x,dict) and (x.get("player"),x.get("locate")) == (p,z)]
        if (len(origin) != 1 or type(counts[p][z]) is not int or counts[p][z] < 1
                or origin[0].get("index") != 0 or origin[0].get("face_up") is not True
                or origin[0].get("card_id") != source[4] or not self.e("DuelGetCardFace",p,z,0) & 255):
            return None
        spent = collections.Counter()
        for view, addr, delta, spec, mid in self.want[self.cursor:end-1]:
            if (view != "ManaSet" or addr & 255 != p or not 0 <= addr >> 8 < HAND
                    or delta != -1 or spec >> 16 != 1 or not 0 <= spec & 65535 < d.COUNTERS or mid):
                return None
            spent[addr >> 8,spec & 65535] += 1
        if len({kind for _,kind in spent}) != 1:
            return None
        for (zone,kind), amount in spent.items():
            uid = self.uid(p,zone,0)
            seen = [x for x in board["cards"] if isinstance(x,dict)
                    and (x.get("player"),x.get("locate")) == (p,zone)]
            shown = [x for x in field if x.get("at") == [p,zone]]
            if (not uid or type(counts[p][zone]) is not int or counts[p][zone] < 1
                    or len(seen) != 1 or seen[0].get("face_up") is not True or seen[0].get("index") != 0
                    or not seen[0].get("card_id") or self.card(uid) != seen[0]["card_id"]
                    or len(shown) != 1 or not self.e("DuelGetCardFace",p,zone,0) & 255):
                return None
            current = self.e.basic(p,zone,0)
            counters = shown[0].get("counters")
            if (not isinstance(current,(tuple,list)) or not current or type(current[0]) is not int or current[0] <= 0
                    or shown[0].get("current_id") != current[0] or not isinstance(counters,dict)
                    or kind in counters and str(kind) in counters):
                return None
            value = counters.get(str(kind),counters.get(kind,0))
            if (type(value) is not int or value < 0
                    or self.e("DuelGetThisCardCounter",p,zone,kind) != amount + value):
                return None
        paid = sum(spent.values())
        if offered and (paid < low or paid > high or (paid - low) % step):
            return None
        return paid

    def counter_payment(self, there, taken):
        """Several units can be removed from the same card. A battle
        replacement collects the answers before publishing the removals."""
        if self.next >= len(self.asked):
            return None
        end = self.asked[self.next]["end"]
        if self.cursor >= end:
            return None
        battle = self.want[self.cursor][0] == "BattleRun"
        start = self.cursor + battle
        if battle and start < end and self.want[start][0] == "LifeDamage":
            # A destruction replacement can collect its counters before
            # the engine publishes battle damage and then the payments.
            _, player, change, flags, card = self.want[start]
            if (player not in (0,1) or change >= 0 or flags != 257 or card
                    or self.want[self.cursor][player+1] != -change
                    or start+1 >= end or self.want[start+1] != ["LifeDamage",player,change,256,0]):
                return None
            start += 2
        if start >= end or self.want[start][0] != "ManaSet" or self.want[start][2] != -1:
            return None
        hint = self.public.said or {}
        mix = hint.get("mix", ())
        if (hint.get("text") != 1 or len(mix) != 2 or mix[0] != [1, 284]
                or len(mix[1]) != 2 or mix[1][0] != 8):
            return None
        amount = mix[1][1]
        if amount <= len(taken) or start + amount > end:
            return None
        # Only this public interval is evidence. Check the requested
        # count and one boundary, independent of rows()'s lookahead.
        stop = start + amount
        if stop < end and self.want[stop][0] == "ManaSet" and self.want[stop][2] == -1:
            return None
        costs = self.want[start:stop]
        if len(costs) != amount or any(r[0] != "ManaSet" or r[2] != -1 for r in costs):
            return None
        if len({r[3] for r in costs}) != 1:
            return None
        kind = costs[0][3]
        if kind >> 16 == 1:
            kind &= 65535
        slots = [(address & 255,address >> 8,0) for _,address,_,_,_ in costs]
        if (not 0 <= kind < d.COUNTERS or any(p != self.him or not 0 <= z < HAND for p,z,_ in slots)
                or slots[:len(taken)] != list(reversed(taken))):
            return None
        # Only remaining slots must still be offered. A paid-out source
        # may disappear from the menu while the other units are chosen.
        remaining = slots[len(taken):]
        for slot, count in collections.Counter(remaining).items():
            if there.get(slot) != slot or self.e("DuelGetThisCardCounter", *slot[:2], kind) < count:
                return None
        return there[remaining[0]]

    def replacement_target(self, subject, rows, left):
        """An unnumbered effect is applied by the source. The following
        field highlight identifies the chosen monster independently."""
        if len(rows) < 2:
            return None
        source, mark = rows[:2]
        if (source[0] != "CardHappen" or source[1] >> 14 & 1 or source[3] >> 16
                or not subject or source[4] != subject or mark[0] != "CardLockon"
                or mark[3] != 1 or not 0 <= mark[2] < 7):
            return None
        slot = mark[1] & 1, mark[2], 0
        return slot if slot in left else None

    def announced_target(self, rows, there):
        """Match a single field target recorded immediately before a
        link. If absent from the local choices, correct the preceding
        activation instead of selecting unrelated zones."""
        if not rows:
            return None
        lock = rows[0]
        active = self.public.activating
        if lock[0] == "ChainSet":
            # A mandatory targeting step would publish a lock before
            # ChainSet. This optional effect did not reach that step.
            if (active and active["player"] == self.him == lock[1] & 1
                    and active["card"] == lock[4] and active["zone"] == lock[2]
                    and [1, 278] in (self.public.said or {}).get("mix", [])
                    and self.next < len(self.asked) and self.cursor < self.asked[self.next]["end"]):
                return []
            return None
        if (len(rows) < 2 or lock[0] != "CardLockon" or lock[3] or not 0 <= lock[2] < HAND
                or rows[1][0] != "ChainSet"):
            return None
        target = lock[1] & 1, lock[2], 0
        if target in there:
            return [[("DuelComDoCommand", *there[target], 12)]]
        link = rows[1]
        if (active and active["player"] == self.him == link[1] & 1 and active["card"] == link[4]
                and active["zone"] == link[2] < HAND and self.next < len(self.asked)
                and self.cursor + 2 <= self.asked[self.next]["end"]):
            source = self.him, active["zone"], 0
            if self.uid(*source) == active["uid"] and self.card(active["uid"]) == active["card"]:
                self.missing = source, (3,), active["card"], 0
                return []

    def detached_materials(self, items, count):
        """Map sequential Xyz costs back to the original selection list.

        A material's public depth is its position after prior detachments.
        The selectable rows still refer to the UIDs at the start of the
        payment. Entry zero in the engine pile is the host monster.
        """
        if count < 1 or count > len(items) or self.next >= len(self.asked):
            return None
        end = self.cursor + count
        if end > self.asked[self.next]["end"] or end > len(self.want):
            return None
        host, chosen = None, []
        for view, flags, src, dest, name in self.want[self.cursor:end]:
            player, zone, depth = place(src)
            if (view != "CardMove" or not name or not flags >> 24 & 1 or flags >> 16 & 255
                    or zone >= 7 or not depth or place(dest)[1] not in (GRAVE, OUT)):
                return None
            if host is None:
                host = player, zone
                remaining = list(self.pile(*host))
            if host != (player, zone) or depth >= len(remaining):
                return None
            uid = remaining.pop(depth)
            matches = [i for i, item in enumerate(items) if item[1] == uid]
            if not uid or len(matches) != 1 or matches[0] in chosen:
                return None
            row = matches[0]
            if items[row][0] != name or items[row][2] != zone:
                return None
            chosen.append(row)
        return chosen

    def variable_detach(self, items, low, high):
        """A variable Xyz cost ends before the first target, or the link
        itself. The high bound is not the number of cards actually used."""
        return self.detach_cost(items,low,high,self.public.said)

    def detach_cost(self, items, low, high, hint):
        """Use the current hint, or the observed hint before the menu opens."""
        active, p = self.public.activating, self.him
        if (not active or active["player"] != p or not 0 <= active["zone"] < 7
                or not active["effect"] or self.public.resolving or self.public.locked
                or hint != dict(text=386,mix=[]) or not self.cursor
                or self.next and self.asked[self.next-1]["end"] >= self.cursor
                or self.next >= len(self.asked) or not 1 <= low < high <= len(items)):
            return None
        z, uid, card = active["zone"], active["uid"], active["card"]
        host = self.pile(p,z)
        if (not host or not uid or not card or host[0] != uid or self.card(uid) != card
                or not self.e("DuelGetCardFace",p,z,0) & 255
                or len(set(host)) != len(host) or not all(host)
                or len({u for _,u,_ in items}) != len(items)
                or any(u not in host[1:] or zone != z or self.card(u) != mid for mid,u,zone in items)):
            return None
        end = self.asked[self.next]["end"]
        previous = self.want[self.cursor-1]
        if (end > len(self.want) or previous[0] != "CardHappen" or place(previous[1]) != (p,z,0)
                or not previous[1] >> 14 & 1 or previous[2:] != [card,active["effect"] << 16,card]):
            return None
        n = self.cursor
        destinations = {}
        while n < end and self.want[n][0] == "CardMove":
            _, flags, source, dest, mid = self.want[n]
            owner, pile, index = place(dest)
            if (flags != 1 << 24 or not mid or place(source)[:2] != (p,z) or not place(source)[2]
                    or pile not in (GRAVE,OUT) or not dest >> 14 & 1
                    or index != len(self.pile(owner,pile)) + destinations.get((owner,pile),0)):
                return None
            destinations[owner,pile] = destinations.get((owner,pile),0)+1
            n += 1
        count = n - self.cursor
        while n < end and self.want[n][0] == "CardLockon" and self.want[n][3] == 0:
            n += 1
        if (not low <= count <= high or n >= end
                or self.want[n] != ["ChainSet",p*257,z,len(self.public.chain)+1,card]):
            return None
        indices = self.detached_materials(items,count)
        if indices and all(items[i][1] & 1 == self.want[self.cursor+j][3] & 1 for j,i in enumerate(indices)):
            return indices

    def overlay_member(self, subject, rows, left, taken):
        """The public material moves identify the whole group, in field
        order. A source that applies an effect during the procedure must
        be picked while the remaining material can still be selected."""
        if not taken or not rows or (self.public.said or {}).get("text") != 385:
            return None
        source = rows[0] if rows[0][0] == "CardHappen" else None
        start = int(source is not None)
        moves = list(itertools.takewhile(
            lambda r: r[0] == "CardMove" and not r[1] >> 16 & 255 and place(r[3])[2], rows[start:]))
        if len(moves) <= len(taken) or start + len(moves) >= len(rows):
            return None
        summon = rows[start + len(moves)]
        if (summon[0] != "CardMove" or summon[1] >> 16 & 255 != 3 or summon[4] != subject
                or place(summon[2])[1] != EXTRA):
            return None
        owner, zone, depth = place(summon[3])
        if depth or zone >= 7:
            return None
        group = {}
        for i, move in enumerate(moves, 1):
            slot = place(move[2])
            if (slot in group or slot[1] >= 7 or slot[2] or place(move[3]) != (owner, zone, i)):
                return None
            group[slot] = move[4]
        if not set(taken).issubset(group):
            return None
        remaining = set(group).difference(taken)
        if len(remaining) == 1:
            slot = next(iter(remaining))
            return slot if slot in left else None
        if source and not source[3] >> 16 and not source[1] >> 14 & 1:
            slot = place(source[1])
            if slot in remaining and slot in left and source[4] and source[4] == group[slot]:
                return slot

    def tribute_placement(self):
        """The pending placement must still belong to the same hand
        card or public grave stay that initiated the command."""
        p,at = self.him,self.cursor
        if (not self.waiting or self.waiting[:2]!=("WaitInput",7) or self.waiting[3:]!=(-1,p)
                or not self.waiting[2] or not 0<at<=len(self.want)
                or self.want[at-1][:2]!=["CardMove",8<<16] or self.public.chain or self.public.resolving):
            return None
        if self.next>=len(self.asked) or not at<self.asked[self.next]["end"]<=len(self.want):
            return False
        following = self.want[at+1:min(at+3,self.asked[self.next]["end"])]
        paid = paid_hand_action(self.want[at],p,following,question=self.asked[self.next],history=self.want)
        if paid is None:
            grave = piles.paid_grave_action(self,at,self.asked[self.next])
            if not grave:
                return grave
            src,dst,unit = grave
            if piles.current(self,at)!=unit or self.uid(*src)!=unit:
                return False
        elif paid:
            src,dst,_ = paid
        else:
            return False
        mid = self.want[at][4]
        uid = self.uid(*src)
        if (uid!=self.waiting[2] or mid and self.card(uid)!=mid or self.e.waiting!=self.waiting
                or not self.e("DuelComGetCommandMask",*dst)&d.TARGET):
            return False
        return dst

    def single_tribute(self, slots):
        """A released monster followed immediately by the public
        Normal Summon it paid for identifies one command."""
        p,at = self.him,self.cursor
        if (self.next >= len(self.asked) or at+4 > self.asked[self.next]["end"]
                or self.public.chain or self.public.activating
                or ROLE.get((self.public.said or {}).get("text")) != 8):
            return None
        cost,move,summon,success = self.want[at:at+4]
        owner,z,i = slot = place(cost[2])
        hand,zone,index = place(move[2])
        dest = place(move[3])
        if (cost[:2] != ["CardMove",8<<16] or not cost[4] or slot not in slots
                or owner!=p or z>=7 or i or cost[2]>>14 not in (1,3)
                or self.e("DuelGetCardNum",p,z)!=1 or not self.e("DuelGetCardFace",*slot)&255
                or cost[3] != 1<<14 | self.e("DuelGetCardNum",p,GRAVE)<<6 | GRAVE<<1 | p
                or move[:2] != ["CardMove",2<<16] or not move[4] or (hand,zone)!=(p,HAND)
                or index >= self.e("DuelGetCardNum",p,HAND)
                or dest[0]!=p or dest[1]>=7 or dest[2] or move[3]>>14 not in (1,3)
                or dest!=slot and self.e("DuelGetCardNum",p,dest[1])
                or summon != ["RunSummon",move[3],0,0,move[4]]
                or success != ["CutinSuccess",p,0,0,move[4]]):
            return None
        payer,called = self.uid(*slot),self.uid(p,HAND,index)
        if (payer and called and payer!=called and payer&1 == p and called&1 == p
                and self.card(payer)==cost[4] and self.card(called)==move[4]
                and self.whose(at)==payer and self.whose(at+1)==called):
            return slot

    def reserved_set(self):
        """A card set from the deck may be turned up to show what
        was selected. Use its unique reserved simulator copy. After
        shuffling, the client cannot identify the physical deck slot."""
        p,at = self.him,self.cursor
        if (at < 2 or self.next>=len(self.asked) or not at+7 <= self.asked[self.next]["end"] <= len(self.want)
                or self.public.said != dict(text=54,mix=[])
                or not (link := piles.resolving_link(self.public,p))):
            return None
        move,placed,up,shown,down,shuffle,end = self.want[at:at+7]
        mid,zone = shown[4],placed[2]
        if (not mid or not 7 <= zone <= 11
                or self.want[at-2:at] != [["ChainRun",*link],["ChainStep",p*257,link[1],0,link[3]]]
                or not self.uids[at-2] or self.public.chain[link[2]-1].get("uid") != self.uids[at-2]
                or move != ["CardMove",11<<16,p | DECK<<1,p | zone<<1,0]
                or placed != ["CardSet",p,zone,0,0] or up != ["CardFlipTurn",p|zone<<1|1<<14,1,4,mid]
                or shown != ["CardLockon",p,zone,2,mid] or down != ["CardFlipTurn",p|zone<<1,0,4,0]
                or shuffle != ["DeckShuffle",p,0,0,0] or end != ["ChainEnd",*link]
                or self.book.card(at)[0] != mid or self.public.shown[DECK][p] or self.reserved_order()):
            return None
        deck = self.pile(p,DECK)
        reserved = self.held_by_row.get(at)
        if (reserved and reserved in self.held and reserved in deck and self.card(reserved) == mid
                and reserved&1 == p and self.whose(at) in (0,reserved)
                and len(deck) == self.e("DuelGetCardNum",p,DECK) and all(deck)
                and len(deck) == len(set(deck)) and self.uids[at-2] not in deck):
            # A blocked destination contradicts this observed placement.
            # It cannot be replaced with another selectable zone.
            return False if self.e("DuelGetCardNum",p,zone) else (reserved,mid)

    def deck_placement(self):
        """A single public deck-to-field move binds both the selected
        list entry and its destination. An unobserved slot is not a name."""
        p,at = self.him,self.cursor
        if (self.next>=len(self.asked) or at<2 or at+3>self.asked[self.next]["end"]
                or (self.public.said or {}).get("text")!=450):
            return None
        move,shuffle,end = self.want[at:at+3]
        link = piles.resolving_link(self.public,p)
        owner,z,i = slot = place(move[3])
        mid = move[4]
        if (not link or move[:3] != ["CardMove",13<<16,p|DECK<<1] or not mid
                or owner!=p or not 7<=z<HAND or i or move[3]>>14 != 1
                or self.e("DuelGetCardNum",p,z) or shuffle!=["DeckShuffle",p,0,0,0]
                or end!=["ChainEnd",*link] or self.want[at-2]!=["ChainRun",*link]
                or self.want[at-1]!=["ChainStep",link[0],link[1],0,link[3]]
                or not self.uids[at-2] or self.public.chain[link[2]-1].get("uid")!=self.uids[at-2]):
            return None
        if not (chosen:=self.announced_deck_copy(mid)):
            return None
        return chosen,mid,slot

    def announced_deck_copy(self,mid):
        """This name has already been disclosed at the public exit.
        Never interpret the address in the log as the hidden deck order."""
        p,at = self.him,self.cursor
        deck = self.pile(p,DECK)
        ids = [u for u in deck if u and self.card(u)==mid]
        if (len(deck)!=self.e("DuelGetCardNum",p,DECK) or len(ids)!=1
                or ids[0]&1!=p or ids[0] not in self.held or ids[0]==self.uids[at-2]
                or not all(deck) or len(set(deck))!=len(deck) or self.whose(at) not in (0,ids[0])):
            return None
        return ids[0]

    def deck_activation(self,uid):
        """After a deck selection the card can go to hand or be activated
        directly. Bind only the latter to its matching public declaration."""
        p,at = self.him,self.cursor
        if (not uid or self.waiting!=("RunDialog",3,1,uid,p) or self.e.waiting!=self.waiting
                or self.next>=len(self.asked) or at<2 or not at+4<=self.asked[self.next]["end"]<=len(self.want)
                or not (link:=piles.resolving_link(self.public,p))):
            return False
        move,announce,shuffle,end = self.want[at:at+4]
        addr,mid = move[3:]
        player,z,depth = place(addr)
        if (not mid or move[:3]!=["CardMove",0,p|DECK<<1] or player!=p or not 7<=z<=11 or depth
                or addr>>14!=1 or self.e("DuelGetCardNum",p,z)
                or self.uids[at-2]!=uid or self.public.chain[link[2]-1].get("uid")!=uid
                or self.card(uid)!=link[3] or self.want[at-2]!=["ChainRun",*link]
                or self.want[at-1]!=["ChainStep",link[0],link[1],0,link[3]]
                or self.e.dialog()["mix"]!=[[1,191],[d.INS_CARD,mid]]
                or announce!=["CardHappen",addr,mid,0,mid] or shuffle!=["DeckShuffle",p,0,0,0]
                or end!=["ChainEnd",*link] or not (chosen:=self.announced_deck_copy(mid))
                or self.held_by_row.get(at)!=chosen or not self.stack):
            return False
        prev = self.stack[-1]
        if (prev.why!=f"RunList {p} 6" or prev.cursor!=at or prev.next!=self.next
                or prev.waiting!=("RunList",p,6,0,p) or not 0<prev.n<=len(prev.ways)
                or prev.offer.count(chosen)!=1):
            return False
        index = prev.offer.index(chosen)
        if prev.ways[prev.n-1]!=[("DuelListSetCardExData",index,1),("DuelListSetIndex",index)]:
            return False
        q = self.asked[self.next]
        if not q.get("said"):
            return False
        packet = q["said"][0]
        f,board = packet["facts"],packet["frame"]["board"]
        base = f.get("log_at")
        tail = self.want[at+4:q["end"]]
        if (board.get("my_player")!=self.me or f.get("ask")!=q["ask"]
                or type(base) is not int or not 0<=base<=at or f.get("log")!=self.want[base:q["end"]]
                or not self.same_monster(tail,(p,z))
                or board["counts"][p][DECK]!=len(self.pile(p,DECK))-1
                or any(x[0]=="CardMove" and (p,DECK) in (place(x[2])[:2],place(x[3])[:2]) for x in tail)
                or not declared.open_copy(board,(p,z,0),mid) or board["counts"][p][z]!=1):
            return False
        n = link[2]
        chain = f.get("chain")
        if not isinstance(chain,list):
            return False
        live = declared.snapshot([end,*tail],self.public.chain[:n])
        if live is None:
            return False
        if live:
            live.extend(declared.receipt(self.public.chain[n:]))
        active = [r[2] for r in live if r[4]==1]
        return live==declared.receipt(chain) and active==([f["resolving"]] if f.get("resolving") is not None else [])

    def tribute_member(self, rows, left, taken):
        """A released Xyz monster drops its materials before the next
        Tribute. None of those movements is another Tribute selection."""
        if not taken or ROLE.get((self.public.said or {}).get("text")) != 8:
            return None
        releases = []
        for row in rows:
            if row[0] != "CardMove":
                break
            source = place(row[2])
            if row[1] >> 16 & 255 == 8 and source[1] < 7 and not source[2]:
                releases.append(source)
            elif not (releases and source[:2] == releases[-1][:2] and source[2] and not row[1] >> 16 & 255):
                break
        if len(releases) > len(taken) and set(taken) == set(releases[:len(taken)]):
            slot = releases[len(taken)]
            if slot in left:
                return slot

    def synchro_tuner(self, subject, rows, left):
        """Field movements use zone order. A non-Tuner which can fill
        either role could consume the Tuner slot. Bind the sole printed
        Tuner first if the public group and the actual menu agree."""
        if subject not in SYNCHROS:
            return None
        group = list(itertools.takewhile(lambda r: r[0] == "CardMove" and r[1] >> 16 & 255 == 0
                                         and r[4] and place(r[2])[1] < 7 and not place(r[2])[2]
                                         and place(r[3])[1] in (GRAVE, OUT), rows))
        if (len(group) < 2 or len(group) == len(rows) or self.next >= len(self.asked)
                or self.cursor + len(group) >= self.asked[self.next]["end"]):
            return None
        summon = rows[len(group)]
        if (summon[0] != "CardMove" or summon[1] >> 16 & 255 != 3 or summon[4] != subject
                or place(summon[2])[:2] != (self.him, EXTRA)):
            return None
        tuners = [r for r in group if r[4] in TUNERS]
        if len(tuners) == 1:
            slot = place(tuners[0][2])
            if slot in left and self.card(self.uid(*slot)) == tuners[0][4]:
                return slot

    def synchro_group(self, subject, rows, left, taken, ends):
        """Use the public material exits and the current selection mask.

        A monster may become a Tuner, or a printed Tuner may count as a
        non-Tuner. Only the first selection assigns the Tuner role. Never
        pay an unrelated monster to complete a publicly identified group.
        """
        if (not subject or subject not in SYNCHROS or len(rows) < 5
                or self.next >= len(self.asked)):
            return None
        group = list(itertools.takewhile(lambda r: r[:2] == ["CardMove", 0], rows))
        size = len(group)
        if (not 2 <= size <= 7 or len(rows) < size + 3
                or self.asked[self.next]["end"] < self.cursor + size + 3):
            return None
        move, summon, success = rows[size:size + 3]
        target, zone, depth = place(move[3])
        if (move[0] != "CardMove" or move[1] >> 16 & 255 != 3 or move[4] != subject
                or place(move[2])[:2] != (self.him, EXTRA) or target != self.him or zone >= 7 or depth
                or summon != ["RunSpSummon", move[3], 0, 0, subject]
                or success[0] != "CutinSuccess" or success[1] & 1 != self.him or success[3:] != [0x805, subject]):
            return None
        slots = {}
        for r in group:
            slot = place(r[2])
            p, z, i = slot
            if (r[0] != "CardMove" or r[1] or not r[4] or not r[2] >> 14 & 1
                    or p != self.him or z >= 7 or i or place(r[3])[1] not in (GRAVE, OUT)
                    or self.card(self.uid(*slot)) != r[4]):
                return None
            slots[slot] = self.uid(*slot)
        if (len(slots) != size or not all(slots.values()) or len(set(slots.values())) != size
                or len(set(taken)) != len(taken) or not set(taken) <= slots.keys()):
            return None
        if len(taken) == size:
            return ends
        available = [slot for slot in slots if slot in left and slot not in taken]
        if not taken:
            tuners = [slot for slot in available if self.e("DuelIsThisTunerMonster", *slot[:2]) & 255]
            # Only a choice of roles can change which other materials
            # remain eligible. Public movement order breaks ties.
            if tuners:
                return [[("DuelComDoCommand", *slot, 12)] for slot in tuners]
        return [[("DuelComDoCommand", *slot, 12)] for slot in available[:1]]

    def ritual_pile(self, subject, rows, left, taken):
        """An Equip leaves with the Tributed monster. The remaining
        payment comes from the Graveyard. Open the pile, leaving the
        choice among same-name copies to the actual list.
        """
        pile = self.him, GRAVE
        header = (*pile, -1)
        if (not subject or header not in left or len(taken) != 1 or len(rows) < 7 or self.next >= len(self.asked)
                or self.asked[self.next]["end"] < self.cursor + 7 or not self.public.resolving):
            return None
        release, equip, banish, move, summon, success, end = rows[:7]
        target, zone, depth = place(move[3])
        if (any(r[0] != "CardMove" or not r[4] for r in rows[:4])
                or [r[1] for r in rows[:4]] != [8 << 16, 6 << 16, 0, 3 << 16]
                or move[4] not in RITUAL_MONSTERS or place(move[2])[:2] != (self.him, HAND)
                or banish[4] in (release[4], equip[4])
                or target != self.him or zone >= 7 or depth
                or summon != ["RunSpSummon", move[3], 0, 0, move[4]]
                or success[0] != "CutinSuccess" or success[1] & 1 != self.him or success[3:] != [5, move[4]]
                or end[0] != "ChainEnd" or end[1] & 1 != self.him or end[3:] != [self.public.resolving, subject]):
            return None
        links = [x for x in self.public.chain if x["number"] == end[3]]
        if (len(links) != 1 or links[0]["state"] != 1 or links[0]["card"] != subject
                or links[0]["player"] != self.him or links[0]["zone"] != end[2]):
            return None
        host, attached = place(release[2]), place(equip[2])
        size = len(self.pile(*pile))
        if (taken[0] != host or host[0] != self.him or host[1] >= 7 or host[2]
                or attached[0] != self.him or not 7 <= attached[1] < HAND or attached[2]
                or place(release[3]) != (*pile, size) or place(equip[3]) != (*pile, size + 1)
                or place(banish[2]) != (*pile, size + 1) or place(banish[3])[:2] != (self.him, OUT)):
            return None
        monster, item = self.uid(*host), self.uid(*attached)
        if (not monster or not item or self.public.equips.get(item) != monster
                or self.card(monster) != release[4] or self.card(item) != equip[4]):
            return None
        if any(s[:2] == pile and 0 <= s[2] < size and self.card(self.uid(*s)) == banish[4] for s in left):
            return header

    def paid_grave_group(self, rows, taken):
        """A group banished from the Graveyards can be followed by an
        independent Extra Deck payment. The slots already accepted in
        this selection account for all the visible Graveyard exits."""
        if not taken or any(z != GRAVE or not i for p, z, i in taken):
            return False
        moves = list(itertools.takewhile(lambda r: r[0] == "CardMove" and r[1] >> 16 & 255 == 0
                                         and place(r[3])[1] == OUT, rows))
        if len(moves) < len(taken) or len(moves) == len(rows) or rows[len(moves)][0] != "ChainEnd":
            return False
        costs, rest = moves[:len(taken)], moves[len(taken):]
        if not rest:
            _, owner, zone, number, card = rows[len(moves)]
            links = [x for x in self.public.chain if x["number"] == number]
            if (not number or number != self.public.resolving or len(links) != 1 or not card
                    or links[0]["state"] != 1 or links[0]["card"] != card
                    or links[0]["player"] != owner & 1 or links[0]["zone"] != zone
                    or len(set(taken)) != len(taken) or any(row[1] for row in costs)):
                return False
            sizes = {p: len(self.pile(p, GRAVE)) for p, _, _ in taken}
            if any(not 1 <= i <= sizes[p] for p, _, i in taken):
                return False
            for row in costs:
                player, _, index = place(row[2])
                if player not in sizes or index >= sizes[player]:
                    return False
                sizes[player] -= 1
        if (not all(place(r[2])[1] == GRAVE and r[4] for r in costs)
                or not all(place(r[2])[:2] == (self.me, EXTRA) for r in rest)):
            return False
        picked = [(p, self.card(self.uid(p, z, i-1))) for p, z, i in reversed(taken)]
        return picked == [(r[2] & 1, r[4]) for r in costs]

    def ritual_member(self, rows, left, subject):
        """One material prompt can combine Tributes and banishments
        from the Graveyard. The latter are promoted to the pile's top,
        so use the ordered names and the receipts of earlier picks."""
        if not rows or rows[0][0] != "CardMove" or rows[0][1] >> 16 & 255 not in (0, 8):
            return None
        tributes, banished = [], []
        for move in rows:
            if move[0] != "CardMove":
                return None
            reason, src = move[1] >> 16 & 255, place(move[2])
            if reason == 8 and src[0] == self.him and src[1] <= HAND and not banished:
                tributes.append(src)
            elif not reason and src[:2] == (self.him, GRAVE) and place(move[3])[1] == OUT and move[4]:
                banished.append(move[4])
            elif reason == 3 and src[:2] == (self.him, HAND) and place(move[3])[1] < 7:
                break
            else:
                return None
        else:
            return None
        if not banished or not tributes and move[4] not in RITUAL_MONSTERS:
            return None
        selected, paid = [], []
        for point in reversed(self.stack):
            if point.cursor != self.cursor or not point.waiting or not point.n:
                break
            calls = point.ways[point.n - 1]
            if point.waiting[:3] == ("RunList", self.him, 39):
                indices = [x[1] for x in calls if x[0] == "DuelListSetCardExData" and x[2]]
                if len(indices) != 1 or not 0 <= indices[0] < len(point.offer):
                    return None
                paid.append(self.card(point.offer[indices[0]]))
            elif point.waiting[:3] == ("WaitInput", 8, subject) and calls and calls[0][0] == "DuelComDoCommand":
                p, z, i = calls[0][1:4]
                if z != GRAVE:
                    selected.append((p, z, i))
                elif i:
                    paid.append(self.card(self.uid(p, z, i - 1)))
            else:
                break
        if (sorted(selected) != sorted(tributes) or len(paid) >= len(banished)
                or paid[::-1] != banished[:len(paid)]):
            return None
        matches = [slot for slot in left if slot[:2] == (self.him, GRAVE) and slot[2] >= 0
                   and self.card(self.uid(*slot)) == banished[len(paid)]]
        if len(matches) > 1 and not tributes and len(banished) == 1:
            # The only material left the Graveyard immediately before
            # the Ritual Monster left the hand. Exclude identical names
            # in hand or on the field, then compare the pile survivors.
            copies = [(banished[0], self.uid(*slot), GRAVE) for slot in matches]
            return matches[self.copies(copies, [0])[0]]
        return matches[0] if len(matches) == 1 else None

    def materials(self, rows, there, taken, ends):
        """Match the complete cost of a summon before picking from a
        mixture of field, hand and Extra Deck. An anonymous Extra Deck
        entry still consumes one distinct slot. Pile headers never do.
        """
        moves = []
        for i, row in enumerate(rows):
            if row[0] == "CardFlipTurn" and i + 1 < len(rows):
                # A face-down material can be revealed on its way out.
                following = rows[i + 1]
                if (following[0] == "CardMove" and place(following[2]) == place(row[1])
                        and not following[1] >> 16 & 255 and place(following[3])[1] == OUT):
                    continue
            if row[0] != "CardMove":
                return None
            reason = row[1] >> 16 & 255
            if reason == 3:
                break
            # A Spell/Trap destroyed while its monster leaves is not
            # a payment. Keep the original event offset for hand slots.
            if moves and reason == 6 and 7 <= place(row[2])[1] < HAND and place(row[3])[1] == GRAVE:
                continue
            if reason or place(row[3])[1] != OUT:
                return None
            moves.append((i, row))
        else:
            return None
        if not any(place(r[2])[1] == EXTRA for _, r in moves):
            return None
        # The command mask no longer lists a slot after it is picked.
        there = {**{(p, z, i - (z in d.PILES)): (p, z, i) for p, z, i in taken}, **there}
        group = []
        for i, r in moves:
            src = place(r[2])
            if src[1] == EXTRA:
                # The public source index is zero for face-down cards.
                choices = [s for s in there if s[:2] == src[:2] and s[2] >= 0 and there[s] not in group]
                if r[4]:
                    choices = [s for s in choices if self.card(self.uid(*s)) == r[4]]
                slot = min(choices, key=lambda s: (there[s] not in taken, not self.loose(self.uid(*s)), s), default=None)
            else:
                slot = self.was(src, i) if src[1] == HAND else src
            if slot not in there or there[slot] in group:
                return None
            group.append(there[slot])
        if not set(taken).issubset(group):
            return None
        return next(([[("DuelComDoCommand", *s, 12)]] for s in group if s not in taken), ends or None)

    def final_material(self, items, taken, rows, about):
        """A fixed group is selected one card at a time. Subtract the
        accepted names with multiplicity before identifying the last
        one. A move to the top of a pile need not preserve the UID
        originally inferred for a different copy of the same name."""
        if not taken:
            return None
        count = len(taken) + 1
        mix = (self.public.said or {}).get("mix", ())
        if [1, 12] not in mix or [8, count] not in mix or len(rows) <= count:
            return None
        if (rows[count][0] != "CardMove" or rows[count][1] >> 16 & 255 != 3
                or any(r[0] != "CardMove" or r[1] >> 16 & 255 or not r[4] for r in rows[:count])):
            return None
        names = collections.Counter(r[4] for r in rows[:count])
        names.subtract(self.card(uid) for uid in taken)
        if any(n < 0 for n in names.values()):
            return None
        name = next(c for c, n in names.items() if n == 1)
        sources = [(place(row[2])[1], uid) for row, uid in zip(rows[:count], about)
                   if row[4] == name and uid not in taken]
        exact = [i for i, x in enumerate(items) if x[0] == name and x[1] and (x[2], x[1]) in sources]
        if len(exact) == 1:
            # The count proves a name. A lower link or a later revival
            # can still require the particular UID inferred at this row.
            return self.copies(items, exact)[0]

    def ordered_grave_material(self, items, taken, rows):
        """A fixed-size group that is lifted out of the same graveyard
        and laid face up in consecutive banished slots. The top index
        decreases with each exit, so both piles give the payment order."""
        hint = (self.public.said or {}).get("mix", ())
        count = next((n for kind, n in hint if kind == 8), 0)
        if [1, 12] not in hint or not 2 <= count < len(rows) or len(taken) >= count:
            return None
        summon = rows[count]
        if (summon[0] != "CardMove" or summon[1] >> 16 & 255 != 3
                or place(summon[2])[:2] != (self.him, EXTRA)):
            return None
        top = place(rows[0][2])[2]
        dest = place(rows[0][3])[2]
        for i, row in enumerate(rows[:count]):
            if (row[0] != "CardMove" or row[1] >> 16 & 255 or not row[4]
                    or place(row[2]) != (self.him, GRAVE, top - i)
                    or place(row[3]) != (self.him, OUT, dest + i) or not row[3] >> 14 & 1):
                return None
        if [self.card(u) for u in taken] != [r[4] for r in rows[:len(taken)]]:
            return None
        name = rows[len(taken)][4]
        chosen = next((i for i, (card, uid, zone) in enumerate(items)
                       if zone == GRAVE and card == name and uid and uid not in taken), None)
        if chosen is not None:
            return self.copies(items, [chosen])[0]

    def grave_material(self, items, taken, rows):
        """A group banished from a single Graveyard to pay for an
        Extra Deck summon is promoted before it leaves the pile. Account
        for earlier picks by name, then intersect with the current list."""
        if not taken or (self.public.said or {}).get("text") != 86:
            return None
        moves = list(itertools.takewhile(lambda r: r[0] == "CardMove" and r[1] >> 16 & 255 == 0 and r[4]
                                         and place(r[2])[:2] == (self.him, GRAVE) and place(r[3])[1] == OUT, rows))
        if (len(moves) <= len(taken) or len(moves) == len(rows)
                or rows[len(moves)][0] != "CardMove" or rows[len(moves)][1] >> 16 & 255 != 3
                or place(rows[len(moves)][2])[1] != EXTRA):
            return None
        positions = [place(r[2])[2] for r in moves]
        if any(n != positions[0] - i for i, n in enumerate(positions)):
            return None
        names = collections.Counter(r[4] for r in moves)
        names.subtract(self.card(u) for u in taken)
        if any(n < 0 for n in names.values()):
            return None
        matches = [i for i, x in enumerate(items) if names[x[0]] > 0 and x[2] == GRAVE and x[1] not in taken]
        return matches[0] if len(matches) == 1 else None

    def revealed_material(self, items, taken, rows, about):
        """For materials returned together to the Deck the last chosen
        card moves first. The hand reveal identifies a distinct copy
        even if an identical card is available in the Graveyard."""
        mix = (self.public.said or {}).get("mix", ())
        count = next((v for k, v in mix if k == 8), 0)
        if not taken or count != len(taken) + 2 or [1, 12] not in mix or len(rows) < count + 2:
            return None
        mark = rows[1]
        if (mark[:2] != ["CardLockon", self.him] or mark[3] != 2 or mark[2] & 255 != HAND or not mark[4]
                or place(rows[2][2]) != (self.him, HAND, mark[2] >> 8)
                or rows[count+1][0] != "CardMove" or rows[count+1][1] >> 16 & 255 != 3):
            return None
        moves = [rows[0], *rows[2:count+1]]
        if not all(r[0] == "CardMove" and r[1] >> 26 & 1 and place(r[3])[1] == DECK for r in moves):
            return None
        if sorted(self.card(u) for u in taken) != sorted(r[4] for r in moves[2:]):
            return None
        matches = [i for i, x in enumerate(items) if x[2] == HAND and x[0] == mark[4] and x[1] == about[1]]
        if len(matches) == 1 and about[1]:
            return matches[0]

    def sequential_send(self, cards, kind):
        """One payment can contain repeated mandatory hand or deck picks
        followed by optional picks. Retain each accepted identity.
        The public grave entries and shuffle close the entire payment."""
        p = self.him
        if (kind not in (6, 39) or self.next >= len(self.asked) or not self.cursor
                or (self.public.said or {}).get("text") != 58 or self.public.resolving
                or len({u for _,u,_ in cards}) != len(cards)):
            return None
        effect = self.want[self.cursor-1]
        if effect[0] != "CardHappen" or not effect[4] or not effect[3] >> 16 or place(effect[1])[:2] != (p, HAND):
            return None
        source = self.public.activating
        if (not source or not source.get("uid") or source["player"] != p or source["zone"] != HAND or source["card"] != effect[4]
                or source["uid"] != self.uid(*place(effect[1])) or self.card(source["uid"]) != effect[4]
                or effect[2] != effect[4] or source.get("effect",effect[3]>>16) != effect[3]>>16
                or self.next and self.asked[self.next-1]["end"] >= self.cursor):
            return None
        rows = self.want[self.cursor:self.asked[self.next]["end"]]
        group = list(itertools.takewhile(lambda r: r[0] == "CardMove", rows))
        n = len(group)
        if (n < 2 or len(rows) < n+2 or rows[n] != ["DeckShuffle", p, 0, 0, 0]
                or rows[n+1][0] != "ChainSet" or rows[n+1][1] & 1 != p
                or rows[n+1][2:] != [HAND, len(self.public.chain)+1, effect[4]]
                or len({r[4] for r in group}) != n or {place(r[2])[1] for r in group} != {HAND, DECK}):
            return None
        # Some fixed payments issue RunList 6 repeatedly. The previous
        # card can still appear at a new list index. Keep the UID, not
        # the mutable index, across every consecutive accepted prompt.
        picked,mandatory = [],False
        for point in reversed(self.stack):
            if point.cursor != self.cursor or point.why not in (f"RunList {p} 6", f"RunList {p} 39"):
                break
            if (not 1 <= point.n <= len(point.ways) or point.next != self.next
                    or len(set(point.offer)) != len(point.offer)
                    or point.why == f"RunList {p} 39" and (mandatory or kind == 6)):
                return None
            calls = point.ways[point.n-1]
            if point.why == f"RunList {p} 39":
                if calls[:1] != [("DuelDlgSetResult",1)]:
                    return None
                calls = calls[1:]
            if (len(calls) != 2 or len(calls[0]) != 3 or calls[0][0] != "DuelListSetCardExData"
                    or calls[0][2] != 1 or not 0 <= calls[0][1] < len(point.offer)
                    or calls[1] != ("DuelListSetIndex",calls[0][1])):
                return None
            picked.append(point.offer[calls[0][1]])
            mandatory |= point.why == f"RunList {p} 6"
        picked.reverse()
        if (kind == 39 and not mandatory or kind == 6 and len(picked) == n
                or len(picked) > n or len(set(picked)) != len(picked)):
            return None
        grave = self.e("DuelGetCardNum", p, GRAVE)
        main,held = self.pile(p,DECK),self.pile(p,HAND)
        deck = set(main)
        if not all(main+held) or len(set(main+held)) != len(main)+len(held) or source["uid"] in picked:
            return None
        match = None
        for k, (_, reason, src, dest, name) in enumerate(group):
            owner, zone, index = place(src)
            if (reason != 1 << 24 or owner != p or not name or not dest >> 14 & 1
                    or place(dest) != (p, GRAVE, grave+k) or zone == DECK and index):
                return None
            hand = self.uid(*self.was(place(src), k)) if zone == HAND else None
            if k < len(picked):
                u = picked[k]
                if (not u or u & 1 != p or self.card(u) != name or self.real(u) not in (0, name)
                        or (u != hand if zone == HAND else u not in deck)):
                    return None
            else:
                hits = [i for i, (card, u, z) in enumerate(cards)
                        if u and u != source["uid"] and u & 1 == p and z == zone and name == card == self.card(u) and self.real(u) in (0, name)
                        and (u == hand if z == HAND else u in deck) and u not in picked]
                if len(hits) != 1:
                    return None
                if k == len(picked):
                    match = hits[0]
        return dict(api="pass", args=[]) if match is None else dict(api="list", args=[match])

    def sent_from_deck(self, cards, rows, low, high):
        """The last selection leaves first. Replacements can send
        different members to different public piles. Check each depth.
        """
        if (not rows or high < 2 or (self.public.said or {}).get("text") != 58
                or not cards or any(z not in (DECK, EXTRA) or not u or u & 1 != self.him for _, u, z in cards)
                or len({u for _, u, _ in cards}) != len(cards)):
            return None
        group = list(itertools.takewhile(lambda r: r[0] == "CardMove", rows))
        if len(group) == len(rows) or not max(2, low) <= len(group) <= high:
            return None
        zones = {place(row[2])[1] for row in group}
        if DECK not in zones or not zones <= {DECK, EXTRA}:
            return None
        piles = {z: self.pile(self.him, z) for z in zones}
        if (any(len(pile) != self.e("DuelGetCardNum", self.him, z) for z, pile in piles.items())
                or len({u for pile in piles.values() for u in pile}) != sum(map(len, piles.values()))
                or rows[len(group)] != ["DeckShuffle", self.him,0,0,0]):
            return None
        next_index = {}
        for _, flags, src, dest, name in group:
            owner, zone, index = place(dest)
            if (owner != self.him or zone not in (GRAVE,OUT) or flags or not name
                    or src != (place(src)[1] << 1 | self.him) or dest >> 14 != 1):
                return None
            if zone not in next_index:
                next_index[zone] = self.e("DuelGetCardNum",self.him,zone)
            if index != next_index[zone]:
                return None
            next_index[zone] += 1
        selected = []
        for _, _, source, _, name in reversed(group):
            zone = place(source)[1]
            pick = next((i for i, (card, uid, z) in enumerate(cards)
                         if card == name and z == zone and uid in piles[zone] and self.card(uid) == name
                         and (zone == DECK or not self.e("DuelGetCardFace", self.him, z, piles[z].index(uid)) & 255)
                         and self.real(uid) in (0, name) and i not in selected), None)
            if pick is None:
                return None
            selected.append(pick)
        return selected

    def hidden_extra_group(self, cards, rows, low, high):
        """A face-down group from the other Extra Deck has a visible
        count but no disclosed names. Bind only anonymous instances.
        """
        if (not rows or not cards or (self.public.said or {}).get("text") != 70
                or any(z != EXTRA or not u or u & 1 != self.him for _, u, z in cards)
                or len({u for _, u, _ in cards}) != len(cards)):
            return None
        group = list(itertools.takewhile(lambda r: r[0] == "CardMove" and
                                         place(r[2])[:2] == (self.him, EXTRA), rows))
        if (not max(2, low) <= len(group) <= high or len(group) == len(rows)
                or any(r[0] == "CardMove" and place(r[2])[:2] == (self.him, EXTRA)
                       for r in itertools.takewhile(lambda r: r[0] == "CardMove", rows[len(group):]))):
            return None
        start = self.e("DuelGetCardNum", self.him, OUT)
        if any(a or name or b != (self.him | EXTRA << 1) or c != (self.him | OUT << 1 | (start + k) << 6)
               for k, (_, a, b, c, name) in enumerate(group)):
            return None
        pile = self.pile(self.him, EXTRA)
        if len(set(pile)) != len(pile) or len(pile) != self.e("DuelGetCardNum", self.him, EXTRA):
            return None
        unknown = [j for j, (_, u, _) in enumerate(cards) if u in pile and self.loose(u)
                   and u not in self.public.shown[EXTRA][self.him]
                   and not self.e("DuelGetCardFace", self.him, EXTRA, pile.index(u)) & 255]
        if len(unknown) >= len(group):
            return unknown[:len(group)]
        # A previous inspection proves membership, not which cards the
        # opponent took face-down. Keep every remembered name. Only
        # unbound instances of a completely inspected pile may fill
        # the hidden slots of an independently proven paired batch.
        if (len(pile) == len(cards) and not self.public.shown[EXTRA][self.him]
                and all(u in pile and self.shown.get(u) == self.card(u) == name and name in EXTRA_MONSTERS and not self.real(u)
                        and all((k,u) not in self.excluded for k in range(self.cursor,self.cursor+len(group)))
                        and u not in self.held and self.stay.get(u, -1) < self.cursor
                        and not self.e("DuelGetCardFace", self.him, EXTRA, pile.index(u)) & 255
                        for name,u,_ in cards)
                and extra.paired_exits(self, len(group))):
            return list(range(len(group)))
        return None

    def blind_placement(self, count):
        """The owner can be asked where to put the selected card before
        its move is logged. Only use a name already shown in this group."""
        if self.next >= len(self.asked) or self.cursor < count:
            return None
        q = self.asked[self.next]
        if q["end"] != self.cursor or q["ask"][:2] != ["WaitInput", 7] or not q["said"]:
            return None
        shown = self.want[self.cursor-count:self.cursor]
        if any(r[:4] != ["CardLockon", self.me, DECK | i << 8, 2] or not r[4] for i, r in enumerate(shown)):
            return None
        placing = q["said"][0]["facts"].get("placing") or {}
        if placing.get("at") is None and placing.get("card") in {r[4] for r in shown}:
            return placing["card"]

    def blind_exit(self, rows):
        """A face-down summon initially has no name. Its immediate
        public reveal in the same zone identifies the selected card."""
        move = rows[0]
        dest = move[3]
        if move[4]:
            return move[4]
        p, z, index = place(dest)
        if (len(rows) < 4 or self.next >= len(self.asked) or self.cursor+4 > self.asked[self.next]["end"]
                or move[1] != 3 << 16 or z >= 7 or index or dest >> 14 & 1
                or rows[1][:2] != ["RunSpSummon", dest] or rows[1][4]):
            return None
        name = rows[2][4]
        if (name and rows[2] == ["CardFlipTurn", dest | 1 << 14, 1, 4, name]
                and rows[3] == ["CardLockon", p, z, 2, name]):
            return name

    def before_blind_choice(self, cards, taken, details=()):
        """Successive single selections are exposed last first before
        the other player's blind draw. Only the public ordering is known."""
        if self.next >= len(self.asked):
            return None
        q = self.asked[self.next]
        if q["ask"][:3] != ["RunList", self.me, 138] or not self.cursor < q["end"] <= len(self.want):
            return None
        rows = self.want[self.cursor:q["end"]]
        if len(taken) >= len(rows) or len(rows) < 2:
            return None
        frame = q["said"][0]["frame"]
        choices = frame["choices"]
        if (frame.get("window") != "RunList" or frame.get("subtype") != 138
                or (frame.get("selection") or {}).get("count") != len(rows)
                or len(choices) != len(rows) or any(x["api"] != "blind" or x["card_id"] for x in choices)):
            return None
        return self.disclosed_pick(cards, taken, rows, blind=q["said"][0], details=details)

    def before_visible_choice(self, cards, taken):
        """The revealed names and order already determine the earlier
        compulsory picks, independently of the later choice by our seat."""
        if (self.next >= len(self.asked) or self.waiting != ("RunList",self.him,6,0,self.him)
                or self.public.said != dict(text=SHOW_CARDS,mix=[])):
            return None
        request = self.asked[self.next]
        if (not (shown := display.revealed_menu(self,request))
                or self.cursor != request["end"]-len(shown) or len(taken) >= len(shown)):
            return None
        return self.disclosed_pick(cards,taken,shown)

    def split_deck_group(self, cards, taken, details=()):
        """A group displayed together is selected in reverse display
        order. Require every revealed name to leave the deck in the
        same link, with a public confirmation of the hand card."""
        if self.next >= len(self.asked) or not self.public.resolving:
            return None
        q = self.asked[self.next]
        if not self.cursor < q["end"] <= len(self.want):
            return None
        rows = self.want[self.cursor:q["end"]]
        n = sum(1 for _ in itertools.takewhile(lambda r: r[0] == "CardLockon" and r[2] & 255 == DECK, rows))
        if n < 3 or len(taken) >= n or len(rows) < 2*n+3:
            return None
        exits = rows[n:2*n+1]
        shuffle, end = rows[2*n+1:2*n+3]
        first, show = exits[:2]
        p, source = self.him, 2*DECK + self.him
        if (shuffle != ["DeckShuffle", p, 0, 0, 0] or end[0] != "ChainEnd" or end[1] & 1 != p
                or end[3] != self.public.resolving
                or first[:3] != ["CardMove", 11 << 16, source] or first[4]
                or place(first[3]) != (p, HAND, self.e("DuelGetCardNum", p, HAND))
                or show[:4] != ["CardLockon", p, HAND | place(first[3])[2] << 8, 2]
                or any(r[:3] != ["CardMove", 0, source] or place(r[3])[:2] not in ((p, GRAVE), (p, OUT))
                       or not r[3] >> 14 & 1 for r in exits[2:])
                or sorted(r[4] for r in rows[:n]) != sorted(r[4] for r in exits[1:])):
            return None
        # A public pile entry appends to that pile. Neither a repeated
        # slot nor two movements into just one pile describe this split.
        for zone in (GRAVE, OUT):
            indices = [place(r[3])[2] for r in exits[2:] if place(r[3])[1] == zone]
            start = self.e("DuelGetCardNum", p, zone)
            if not indices or indices != list(range(start, start + len(indices))):
                return None
        return self.disclosed_pick(cards, taken, rows[:n], split=end, details=details)

    def disclosed_pick(self, cards, taken, rows, *, split=None, blind=None, details=()):
        if any(r[:4] != ["CardLockon", self.him, DECK | i << 8, 2] or not r[4] for i, r in enumerate(rows)):
            return None
        order = [r[4] for r in reversed(rows)]
        if len(set(order)) != len(order) or [self.card(u) for u in taken] != order[:len(taken)]:
            return None
        deck = self.pile(self.him, DECK)
        pile = set(deck)
        if (len(pile) != len(deck) or self.public.shown[DECK][self.him]
                or not set(taken) <= pile or len(set(taken)) != len(taken)
                or any(z != DECK or not u or u not in pile or self.card(u) != name for name, u, z in cards)
                or not set(order[len(taken):]) <= {name for name, u, _ in cards if u not in taken}):
            return None
        matches = [i for i, (name, uid, _) in enumerate(cards) if uid not in taken and name == order[len(taken)]]
        if len(matches) == 1:
            return matches[0]
        # Either all destinations have been published or this seat
        # has reached a compulsory, anonymous choice. The reveal order
        # binds the preceding picks. No ordinal identifies the blind
        # result, and each revealed name consumes a distinct instance.
        if (bool(split) == bool(blind) or not matches or self.cursor < 2 or len(details) != len(cards)
                or any(len(d) != 6 or tuple(d[:3]) != tuple(row) for d,row in zip(details,cards))
                or any(details[i][5] or details[i][3:] != details[matches[0]][3:] for i in matches)
                or self.waiting != ("RunList",self.him,6,0,self.him)
                or len({u for _,u,_ in cards}) != len(cards)):
            return None
        active = [r for r in self.public.chain if r["state"] == 1 or r["number"] == self.public.resolving]
        if len(active) != 1:
            return None
        source = active[0]
        p,z,link,mid = self.him*257,source["zone"],self.public.resolving,source["card"]
        if (not link or not mid or source["number"] != link or source["player"] != self.him or source["state"] != 1
                or (split and split != ["ChainEnd",p,z,link,mid])
                or self.want[self.cursor-2:self.cursor] != [["ChainRun",p,z,link,mid],["ChainStep",p,z,0,mid]]):
            return None
        if blind:
            # Derive the same public group marker as the SDK. The
            # answer may already be recorded. Only read the question.
            facts = blind.get("facts") or {}
            events = d.blind_observation(dict(frame=blind["frame"],facts=facts,events=[]))["events"]
            active = [r for r in facts.get("chain",()) if r["state"] == 1 or r["number"] == link]
            if (events != [dict(name="BlindDisplay",player=self.him,link=link,count=len(rows),log_at=self.cursor)]
                    or len(active) != 1 or active[0]["zone"] != z or active[0]["card"] != mid
                    or active[0].get("effect") != source.get("effect")
                    or facts["log"][-len(rows)-2:] != self.want[self.cursor-2:self.cursor+len(rows)]):
                return None
        uids = {cards[i][1] for i in matches}
        if split and self.cursor+2*len(rows)+3<=self.asked[self.next]["end"]<=len(self.want):
            # The group is displayed in reverse selection order. Each
            # different printing then has exactly one public destination.
            # A reserved departure can therefore identify a specific
            # copy even when the menu also contains a free namesake.
            at = self.cursor+len(rows)-1-len(taken)
            reserved = getattr(self,"held_by_row",{})
            uid = reserved.get(at)
            first = self.cursor+len(rows)
            exits = [first, *range(first+2,first+len(rows)+1)]
            destinations = [(self.want[first+1][4] if k==first else self.want[k][4],reserved.get(k))
                            for k in exits]
            if any(u in pile and (self.shown.get(u,code)!=code or self.real(u) not in (0,None,code))
                   for code,u in destinations):
                return None
            if (uid in uids and uid in self.held and uid&1==self.him
                    and uid not in self.seat.stays and self.stay.get(uid,-1)<self.cursor
                    and (self.card(uid),uid) in destinations
                    and len({u for _,u in destinations if u})==len(rows)
                    and all(reserved.get(self.cursor+i) in pile and reserved[self.cursor+i] in self.held
                            and (r[4],reserved[self.cursor+i]) in destinations
                            and self.card(reserved[self.cursor+i])==r[4] for i,r in enumerate(rows))
                    and list(taken)==[reserved[k] for k in range(first-1,at,-1)]
                    and not any(k>=self.cursor and u==uid for k,u in self.excluded)):
                return next(i for i in matches if cards[i][1]==uid)
        if (len({u in self.held for u in uids}) != 1
                or any(u & 1 != self.him or not self.free(u) or self.binds.get(u)
                       or self.stay.get(u,-1) >= self.cursor or u in self.seat.stays for u in uids)
                or any(at >= self.cursor and uid in uids for at,uid in self.excluded)):
            return None
        return min(matches,key=lambda i:cards[i][1])

    def mixed_reveal(self, cards, rows, count):
        """Bind a group of same-name copies offered from the graveyard and
        deck. Repeated grave locks name the same top slot. Each refers to
        a distinct copy. Only the deck entry publishes a name here.
        """
        if (count < 2 or len(rows) <= count or len(cards) != count or rows[count][0] == "CardLockon"
                or not all(r[0] == "CardLockon" and r[1] == self.him for r in rows[:count])):
            return None
        name = rows[count - 1][4]
        if (not name or rows[count-1][2:4] != [DECK, 2]
                or len({u for _, u, _ in cards}) != len(cards)):
            return None
        pile = self.pile(self.him, GRAVE)
        if (not pile or len(set(pile)) != len(pile) or any(r[2:] != [(len(pile) - 1) << 8 | GRAVE, 1, 0]
                                                         for r in rows[:count-1])):
            return None
        same = self.first(name)
        if any(not u or not c or self.first(c) != same or self.card(u) != c for c, u, _ in cards):
            return None
        offered = {uid: i for i, (_, uid, z) in enumerate(cards) if z == GRAVE}
        positions = [offered[u] for u in pile if u in offered]
        deck = [i for i, (_, _, z) in enumerate(cards) if z == DECK]
        if len(positions) != count - 1 or len(deck) != 1:
            return None
        uid = cards[deck[0]][1]
        shown = self.public.shown[DECK][self.him]
        if (self.pile(self.him, DECK).count(uid) != 1 or shown.get(uid, 0)
                or any(u != uid and index == 0 for u, index in shown.items())):
            return None
        # A copy which was already on top needs no promotion. Later
        # highlights can refer to the same slot but explicitly identify
        # another public grave arrival. Keep the order of the highlights,
        # including when the menu shows the base artwork of every copy.
        marks = getattr(getattr(self, "arrivals", None), "raised", {})
        if any(self.cursor+i in marks for i in range(count-1)):
            if (self.waiting != ("RunList",self.him,9,0,self.him)
                    or self.stack and self.stack[-1].cursor >= self.cursor
                    or self.card(uid) != name or uid & 1 != self.him or uid in pile
                    or set(self.pile(self.him, DECK)).intersection(pile)
                    or self.next >= len(self.asked) or self.cursor < 2
                    or not self.cursor+count < self.asked[self.next]["end"] <= len(self.want)
                    or self.want[self.cursor:self.cursor+count] != rows[:count]
                    or self.cursor+count-1 in marks or (self.public.said or {}).get("text") != 754):
                return None
            link = self.public.resolving
            active = [r for r in self.public.chain if r["state"] == 1 or r["number"] == link]
            if not link or len(active) != 1:
                return None
            source = active[0]
            side, zone, mid = self.him*257, source["zone"], source["card"]
            if (source["number"] != link or source["state"] != 1 or source["player"] != self.him or not mid
                    or self.want[self.cursor-2:self.cursor] != [["ChainRun",side,zone,link,mid],
                                                               ["ChainStep",side,zone,0,mid]]):
                return None
            positions = []
            for i in range(count-1):
                stamp = marks.get(self.cursor+i)
                if stamp is None:
                    if i or self.cursor in marks:
                        return None
                    chosen = pile[-1]
                    stay = self.seat.stays.get(chosen)
                    if not stay or stay[1:] != (self.him,GRAVE,self.card(chosen)):
                        return None
                else:
                    matches = [u for u in pile if self.seat.stays.get(u) == stamp]
                    if (len(matches) != 1 or stamp[1:] != (self.him,GRAVE,self.card(matches[0]))):
                        return None
                    chosen = matches[0]
                if chosen & 1 != self.him or chosen not in offered or offered[chosen] in positions:
                    return None
                positions.append(offered[chosen])
        return positions + deck

    def revived_group(self, cards, rows, about, low, high):
        """One group can emit a summon and cut-in per monster. These
        notifications do not finish the selection. Require all the
        entries to come from the same public pile in the same link.
        """
        if high < 2 or len(rows) < 7 or rows[0][0] != "CardMove":
            return None
        source = place(rows[0][2])[:2]
        if source[1] not in (GRAVE, OUT):
            return None
        n = 0
        while n + 2 < len(rows):
            move, summon, success = rows[n:n+3]
            if (move[0] != "CardMove" or move[1] >> 16 & 255 != 3 or place(move[2])[:2] != source
                    or not move[4] or summon[0] != "RunSpSummon" or success[0] != "CutinSuccess"
                    or summon[4] != move[4] or success[4] != move[4]):
                break
            n += 3
        if n >= len(rows) or rows[n][0] != "ChainEnd" or not max(2, low) <= n // 3 <= high:
            return None
        if (confirmed := piles.revival_members(self,cards,rows[:n+1])) is not None:
            if confirmed:
                self.stats["revivals bound to individual public departures"] += 1
            return confirmed
        members = self.chosen(cards, rows[:n], about, through=True)
        pile = set(self.pile(*source))
        if (len(members) == n // 3 and all(cards[i][0] == move[4] and cards[i][1] in pile
                                           for i, move in zip(members, rows[:n:3]))):
            return self.copies(cards, members)
        return None

    def unmask(self, xs, p):
        """The other player's cards that lie banished face-down one is shown from behind: those of a list stand in it as they lie. p: whose they
        are."""
        down, at = [u for i, u in enumerate(self.pile(p, OUT)) if not self.up(p, i)], [k for k, x in enumerate(xs) if not x[0] and x[2] == OUT]
        if not at or len(at) != len(down):
            return xs
        named = dict(zip(at, down))
        return [[self.card(named[k]), named[k], *x[2:]] if k in named else x for k, x in enumerate(xs)]

    def promoted_instance(self, items, rows):
        """Recover a unique promoted UID from the visible order on both
        sides of a lock. Other piles can receive separate locks."""
        if (not rows or rows[0][0] != "CardLockon" or rows[0][3] or self.next >= len(self.asked)
                or rows[0][2] & 255 not in (GRAVE, OUT)):
            return None
        p, z = rows[0][1] & 1, rows[0][2] & 255
        question = self.asked[self.next]
        rest = self.want[self.cursor + 1:question["end"]]
        if not rest or rest[-1][0] != "ChainSet":
            return None
        pile = self.pile(p, z)
        if len(pile) < 2 or rows[0][2] >> 8 != len(pile)-1:
            return None
        # A following trigger in the same pile can promote and banish
        # itself before the next observation. Remove the unique cost
        # from the earlier ordering, keeping the other UIDs in place.
        if len(rest) == 4 and [r[0] for r in rest] == ["ChainSet", "CardHappen", "CardMove", "ChainSet"]:
            previous, trigger, move, link = rest
            name = trigger[4]
            if (not name or name != move[4] or name != link[4] or not move[1] >> 24 & 1
                    or place(trigger[1]) != (p, z, len(pile)-1) or place(move[2]) != place(trigger[1])
                    or place(move[3])[:2] == (p, z) or link[3] != previous[3] + 1
                    or sum(self.card(u) == name for u in pile) != 1):
                return None
            pile = [u for u in pile if self.card(u) != name]
        elif any(x[0] != "CardLockon" or (x[1] & 1, x[2] & 255) == (p, z) for x in rest[:-1]):
            return None
        board = question["said"][0]["frame"]["board"]
        shown = {x["index"]: x["card_id"] for x in board["cards"] if (x["player"], x["locate"]) == (p, z)}
        if len(shown) != len(pile) or not all(shown.get(i) for i in range(len(pile))):
            return None
        old = [self.card(u) for u in pile]
        now = [shown[i] for i in range(len(pile))]
        first = next((i for i, card in enumerate(now) if old[i] != card), None)
        if (first is None or first and old[first-1] == old[first]
                or old[first+1:] != now[first:-1] or old[first] != now[-1]):
            return None
        exact = [i for i, x in enumerate(items) if tuple(x[:3]) == (old[first], pile[first], z)]
        return exact[0] if len(exact) == 1 else None

    def source_locations(self, player, zone, pile, shown, now, sources):
        """Bind surviving chain sources to their published pile slots."""
        bound, occupants = {}, {}
        for lower in sources:
            item = now.get(lower["number"])
            if not item or not (spot := item.get("now")):
                continue
            if not isinstance(spot, (tuple, list)) or len(spot) != 3 or any(type(x) is not int for x in spot):
                return None
            if tuple(spot[:2]) != (player, zone):
                continue
            uid, index = lower["uid"], spot[2]
            if (not uid or pile.count(uid) != 1 or item.get("card") != lower["card"]
                    or shown.get(index) != lower["card"] or self.card(uid) != lower["card"]
                    or bound.setdefault(uid, index) != index or occupants.setdefault(index, uid) != uid):
                return None
        return bound, occupants

    def latest_source_locations(self, player, zone, pile, shown, now, number):
        """A newly declared link must follow the same earlier links
        in both observations. Nothing but the target order has changed.
        """
        active = self.public.activating
        sources = list(self.public.chain)
        if (not active or not active.get("uid") or number != len(now) or number != len(sources) + 1
                or set(now) != set(range(1, number + 1))
                or {x["number"] for x in sources} != set(now) - {number}):
            return None
        sources.append(dict(active, number=number))
        for source in sources:
            item = now[source["number"]]
            if any(k in source and source[k] != item.get(k) for k in ("card", "player", "zone")):
                return None
            spot = item.get("now")
            if source["uid"] in pile and (not isinstance(spot, (tuple, list)) or tuple(spot[:2]) != (player, zone)):
                return None
        return self.source_locations(player, zone, pile, shown, now, sources)

    def remaining_locks(self, offered):
        """Bind a group of promoted targets to public locations. A higher
        activation can promote one of them again. Once the group returns
        to hand, use the revealed order to recover its prior position."""
        if self.next >= len(self.asked):
            return None
        question = self.asked[self.next]
        events = self.want[self.cursor:question["end"]]
        if not events or events[0][0] != "CardLockon" or events[0][3]:
            return None
        _, who, location, _, _ = events[0]
        player, zone = who & 1, location & 255
        if zone not in (GRAVE, OUT):
            return None
        # A field target between two locks does not change their pile.
        # Only project a single uninterrupted group with a matching
        # public link. Other pile operations may reorder the cards.
        mixed = (len(events) > 2 and events[-1][0] == "ChainSet"
                 and all(row[0] == "CardLockon" and not row[3] and
                         (row[:4] == events[0][:4] or 0 <= row[2] < HAND) for row in events[:-1])
                 and any(row[2] < HAND for row in events[:-1]))
        if mixed:
            fields = [[row[1] & 1, row[2], 0] for row in events[:-1] if row[2] < HAND]
            events = [row for row in events[:-1] if row[:4] == events[0][:4]] + [events[-1]]
        n = sum(1 for _ in itertools.takewhile(lambda row: row[:4] == events[0][:4], events))
        if len(events) not in (n + 1, n + 3) or events[n][0] != "ChainSet":
            return None
        start = self.cursor
        while start and self.want[start - 1][:4] == events[0][:4]:
            start -= 1
        shown = {c["index"]: c["card_id"] for c in question["said"][0]["frame"]["board"]["cards"]
                 if (c["player"], c["locate"]) == (player, zone)}
        pile = self.pile(player, zone)
        target = len(pile)-n
        if (target < self.cursor - start or len(pile) != (location >> 8) + 1
                or not all(shown.get(i) for i in range(len(pile)))
                or sorted(shown.values()) != sorted(map(self.card, pile))):
            return None
        single = len(events) == n + 1 and self.cursor + n - start == 1
        if len(events) == n + 1:
            # No other activation has reordered the pile. The whole
            # selection is its visible suffix, even if a later link
            # negates the effect so no selected cards ever move again.
            link = events[n]
            now = {item["number"]: item for item in question["said"][0]["facts"].get("chain", ())}
            active = now.get(link[3], {})
            if (single and (zone != GRAVE or sum(self.card(u) == shown[target] for u in pile) != 1)
                    or mixed and any(slot not in active.get("targets", ()) for slot in fields)
                    or not link[4] or active.get("card") != link[4]
                    or active.get("player") != (link[1] & 1) or active.get("zone") != link[2]
                    or max(now) != link[3]
                    or [player, zone, location >> 8] not in active.get("targets", ())):
                return None
        else:
            now = self.targeted_activation(start, self.cursor + n, shown, question)
            if not now:
                return None
            resolved = self.reactivated_targets(start, self.cursor + n, shown)
            if resolved:
                target = resolved[1][self.cursor - start]
        if len(now) != len(question["said"][0]["facts"]["chain"]):
            return None
        if single or mixed:
            locations = self.latest_source_locations(player, zone, pile, shown, now, link[3])
        else:
            locations = self.source_locations(player, zone, pile, shown, now, self.public.chain)
        if locations is None:
            return None
        bound, occupants = locations
        matches = [(player, zone, i) for i, uid in enumerate(pile)
                   if self.card(uid) == shown[target] and bound.get(uid, target) == target
                   and occupants.get(target, uid) == uid
                   and (player, zone, i) in offered]
        if len(matches) != 1:
            return None
        if len(events) == n + 1:
            # Promoting the remaining targets never reorders survivors.
            # Check the entire prefix as a subsequence, respecting the
            # exposed positions of all earlier links, including duplicates.
            picked = matches[0][2]
            pos = 0
            for i, uid in enumerate(pile):
                if pos == target:
                    break
                if (i != picked and self.card(uid) == shown[pos] and bound.get(uid, pos) == pos
                        and occupants.get(pos, uid) == uid):
                    pos += 1
            if pos != target:
                return None
        return matches[0]

    def surviving_target(self, cards, rows):
        """An earlier targeting link resolved without moving its target.
        Subsequent summon materials left the pile, but neither the old
        top nor the new top left. Only the locked card was promoted.
        """
        if (self.next >= len(self.asked) or not rows or rows[0][0] != "CardLockon"
                or rows[0][3] or rows[0][2] & 255 != GRAVE or not self.public.activating):
            return None
        p, z = rows[0][1] & 1, GRAVE
        q = self.asked[self.next]
        after = self.want[self.cursor + 1:q["end"]]
        if (len(after) < 5 or [r[0] for r in after[:4]] != ["ChainSet", "ChainRun", "ChainStep", "ChainEnd"]
                or after[0][1:] != after[1][1:] or after[0][1:] != after[3][1:]
                or after[0][1:3] != after[2][1:3] or after[0][4] != after[2][4]
                or after[0][3:] != [1, self.public.activating["card"]]
                or after[0][1] & 1 != self.public.activating["player"]
                or after[0][2] != self.public.activating["zone"]):
            return None
        pile = self.pile(p, z)
        if not pile or rows[0][2] >> 8 != len(pile) - 1:
            return None
        old = [self.card(u) for u in pile]
        left = []
        for view, a, b, c, name in after[4:]:
            if view in ("RunSpSummon", "CutinSuccess", "PhaseChange", "TurnChange"):
                continue
            if (view != "CardMove" or place(b)[:2] != (p, z) or place(c)[1] == z or not name
                    or a >> 16 & 255 not in (0, 3) or place(b)[2] >= len(pile) - len(left)):
                return None
            left.append(name)
        shown = sorted((x["index"], x["card_id"]) for x in q["said"][0]["frame"]["board"]["cards"]
                       if (x["player"], x["locate"]) == (p, z))
        if (not left or not shown or any(i != index or not name for i, (index, name) in enumerate(shown))
                or not all(old) or old[-1] == shown[-1][1] or old[-1] in left or shown[-1][1] in left):
            return None
        now = [name for _, name in shown]
        target = now[-1]
        at = old.index(target) if target in old else None
        if at is None or old[at:at + old.count(target)] != [target] * old.count(target):
            return None
        prior = iter(old[:at] + old[at + 1:])
        if collections.Counter(old) != collections.Counter(now + left) or not all(name in prior for name in now[:-1]):
            return None
        # Only the name is known. The ordinary copy check still applies.
        return next((i for i, (name, uid, zone) in enumerate(cards)
                     if zone == z and uid in pile and name == self.card(uid) == target), None)

    def promoted_target(self, xs, rows, uid):
        """One target in a public pile was promoted before a ChainSet.
        A later activation can promote it again, or it can leave before
        the next question. Use the visible survivors when the original
        inferred UID is absent from this selection list."""
        if (not rows or rows[0][0] != "CardLockon" or rows[0][3] or not self.public.activating
                or self.next >= len(self.asked)):
            return None
        pile = rows[0][1] & 1, rows[0][2] & 255
        if pile[1] not in (GRAVE, OUT):
            return None
        upto = self.asked[self.next]
        events = self.want[self.cursor+1:upto["end"]]
        if not events or next((r[0] for r in events if r[0] != "CardLockon"), None) != "ChainSet":
            return None
        if (target := self.surviving_target(xs, rows)) is not None:
            self.stats["target named by surviving pile top"] += 1
            return target
        if any(x[1] == uid for x in xs):
            # If a complete chain leaves the targeted pile untouched,
            # a later cost from that pile is not an exit of this link.
            # Prefer the visible top surviving the later cost.
            if (len(events) < 6 or [r[0] for r in events[:5]] !=
                    ["ChainSet", "ChainRun", "ChainStep", "ChainEnd", "CardHappen"]
                    or events[3][3] != 1 or events[5][0] != "CardMove" or not events[5][1] >> 24 & 1
                    or place(events[5][2])[:2] != pile or self.paired(self.cursor) is not None):
                return None
        moved, later = set(), set()
        for view, a, b, c, card in events:
            if view == "CardLockon" and (a & 1, b & 255) == pile:
                return None
            if view == "CardMove":
                if place(c)[:2] == pile or place(b)[:2] == pile and not card:
                    return None
                if place(b)[:2] == pile:
                    moved.add(card)
            if view == "CardHappen" and place(a)[:2] == pile:
                later.add(card)
        shown = upto["said"][0]["frame"]["board"]["cards"]
        top = max(((x["index"], x["card_id"]) for x in shown if (x["player"], x["locate"]) == pile
                   and x["card_id"] not in later), default=(None, None))[1]
        here = set(self.pile(*pile))
        options = [i for i, x in enumerate(xs) if x[1] in here and x[0] and (x[0] == top or x[0] in moved or x[0] in later)]
        return min(options, key=lambda i: (xs[i][0] != top, xs[i][0] not in later), default=None)

    def covered_targets(self, cards, locks, rows):
        """The next link returned every target before this one resolved.

        The two groups disclose the pile and multiplicities only. Use
        the matching subset of the higher returns in stable order. Do
        not assign guessed identities to the earlier public locks.
        """
        count = len(locks)
        if count < 2 or count >= len(rows) or rows[count][0] != "ChainSet":
            return None
        player, zone, top = locks[0][1] & 1, locks[0][2] & 255, locks[0][2] >> 8
        pile = self.pile(player, zone) if zone == GRAVE else []
        if (not pile or len(pile) != top + 1 or 0 in pile or len(set(pile)) != len(pile)
                or len({uid for _, uid, _ in cards}) != len(cards)):
            return None
        lower = rows[count][3]

        def link(r):
            return r[1] & 1, r[2], r[3], r[4]

        def matches(start, run, step, end):
            owner, slot, number, name = link(start)
            return (number and name and link(start) == link(run) == link(end)
                    and link(step) == (owner, slot, 0, name))

        i = count + 1
        if i >= len(rows) or rows[i][0] != "CardHappen":
            return None
        activation = rows[i]
        i += 1
        while i < len(rows) and rows[i][0] == "CardMove" and rows[i][1] >> 24 & 1:
            if (player, zone) in (place(rows[i][2])[:2], place(rows[i][3])[:2]):
                return None
            i += 1
        start = i
        # Until the first higher lock, the snapshot still shows the
        # original group's order, including after costs in other piles.
        if self.next < len(self.asked) and self.asked[self.next]["end"] <= self.cursor + start:
            return None
        while i < len(rows) and rows[i][:4] == locks[0][:4]:
            i += 1
        higher = i - start
        if (higher < count or higher > len(pile) or i + 3 + higher > len(rows)
                or [r[0] for r in rows[i:i+3]] != ["ChainSet", "ChainRun", "ChainStep"]
                or rows[i][3] != lower + 1 or place(activation[1])[:2] != (rows[i][1] & 1, rows[i][2])
                or activation[4] != rows[i][4]):
            return None
        upper = rows[i:i+3]
        i += 3
        moves = rows[i:i+higher]
        if any(r[0] != "CardMove" or r[1] or not r[4] or place(r[2]) != (player, zone, top - j)
               or place(r[3])[:2] != (player, DECK) for j, r in enumerate(moves)):
            return None
        i += higher
        if i < len(rows) and rows[i][:2] == ["DeckShuffle", player]:
            i += 1
        end = rows[i:i+4]
        if ([r[0] for r in end] != ["ChainEnd", "ChainRun", "ChainStep", "ChainEnd"]
                or not matches(*upper, end[0]) or not matches(rows[count], *end[1:])):
            return None
        if collections.Counter(r[4] for r in moves) - collections.Counter(map(self.card, pile)):
            return None
        picked = []
        for move in reversed(moves):
            hit = next((j for j, (name, uid, z) in enumerate(cards) if z == zone
                        and name == move[4] and uid in pile and self.card(uid) == name and j not in picked), None)
            if hit is not None:
                picked.append(hit)
                if len(picked) == count:
                    return picked
        return None

    def repeated_lock(self, cards, locks, about):
        """Separate repeated public targets spanning more than one list.
        The pile after ChainSet shows the promoted group in order. A
        repeated UID can stand for a missing copy only if every instance
        of that name was offered and exactly one is unaccounted for.
        """
        count = len(locks)
        uids = about[:count]
        if (self.next >= len(self.asked) or len(uids) != count or not all(uids)
                or len(set(uids)) != count - 1):
            return
        player, zone, top = locks[0][1] & 1, locks[0][2] & 255, locks[0][2] >> 8
        end = self.cursor + count
        q = self.asked[self.next]
        if (zone != GRAVE or count > top + 1 or q["end"] != end + 1 or end >= len(self.want)
                or self.want[end][0] != "ChainSet"):
            return
        _, owner, src, number, card = self.want[end]
        packet = q["said"][0]
        chain = packet.get("facts", {}).get("chain", ())
        now = {x["number"]: x for x in chain}
        if (not card or len(now) != len(chain) or set(now) != set(range(1, len(chain) + 1))
                or number != len(chain) or number != len(self.public.chain) + 1):
            return
        link = now[number]
        if (link.get("player") != owner & 1 or link.get("zone") != src or link.get("card") != card
                or [player, zone, top] not in link.get("targets", ())):
            return
        pile = self.pile(player, zone)
        shown = sorted((x["index"], x["card_id"]) for x in packet["frame"]["board"]["cards"]
                       if (x["player"], x["locate"]) == (player, zone))
        if (len(pile) != top + 1 or len(shown) != len(pile)
                or any(i != index or not name for i, (index, name) in enumerate(shown))):
            return
        old = {u: self.card(u) for u in pile}
        prefix, targets = [c for _, c in shown[:-count]], [c for _, c in shown[-count:]]
        if len(old) != len(pile) or [old.get(u) for u in uids] != targets:
            return
        duplicate = next(i for i, u in enumerate(uids) if u in uids[:i])
        name = targets[duplicate]
        copies = {u for u, c in old.items() if c == name}
        offered = {u for c, u, z in cards if c == name and z == zone}
        unused = copies.difference(uids)
        if copies != offered or len(copies) != targets.count(name) or len(unused) != 1:
            return
        remaining = set(pile) - set(uids) - unused
        survivors = [u for u in pile if u in remaining]
        if [old[u] for u in survivors] != prefix:
            return
        locations = self.latest_source_locations(player, zone, pile, dict(shown), now, number)
        if locations is None:
            return
        bound, occupants = locations
        other = unused.pop()
        # Either occurrence can be the earlier link's source. Its
        # disclosed position takes precedence over the inferred order.
        first = uids.index(uids[duplicate])
        if (bound.get(other) == len(prefix) + first
                or bound.get(uids[duplicate]) == len(prefix) + duplicate):
            duplicate = first
        uids[duplicate] = other
        ordered = survivors + uids
        if any(ordered[i] != u for i, u in occupants.items()):
            return
        about[duplicate] = other
        self.stats["repeated pile target identified by surviving order"] += 1

    def bind_promoted_copies(self, cards, moves, about):
        """Keep the physical copies available at targeting time.

        A higher link can add a same-name card to the pile. If exactly one
        later UID is absent, the other targets reserve their own copies.
        Bind only the one remaining offered instance in this list.
        """
        locked = about[:len(moves)]
        if (len(moves) < 2 or not all(moves) or len(set(moves)) != len(moves)
                or not all(locked) or len(set(locked)) != len(moves)):
            return
        player, zone = self.want[self.cursor][1] & 1, self.want[self.cursor][2] & 255
        if zone not in (GRAVE, OUT):
            return
        groups = collections.defaultdict(list)
        for j, move in enumerate(moves):
            row = self.want[move]
            if (row[0] != "CardMove" or place(row[2])[:2] != (player, zone)
                    or place(row[3])[:2] == (player, zone) or not row[4]):
                return
            groups[row[4]].append(j)
        for name, indices in groups.items():
            if len(indices) < 2:
                continue
            eligible = {u for c, u, z in cards if c == name and u and z == zone}
            if len(eligible) < len(indices) or all(about[j] in eligible for j in indices):
                continue
            pile = set(self.pile(player, zone))
            eligible &= pile
            missing = [j for j in indices if about[j] not in eligible]
            unused = eligible.difference(locked)
            if len(eligible) != len(indices) or len(missing) != 1 or len(unused) != 1:
                continue
            later = about[missing[0]]
            if later in pile:
                continue
            start = self.cursor + len(moves)
            if any(r[0] == "CardMove" and r[4] == name and place(r[3])[:2] == (player, zone)
                   and place(r[2])[:2] != (player, zone) and self.whose(i) == later
                   for i, r in enumerate(self.want[start:min(moves)], start)):
                about[missing[0]] = unused.pop()
                self.stats["targets bound before a later copy arrived"] += 1

    def chosen(self, xs, rows, about, why=None, taken=(), through=False):
        """Which of some cards, (card, unique id, place) each, the log is about next, in that order, as long as it says one kind of thing of them.
        why: the only reason of a move that counts. taken: the unique ids of those he has picked for the same question already. through: also what
        comes after other things; 2: and whatever is said of them."""
        out, kind, gone, took = [], None, list(taken), False
        bound = piles.moving_instances(self)
        # Reserve every confirmed instance up front. Earlier anonymous
        # moves can refer to the same printing, including when lists are
        # answered one member at a time before any movement is reported.
        reserved = set(bound.values())
        candidates = [(i,x) for i,x in enumerate(xs) if x[1] not in reserved]
        own = next(
            (self.uids[n] for n in range(self.cursor - 1, -1, -1) if self.want[n][0] == "CardHappen"), 0
        )  # the card whose effect it is aims at another copy of itself
        for n, (r, u) in enumerate(zip(rows, about)):
            view = r[0]
            exact = bound.get(n) if n in bound and self.want[self.cursor+n] == r else None
            if exact:
                u = exact
            if view == "CardHappen" and not r[1] >> 14 & 1 and not r[3] >> 16 and n + 1 < len(rows) and rows[n + 1][0] == "CardMove":
                # A material used from the hand can announce itself before
                # all materials move. Follow the moves for the full set.
                continue
            if (
                view in ("PhaseChange", "TurnChange", "ChainEnd")
                or view in ("ChainSet", "CutinSuccess")
                and not through
                and not (took and view == "CutinSuccess")
            ):
                break  # what he picked before may have been summoned already
            if (
                view not in ("CardMove", "CardLockon", "CardFlipTurn", "CardHappen", "BattleAttack", "ManaSet")
                or view == "ManaSet"
                and n
                or u
                and any(xs[m][1] == u for m in out)
            ):
                continue
            card = (
                0
                if view == "ManaSet"
                else r[4]
                or (
                    self.want[j][4]
                    if (j := self.paired(self.cursor + n))
                    else self.book.card(self.cursor + n)[0] if self.book.about[self.cursor + n] else 0
                )
            )
            k = (view, r[1] >> 16 & 255) if view == "CardMove" else (view, r[3]) if view == "CardLockon" else (view,)
            if why is not None and k != ("CardMove", why):
                continue
            if v := next((v for v in gone if (v == exact or v not in reserved)
                          and (v == u or not u and card and self.card(v) == card)), 0):
                gone.remove(v)
                took = True
                continue
            spot = (
                place(r[2])
                if view == "CardMove"
                else (
                    (r[1] & 1, r[2] & 255, r[2] >> 8)
                    if view == "CardLockon"
                    else (r[1] & 1, r[1] >> 8, 0) if view == "ManaSet" else place(r[1]) if view != "BattleAttack" else None
                )
            )
            if view == "CardMove" and spot[1] < 7 and spot[2] and not any(u and x[1] == u for x in xs):
                continue  # a material goes where its monster does not
            if kind is not None and k != kind:
                if through or kind in (("CardMove", 0), ("CardMove", 8)) and k in (("CardMove", 6), ("ManaSet",)):
                    continue  # what goes with them
                if (
                    view == "CardHappen"
                    and kind[0] == "CardMove"
                    and n + 1 < len(rows)
                    and rows[n + 1][0] == "CardMove"
                    and rows[n + 1][1] >> 16 & 255 == kind[1]
                ):
                    continue  # an effect by which it may be one of them
                break
            if exact:
                match = piles.menu_instance(xs, range(len(xs)), card, exact, *spot[:2], self.pile(*spot[:2]))
                if match is not None and match not in out:
                    out.append(match)
                    kind = None if through == 2 else k
                # A card outside this menu can belong to the next selector.
                # No other copy may be substituted for that departure.
                continue
            field = spot is not None and spot[1] < HAND and not spot[2]
            m = next(
                (m for m, x in candidates if field and m not in out and len(x) > 3 and x[3] == spot and (not card or x[0] == card)), None
            )  # what stands on the field is known by its place, whichever of its copies it is taken for
            if (m is None and n == 0 and view == "CardMove" and field and spot[0] == self.me
                    and not r[2] & (1 << 14) and u and u == self.uid(*spot) and r[4] and r[4] == self.card(u)):
                # My face-down card appears as a back in the other
                # player's list. Bind the immediate move by my public
                # zone and the exact local instance, without naming it.
                backs = [i for i, x in candidates if not x[0] and x[1] == u and x[2] == spot[1]]
                if len(backs) == 1:
                    m = backs[0]
            if view == "CardLockon" and r[3] == 2 and spot[1] in self.public.shown:
                # The index of a public reveal is stable until a card
                # enters or leaves that pile. A later reveal can name the
                # same item after other copies have acquired its name.
                shown = self.public.shown[spot[1]][spot[0]]
                m = next((i for i, x in candidates if i not in out and x[2] == spot[1] and x[0] == card
                          and shown.get(x[1]) == spot[2]), None)
                if m is None and spot[1] == EXTRA and spot[2] not in shown.values():
                    m = next((i for i, x in candidates if i not in out and x[2] == EXTRA and x[0] == card
                              and x[1] not in shown), None)
            if m is None and view == "CardLockon" and card and spot[1] in (GRAVE, OUT) and self.paired(self.cursor + n):
                # Another copy can arrive between targeting and resolution.
                # Match the name and source among the actual candidates.
                m = next((i for i, x in candidates if i not in out and x[2] == spot[1] and x[0] == card and x[1] == u), None)
                if m is None:
                    m = next((i for i, x in candidates if i not in out and x[2] == spot[1] and x[0] == card), None)
            if m is None and view == "CardMove" and spot[1] == HAND and (v := self.uid(*self.was(spot, n))) and (not card or self.card(v) == card):
                m = next((m for m, x in candidates if x[1] == v and m not in out), None)
            if (
                m is None
                and view == "CardMove"
                and card
                and spot[1] in (GRAVE, OUT)
                and (at := self.was(spot, n))[2] < self.e("DuelGetCardNum", *at[:2]) - 1
            ):
                v = self.uid(*at)
                m = next(
                    (m for m, x in candidates if v and x[1] == v and x[0] == card and m not in out), None
                )  # it is not the last one of its pile, where one goes first that was aimed at: its place says which
            if (m is None and view == "CardMove" and n == 0 and r[4] and spot[1] == GRAVE
                    and place(r[3])[:2] == (spot[0], HAND)
                    and u and self.card(u) == card and all(x[1] != u for x in xs)):
                # A previous promotion may have taken the ledger's copy
                # instead of its twin. A later row cannot reserve the
                # only remaining matching candidate for itself.
                pile = self.pile(*spot[:2])
                matches = [j for j, x in candidates if x[0] == card and x[2] == spot[1]
                           and x[1] in pile and x[1] not in taken]
                if (u not in pile and len(matches) == 1 and spot[2] == len(pile) - 1
                        and xs[matches[0]][1] == pile[-1] and self.card(pile[-1]) == card):
                    m = matches[0]
            if m is None:
                m = next(
                    (
                        m
                        for m, x in candidates
                        if u
                        and x[1] == u
                        and m not in out
                        and (not card or x[0] == card)
                        and not (field and x[2] >= HAND)
                        and not (
                            spot is not None
                            and card
                            and spot[1] != x[2] >= HAND
                            and u not in about[:n]
                            and any(y[0] == card and y[2] == spot[1] for y in xs)
                        )
                    ),
                    None,
                )
            if m is None and card and (not u or u & 1 == self.him or self.card(u) != card):
                m = (
                    next((m for m, x in candidates if x[0] == card and m not in out and x[1] == self.uid(*self.was(spot, n))), None)
                    if spot and spot[1] == EXTRA
                    else None
                )
            if m is None and card and (not u or u & 1 == self.him or self.card(u) != card or all(x[1] != u for x in xs)):
                m = next(
                    (
                        m
                        for m, x in sorted(candidates, key=lambda x: not (x[1][2] == DECK and x[1][0] == card and self.real(x[1][1]) == card))
                        if x[0] == card
                        and m not in out
                        and (spot is None or x[2] == spot[1])
                        and (u and u == own or not any(v == x[1] for v in about))
                    ),
                    None,
                )  # one that went back into the deck first
            if m is not None:
                out.append(m)
                kind = None if through == 2 else k
        return out

    def previous_commands(self, kind, sub):
        """A silent phase action can remove itself without a log row.
        An index in the next menu then denotes a different command."""
        if kind in (4, 5):
            self.offer = tuple(tuple(item) for item in self.e.list()["items"])
        gone = []
        for point in reversed(self.stack):
            if point.cursor != self.cursor or point.why == "mine":
                break
            if point.why != f"WaitInput {kind} {sub}" or not point.n:
                continue
            calls = point.ways[point.n-1]
            if (kind in (4, 5) and len(calls) == 1 and calls[0][:3] == ("DuelComDoCommand", self.him, d.NOWHERE)
                    and point.offer != self.offer):
                continue
            gone.append(calls)
        return gone

    def ways(self):
        """What the other player may answer to the open question by the log: each the calls that say it, the likeliest first."""
        e, him, (view, a, b, c, _) = self.e, self.him, self.waiting
        rows = self.rows()
        self.missing = self.short = self.none = None
        if view == "RunList" and d.display_list(b):
            return [[]]
        do = lambda *x: [("DuelComDoCommand", *x)]
        say = lambda v: [("DuelDlgSetResult", v)]
        if view == "RunList" and b in d.NAME_SEARCHES:
            # Only the immediate public notice within this interval
            # can answer the other seat's current name search.
            end = self.asked[self.next]["end"] if self.next < len(self.asked) else len(self.want)
            if (self.waiting != ("RunList",him,b,0,him) or e.waiting != self.waiting
                    or not 0 <= self.cursor < end <= len(self.want)):
                return []
            event = self.want[self.cursor]
            if len(event) == 5 and event[:4] == ["RunDialog",him,5,0]:
                if name := d.declaration_result(b,event[4]):
                    return [say(name)]
            return []
        if view == "RunDialog" and a == 11 and b == 56 and (mark := coin.choice(self)) is not None:
            self.stats["coin choice bound to public field status"] += 1
            return [say(mark)]
        if (view == "RunDialog" and a == 3 and b == battle.NEGATE_ATTACK
                and (answer := battle.negation(self)) is not None):
            self.stats["attack choice bound to public battle result"] += 1
            return [say(answer)]
        if view == "WaitInput" and a == 1:
            return [do(him, DECK, 0, 13)]
        if view == "WaitInput" and a <= 6:
            free = a in (2, 3, 6)
            if a in (4,5) and not self.soon():
                phase = piles.phase_activation(self)
                if not phase and (index := declared.phase_grave(self)) is not None:
                    phase = do(him,d.NOWHERE,index,3)
                if phase:
                    self.stats["phase activation bound to public arrival"] += 1
                    return [phase] if phase not in self.previous_commands(a,b) else []
            if a == 4 and not self.soon() and (payment := self.maintenance(rows)):
                return [payment]
            # A replacement effect can ask me a question before the
            # opponent's Tribute or summon has produced its first row.
            replace = (free and self.next < len(self.asked) and self.asked[self.next]["ask"][:2] == ["RunDialog", 3]
                       and rows and rows[0][0] == "CardHappen" and not rows[0][1] >> 14 & 1 and not rows[0][3] >> 16)
            act = None if self.soon() and not replace else self.deed(free)
            calls = act and self.offered(act)
            gone = self.previous_commands(a, b)
            due = [x for x in self.owed() if x != calls and x not in gone]
            told = next((5 if r[0] == "TurnChange" else r[2] for r in rows if r[0] in ("PhaseChange", "TurnChange")), None) if a in (2, 3) else None
            ks = [k for k in (5, 3, 4) if e("DuelComGetMovablePhase") >> k & 1] if a in (2, 3) else []
            if a == 2 and ks == [5, 3] and told == 5 and self.battle_skipped():
                told = 3
            go = [[("DuelComMovePhase", k)] for k in ([told] if told in ks else ks)]
            if a == 3 and act and act[1] == (3,) and self.battle_steps:
                # The End Step is entered only by leaving the free
                # battle command. A published Battle Step action instead
                # has to be made before leaving that step.
                timing = self.battle_steps.get(self.activation_at(self.cursor + act[3]))
                if timing == (4, 0) and d.battle_step(e) == (2, 0):
                    return go
                if timing == (2, 0) and not calls and self.visible_activation(self.cursor + act[3]):
                    self.missing = act
                    return []
            if calls:
                return (
                    [calls] * (calls not in gone) + due + go * (act[1] == (3,))
                )  # the time at a phase's end is one to activate something, too, and comes before the log says that it is over
            if a == 6 and rows and rows[0][0] == "ChainEnd":
                # Two effects may each grant a Normal Summon. If a link
                # has already ended, there is no eligible remaining hand
                # card for this mandatory summon. A cancel would reopen it.
                possible = [self.uid(him, HAND, i) for p, z, i, mask in self.e.commands()
                            if (p, z) == (him, HAND) and mask & ((1 << 4) | (1 << 6))]
                if possible and all(self.free(u) for u in possible):
                    self.none = possible
            self.missing = act
            last = self.stack[-1]
            if due:
                return due
            if a in (2, 3):
                if act and (a == 2 or any(r[0] == "BattleAttack" for r in itertools.takewhile(lambda r: r[0] != "PhaseChange", rows))):
                    return []
                if (a == 2 and ks == [5, 3] and told is None and self.soon()
                        and self.asked[self.next]["ask"] == ["RunDialog", 4, 1, 1]):
                    # The End Phase can offer a phase action which is
                    # absent in the actual card-only response. Inspect
                    # that flag in isolation before committing the exit.
                    with d.aside(e):
                        prompt = d.after(e, [("DuelComMovePhase", 5)])
                        if prompt == ("RunDialog", 4, 1, 3) and e.waiting[-1] == self.me:
                            return [[("DuelComMovePhase", 3)]]
                return go
            return (
                [] if last.why == "RunDialog 4 1" and last.ways[last.n - 1] == say(1) else [[("DuelComCancelCommand2", 0)]]
            )  # after "respond?" a cancel only asks that again
        if (getattr(self,"asked",None) and self.next < len(self.asked)
                and (view == "RunDialog" and a in (3,13)
                     and any(t in ((463,) if a == 3 else (218,362)) for t in
                             ([v for k,v in e.dialog()["mix"] if k == 1] if b == 1 else [b]))
                     or view == "RunList" and (b in (106,107,108,138)
                         or (getattr(self.public,"said",None) or {}).get("text") == 403
                         or b in (6,39) and (getattr(self.public,"said",None) or {}).get("text")==88))):
            # A deferred catch-up can hold several of our questions.
            # Events after the next one cannot identify the current
            # trigger, supply a missing summon receipt or identify a
            # blind selection not yet reported to this seat.
            end = self.asked[self.next]["end"]
            if not self.cursor <= end <= len(self.want):
                return []
            rows = rows[:end-self.cursor]
        if view=="WaitInput" and a==8 and not c and (i := eligibility.hidden_hand_summon(self)) is not None:
            if (him,HAND,i) not in e.slots() or not e("DuelComGetCommandMask",him,HAND,i)&d.TARGET:
                return []
            return [do(him,HAND,i,12)]
        about = [self.whose(n) for n in range(self.cursor, self.cursor + len(rows))]
        if view == "WaitInput" and a == 8 and rows and rows[0][0] == "CardLockon" and rows[0][3] == 0:
            # Choosing a pile, then one item within it, then opening the
            # pile again commits each target separately in selection order.
            locks = list(itertools.takewhile(lambda r: r[0] == "CardLockon" and r[3] == 0, rows))
            if len(locks) > 1:
                # A monster on the board can be picked between two
                # visits to the same pile. Keep that earlier lock in
                # place, sort only the references to this pile.
                ns = [self.cursor + i for i, r in enumerate(locks) if r[:4] == rows[0][:4]]
                if len(ns) > 1 and rows[0][2] & 255 in (GRAVE, OUT):
                    moves = [self.paired(n) for n in ns]
                    if all(moves) and all(place(self.want[m][2])[:2] == (rows[0][1] & 1, rows[0][2] & 255) for m in moves):
                        self.pairs.update(zip(ns, sorted(moves)))
                        self.ordered_locks.update(ns)
                        for n in ns:
                            about[n - self.cursor] = self.whose(n)

        def goal(uid):
            """Where the log puts a card, the word that says so: as part of what goes on now, if there is such a row."""
            card, now, end = (
                self.card(uid) if uid > 0 else 0,
                next((k for k, r in enumerate(rows) if r[0] in ("ChainEnd", "PhaseChange", "TurnChange")), len(rows)),
                len(rows),
            )
            if (rows and card and rows[0][0] == "CardMove" and rows[0][1] >> 16 & 255 == 3
                    and (rows[0][4] == card or not rows[0][4] and place(rows[0][2])[:2] == (him, DECK)
                         and uid in self.pile(him, DECK))):
                return rows[0][3]
            it, alike, token = (lambda r, u: u == uid), (lambda r, u: card and r[4] == card), (lambda r, u: not u and r[0] == "RunSpSummon")
            for same, upto in (it, now), (alike, now), (it, end), (alike, end), (token, end):
                for r, u in zip(rows[:upto], about):
                    v = r[3] if r[0] == "CardMove" else r[1]
                    if r[0] in ("CardMove", "RunSummon", "RunSpSummon") and place(v)[1] < 13 and not place(v)[2] and same(r, u):
                        return v
            return None

        if view == "WaitInput":
            there = {(p, z, i - (z in d.PILES)): (p, z, i) for p, z, i in e.slots() if e("DuelComGetCommandMask", p, z, i) & d.TARGET}
            if (a==9 and rows and rows[0][0]=="CardMove"
                    and (host:=declared.equip_host(self,there)) is not None):
                if not host:
                    return []
                self.stats["equip host bound to public attachment"] += 1
                return [do(*there[host],12)]
            if a == 8 and payments.hand_exit_prompt(self):
                slot = payments.banished_hand(self,choosing=True)
                if not slot or slot not in there:
                    return []
                self.stats["banished hand slot confirmed by departure"] += 1
                return [do(*there[slot],12)]
            if rows and rows[0][0] == "CardSwap" and a in (7, 8, 9):
                # The two players can be asked to place each other's
                # monsters. Both placements are in the single swap row.
                for value in rows[0][2:4]:
                    spot = place(value)
                    if spot in there:
                        return [do(*there[spot], 12)]
            if a in (7, 8):
                # Control exchange can move one monster in each direction.
                # Both sources and destinations are chosen before either
                # move. A prompt can be restricted to just one side.
                transfers = list(itertools.takewhile(
                    lambda r: r[0] == "CardMove" and r[1] >> 16 & 255 == 1, rows))
                if len(transfers) == 2 and all(place(r[2])[0] != place(r[3])[0] for r in transfers):
                    pair = {place(r[3 if a == 7 else 2]) for r in transfers}
                    visible = pair.intersection(there)
                    if len({s[0] for s in pair if s[1] < 7}) == 2 and len(visible) == 1:
                        return [do(*there[next(iter(visible))], 12)]
            if a == 7:
                if (paid:=self.tribute_placement()) is not None:
                    if not paid or paid not in there:
                        return []
                    self.stats["placement bound to paid summon command"] += 1
                    return [do(*there[paid],12)]
                if (b and c == -1 and rows and rows[0][:3] == ["CardMove",11<<16,him | DECK<<1]
                        and (named := self.reserved_set()) is not None):
                    # The card name is published on the following flip,
                    # but the very first move already states its zone.
                    # A later use of the same card cannot relocate it.
                    slot = place(rows[0][3])
                    if not named or b != named[0] or slot not in there:
                        return []
                    self.stats["revealed set at published position"] += 1
                    return [do(*there[slot],12)]
                if (b and rows and rows[0][:2] == ["CardMove",13<<16]
                        and (placed := self.deck_placement()) and placed[0]==b and placed[2] in there):
                    self.stats["deck placement at published position"] += 1
                    return [do(*there[placed[2]],12)]
                if (b and rows and rows[0][0] == "ChainEnd" and rows[0][3] == self.public.resolving
                        and self.stack and self.stack[-1].cursor == self.cursor):
                    # If taking control of the selected monster requires
                    # a zone, *every* such placement would emit its move.
                    # The real link already ended with no transfer.
                    picked = self.stack[-1]
                    last = picked.ways[picked.n - 1] if picked.n else []
                    if (picked.why.startswith("WaitInput 9 ") and len(last) == 1
                            and last[0][0] == "DuelComDoCommand" and last[0][4] == 12
                            and last[0][2] < 7 and self.uid(*last[0][1:4]) == b
                            and all(p != last[0][1] and z < 7 for p, z, _ in there)):
                        return []
                v = (
                    rows[0][3]
                    if rows and rows[0][0] == "CardMove" and b and place(rows[0][3])[1] < HAND
                    and (self.uid(*place(rows[0][2])) == b or rows[0][4] and rows[0][4] == self.card(b) and place(rows[0][2])[1] == OUT)
                    else goal(b)
                )
                zone = v is not None and next((s for s in there if s[:2] == place(v)[:2]), None)
                if not zone and rows and rows[0][0] == "CardMove" and not rows[0][4]:
                    zone = next((s for s in there if s[:2] == place(rows[0][3])[:2]), None)  # a card that is not named
                return [do(*there[zone], 12)] if zone else [do(*s, 12) for s in there.values()]
            taken = self.picked("%s %d %d" % (view, a, b))
            if a==9 and rows and rows[0][0]=="ManaSet" and (slot:=payments.active_counters(self,there)):
                self.stats["counter donor from the next public debit"] += 1
                return [do(*slot,12)]
            if a == 8 and rows and rows[0][0] in ("ManaSet", "BattleRun") and (cost := self.counter_payment(there, taken)):
                self.stats["counter target from public removals"] += 1
                return [do(*cost, 12)]
            left = [s for s in there if there[s] not in taken]
            if (a == 8 and not taken and rows and rows[0][0] == "CardLockon"
                    and (target := declared.command(self,there)) is not None):
                if not target:
                    return []
                self.stats["command bound to declared target"] += 1
                return [do(*there[target],12)]
            if (a==8 and not taken and len(rows)>=4 and rows[0][:2]==["CardMove",8<<16]
                    and (released:=self.single_tribute(left))):
                self.stats["tribute bound to normal summon"] += 1
                return [do(*there[released],12)]
            if (a == 8 and not taken and rows and rows[0][:2] == ["CardMove",10<<16] and self.next<len(self.asked)
                    and not self.public.chain and not self.public.activating
                    and self.e("DuelGetCurrentPhase")==5 and (slot := place(rows[0][2])) in there):
                question = self.asked[self.next]
                if self.end_discard(self.want[self.cursor:question["end"]],question):
                    self.stats["hand limit discard at recorded index"] += 1
                    return [do(*there[slot],12)]
            if (a == 8 and not taken and rows and rows[0][0] in ("CardLockon","CardMove")
                    and (slot := piles.revival_command(self,left))):
                self.stats["ritual revival from public exits"] += 1
                return [do(*there[slot],12)]
            if (a == 8 and not c and not taken and rows and rows[0][:2] == ["CardMove",1<<24]
                    and self.public.said == dict(text=70,mix=[]) and self.next < len(self.asked)
                    and (proof := eligibility.summoned_payment(self,self.cursor,self.asked[self.next]["end"]))):
                if self.waiting!=("WaitInput",8,38,0,him) or e.waiting!=self.waiting or proof[0] not in left:
                    return []
                self.stats["public banish cost after summon"] += 1
                return [do(*there[proof[0]],12)]
            if (a == 8 and c == 2 and rows and rows[0][:2] == ["CardMove",0]
                    and (choice := payments.ritual(self,there,taken)) is not None):
                self.stats["ritual payment bound to grave arrivals"] += 1
                return [do(*choice,12)]
            if (a == 8 and not c and not taken and rows and rows[0][:4] == ["CardLockon",him,DECK,2]
                    and self.next < len(self.asked)
                    and self.public.said == dict(text=341,mix=[])
                    and (proof := eligibility.two_disclosures(self,self.cursor,self.asked[self.next]["end"]))
                    and eligibility.eligible_comparison(self,proof)
                    and self.public.chain[self.public.resolving-1]["card"] == b
                    and (source := (him,HAND,proof[1])) in left):
                self.stats["concealed comparison bound to hand slot"] += 1
                return [do(*there[source],12)]
            if (a == 8 and not taken and rows and rows[0][0] == "CardLockon"
                    and (locked := piles.chained_grave_target(self,there)) is not None):
                if not locked:
                    return []
                self.stats["response targets bound before later promotions"] += 1
                return [do(*there[locked],12)]
            if (a == 8 and not taken and rows and rows[0][0] == "CardLockon"
                    and (locked := piles.reactivated_lock(self,there))):
                self.stats["target order before a second activation"] += 1
                return [do(*there[locked],12)]
            if a == 8 and rows and rows[0][0] == "CardLockon" and (locked := self.remaining_locks(there)):
                self.stats["target bound by promoted group"] += 1
                return [do(*there[locked], 12)]
            if (a == 8 and not taken and rows and rows[0][0] == "BattleAttack"
                    and rows[0][1] & 1 == him and 0 <= rows[0][3] < 7):
                # The declaration already identifies the chosen target.
                # A later damage mismatch cannot be fixed by cancelling it.
                target = rows[0][2], rows[0][3], 0
                if target in there:
                    return [do(*there[target], 12)]
            if a == 9 and not c and not taken and len(there) == 2 and rows and rows[0][0] == "ChainEnd":
                if transfer := self.resolved_level(there):
                    self.stats["target bound to public level change"] += 1
                    return [transfer]
                if transfer := observed_values.level_transfer(self,there,delayed=True):
                    self.stats["level selection checked against visible values"] += 1
                    return observed_values.ordered(self,transfer,[do(*slot,12) for slot in there.values()])
                if transfer := observed_values.paired_selection(self,there):
                    self.stats["level order from subsequent public materials"] += 1
                    return observed_values.ordered(self,transfer,[do(*slot,12) for slot in there.values()])
            if (a==9 and c==-1 and not taken and rows and rows[0][0]=="CardLockon"
                    and (slot:=declared.highlighted_exit(self,there))):
                self.stats["resolution target bound by field exit"] += 1
                return [do(*slot,12)]
            if a == 9 and not taken and (target := self.newly_negated(rows)) in there:
                return [do(*there[target], 12)]
            if (a == 9 and not taken and rows and rows[0][0] == "CardMove"
                    and (self.public.said or {}).get("text") == 111):
                # The receiving monster is explicitly named by the
                # destination zone of its new Xyz material.
                owner, zone, depth = place(rows[0][3])
                host = owner, zone, 0
                if zone < 7 and depth and host in there and place(rows[0][2])[1] >= HAND:
                    return [do(*there[host], 12)]
            if a == 9 and not taken and (target := self.announced_target(rows, there)) is not None:
                return target
            ends, off = [[("DuelComCancelCommand2", 1)]] if c > 0 and c & 5 else [], [[("DuelComCancelCommand2", 0)]] if c > 0 and c & 2 else []
            if a == 8 and not taken and (slot := self.replacement_target(b, rows, left)):
                return [do(*there[slot], 12)]
            if a == 8 and (slot := self.overlay_member(b, rows, left, taken)):
                return [do(*there[slot], 12)]
            if a == 8 and ends and self.paid_grave_group(rows, taken):
                return ends
            if a == 8 and (group := self.synchro_group(b, rows, left, taken, ends)) is not None:
                return group
            if a == 8 and not taken and (tuner := self.synchro_tuner(b, rows, left)):
                return [do(*there[tuner], 12)]
            if a == 8 and (header := self.ritual_pile(b, rows, left, taken)):
                return [do(*there[header], 12)]
            if a == 8 and (slot := self.tribute_member(rows, left, taken) or self.ritual_member(rows, left, b)):
                return [do(*there[slot], 12)]
            if (a==8 and rows and rows[0][:2]==["CardMove",0] and place(rows[0][2])[1]<7
                    and place(rows[0][3])[1]==GRAVE
                    and (self.public.said or {}).get("text")==92
                    and (command:=payments.fusion_exits(self,there,taken))):
                self.stats["fusion selection verified by public exits"] += 1
                return [command]
            if a == 8 and (group := self.materials(rows, there, taken, ends)):
                return group
            if (a == 8 and not taken and rows and rows[0][0] == "CardMove"
                    and not (rows[0][1] >> 16 & 255) and place(rows[0][3])[1] == GRAVE):
                # For a direct send to the grave, the hand slot takes
                # precedence over a generic summon hint. Tribute moves
                # can instead precede the monster being chosen now.
                source = place(rows[0][2])
                if (source in left and all(s[:2] == (him, HAND) for s in left)
                        and rows[0][4] and self.card(self.uid(*source)) == rows[0][4]):
                    return [do(*there[source], 12)]
            slots = [*there, *[s for s in ((p, z, i - (z in d.PILES)) for p, z, i in taken) if s not in there]]
            ids = [self.uid(*s) for s in slots]
            options = [(self.card(u), u, s[1], s) for u, s in zip(ids, slots)]
            noted = self.chosen(options, rows, about, ROLE.get(b) if b < 1000 else None)
            if a == 8 and rows and rows[0][0] == "CardMove" and place(rows[0][2])[1] == GRAVE and place(rows[0][3])[1] == OUT:
                noted = self.copies(options, noted)
            near = [slots[n] for n in noted]
            near = [s for s in near if s in left]
            if (
                not near
                or rows
                and (
                    rows[0][0] == "CardLockon"
                    and rows[0][2] & 255 in d.PILES
                    or a == 9
                    and rows[0][0] == "CardMove"
                    and place(rows[0][2])[1] in (GRAVE, OUT)
                    and (*place(rows[0][2])[:2], -1) in left
                )
            ):  # the next one lies in a pile, which is opened
                done = [self.uid(*s) for s in slots if s not in left]
                r = next((r for r, u in zip(rows, about) if r[0] in ("CardMove", "CardLockon") and not (u and u in done)), None)
                at = (*((r[1] & 1, r[2] & 255) if r[0] == "CardLockon" else place(r[2])[:2]), -1) if r else None
                if at in left:
                    near = [at]
            if not near and rows and rows[0][0] == "CardMove":  # where a card goes to, or the monster whose material goes
                to, frm = place(rows[0][3]), place(rows[0][2])
                near = [s for s in left if s[:2] == to[:2] and to[1] < HAND and rows[0][1] >> 16 & 255 == 1] or [
                    s for s in left if s[:2] == frm[:2] and frm[1] < 7 and frm[2]
                ]
            why = ROLE.get(b) if b < 1000 else None
            here = next(
                (
                    (n, place(r[2]))
                    for n, r in enumerate(
                        itertools.takewhile(lambda r: r[0] not in ("ChainEnd", "ChainRun", "PhaseChange", "TurnChange", "HandShuffle"), rows)
                    )
                    if r[0] == "CardMove" and place(r[2])[:2] == (him, HAND) and why in (None, r[1] >> 16 & 255)
                ),
                None,
            )
            hand = [s for s in left if s[:2] == (him, HAND)]
            if (
                a == 8
                and hand
                and here
                and (not near or near[0][:2] == (him, HAND))
                # the card of his hand that moves next is the one, by its place there; if it is not offered, it is one nobody has seen, and of the
                # kind that is
            ):
                at = self.was(here[1], here[0])
                u = self.uid(*at)
                if at in left:
                    near = [at]
                elif self.free(u) and not near and len(hand) == len(left):
                    self.short = u, [self.card(self.uid(*s)) for s in hand], [self.uid(*s) for s in hand]
            if (
                a == 8
                and hand
                and not here
                and not near
                and not ends
                and not off
                and len(hand) == len(left)
                and rows
                and next((r[0] for r in rows if r[0] not in ("CardLockon", "RunDialog")), None) in ("ChainEnd", "LifeDamage", "DeckShuffle")
            ):
                self.none = [self.uid(*s) for s in hand]  # nothing goes from his hand: he has none that could
            under = {}
            [
                under.setdefault(place(r[2])[:2], n)
                for n, r in enumerate(itertools.takewhile(lambda r: r[0] == "CardMove" and r[1] >> 16 & 255 == 0, rows))
                if place(r[2])[2] and place(r[3])[1] == GRAVE
            ]
            if under and len(near) > 1:
                near.sort(key=lambda s: under.get(s[:2], 99))  # the cards under Xyz Monsters leave in the order these were picked
            near = [s for s in near if s in left][:1]
            first, rest = [do(*there[s], 12) for s in near], [do(*there[s], 12) for s in left if s not in near]
            if near and off and rows and rows[0][0] == "CardLockon" and about[0] and about[0] not in ids:
                return off + first + rest  # he went a step back before
            # An empty mandatory target list has no legal cancellation.
            # Sending one would only reopen this unchanged prompt.
            return first + ends + rest + off
        if view == "RunDialog":
            if a == 2 and self.room:
                # A Room client acknowledges a reveal. Sending zero
                # instead can change the following response window.
                return [say(1)]
            if a == 3:
                if (b==353 and not c and rows and rows[0][0]=="CardHappen"
                        and self.replacement_before_close()):
                    self.stats["replacement confirmed by public protection"] += 1
                    return [say(1)]
                if (b == 1 and c and rows and rows[0][0] == "CardLockon"
                        and declared.optional_activation(self,c,e.dialog()["mix"])):
                    self.stats["optional effect confirmed by declared targets"] += 1
                    return [say(1)]
                if b==83 and rows and rows[0][0]=="CardMove" and continuation.finished_transfers(self):
                    self.stats["selection complete at published grave arrivals"] += 1
                    return [say(0)]
                if (b==1 and c and rows and rows[0][0]=="ChainEnd"
                        and (change:=observed_values.increase(self,c,delayed=True))):
                    self.stats["activation checked against visible attack and defense"] += 1
                    return observed_values.ordered(self,change,[say(1),say(0)])
                if (b==1 and 0<c<65536 and rows and rows[0][0]=="CardHappen"
                        and self.waiting==getattr(e,"waiting",None)==("RunDialog",3,1,c,him)
                        and self.next<len(self.asked)
                        and (proof:=eligibility.hand_replacement(self,self.cursor,self.asked[self.next]["end"]))
                        and c in self.pile(him,HAND) and self.card(c)==proof[1]
                        and e.dialog()["mix"]==[[1,226],[d.INS_CARD,proof[1]]]):
                    self.stats["battle replacement bound to hand position"] += 1
                    return [say(int(c==proof[0]))]
                if (b in (35, 93) and not c and rows and rows[0][0] in ("RunSpSummon", "CardMove")
                        and continuation.another(self, b, e.dialog()["mix"])):
                    self.stats["repeat confirmed by public group"] += 1
                    return [say(1)]
                if (b == 1 and 0 < c < 65536 and rows and rows[0][0] in ("CardMove", "CardLockon")
                        and continuation.confirmed(self, c, e.dialog()["mix"])):
                    self.stats["continuation confirmed by public resolution"] += 1
                    return [say(1)]
                if (b == 351 and not c and self.waiting[-1] == him and rows and rows[0][0] == "CardLockon"
                        and (shown := eligibility.shown_cost(self))
                        and e.dialog()["mix"] == [[1,595],[5,shown[2]]]):
                    return [say(1)]
                if b == 351 and eligibility.anonymous_before_disclosure(self):
                    return [say(1)]
                if (b == 1 and rows and rows[0][0] == "LifeDamage" and self.waiting[-1] == him
                        and (uid := eligibility.field_response(self,self.cursor,paid=True))
                        and c & 0xffff == uid and c >> 24
                        and e.dialog()["mix"] == [[1,270],[5,self.card(uid)],[5,self.card(uid)]]):
                    return [say(1)]
                if b == 93 and (more := piles.revealed_graves(self)) is not None:
                    return [say(more)]
                if b == 93 and rows and rows[0][0] == "CardLockon" and piles.reactivated_lock(self):
                    return [say(1)]
                if b == 1 and (draw := self.shown_draw_slot()) and draw[1] == draw[2]:
                    return [say(1)]
                if b == 1 and (cost := self.own_activation_cost(e.dialog()["mix"], c & 0xffff)) is not None:
                    return [say(cost)]
                if b == 1 and not c and self.opposing_tribute(e.dialog()["mix"]):
                    self.stats["opposing tribute confirmed by public summon"] += 1
                    return [say(1)]
                words = [v for k, v in e.dialog()["mix"] if k == 1][:1] if b == 1 else [b]
                if (words in ([463],[724]) and (b != 1 or c)
                        and (change := self.resolved_change(race=words == [724]))):
                    stat = "level" if words == [463] else "race"
                    self.stats[f"public {stat} change at resolution"] += 1
                    return [change]
                if b == 1 and words == [232] and self.paid_maintenance(c,e.dialog()["mix"]):
                    self.stats["maintenance confirmed by public LP debit"] += 1
                    return [say(1)]
                # Compare levels over the same public interval as shown_.
                # No extra identity lookups are needed for the later rows.
                if words == [463] and self.next < len(self.asked):
                    rows = self.want[self.cursor:self.asked[self.next]["end"]]
                if b==1 and words==[191] and self.deck_activation(c):
                    self.stats["activation at published spell or trap position"] += 1
                    return [say(1)]
                if words == [784]:
                    if b == 784 and continuation.placement_declined(self):
                        self.stats["placement declined by public return to hand"] += 1
                        return [say(0)]
                    if continuation.field_placement(self,c,e.dialog()["mix"] if b == 1 else None):
                        self.stats["placement confirmed by public field arrival"] += 1
                        return [say(1)]
                    return [say(0), say(1)]
                if b == 1 and c and words == [463] and (change := self.summoned_level(c,rows)):
                    self.stats["summoned level confirmed by public materials"] += 1
                    # A later activation can change a new material's
                    # printed Level. Retain the other answer in that case.
                    before = itertools.takewhile(lambda r:r[:3]!=["CardMove",3<<16,him|EXTRA<<1],rows)
                    return [change,say(0)] if any(r[0]=="ChainSet" for r in before) else [change]
                if b==1 and c and words==[463] and (change:=self.summoned_level(c,rows,rank=True)):
                    # Alternate Xyz procedures can waive the ordinary level requirement.
                    return [change,say(0)]
                if b == 96 and self.end_step_announced():
                    return [say(0)]
                if b == 125 and self.stack and self.stack[-1].cursor == self.cursor:
                    # When exactly one monster was used as the stack,
                    # its attachment is followed immediately by the
                    # summon. Adding another would change the public log.
                    prev = self.stack[-1]
                    first = prev.ways[prev.n - 1] if prev.n else []
                    if (first and first[0][0] == "DuelComDoCommand" and first[0][-1] == 12
                            and len(rows) > 1 and rows[0][0] == rows[1][0] == "CardMove"
                            and place(rows[0][2]) == first[0][1:4] and place(rows[0][3])[2]
                            and place(rows[0][3])[:2] == place(rows[1][3])[:2]
                            and place(rows[1][2])[1] == EXTRA and rows[1][1] >> 16 & 255 == 3):
                        return [say(0)]
                if words and (transfer := self.public_transfer(words[0], rows)) is not None:
                    return [say(transfer)]
                if (said := self.yes(words, rows)) is not None:
                    return [say(said), say(1 - said)]
            if a == 3 and b == 1:
                n = next(
                    (
                        n
                        for n, r in enumerate(rows)
                        if r[0] == "CardHappen"
                        and (about[n] == c & 0xFFFF and r[3] >> 16 == c >> 24 or place(r[1])[1] > OUT and r[2] == self.first(self.card(c & 0xFFFF)))
                    ),
                    None,
                )
                m = next((n for n, r in enumerate(rows) if r[0] in ("PhaseChange", "TurnChange")), 99)
                if d.COUNTED[0] in (words := [v for k, v in e.dialog()["mix"] if k == 1]) or d.COUNTED[1] in words:
                    return [say(1), say(0)] if self.counts(c & 0xFFFF, rows, about) else [say(0), say(1)]
                if (
                    (words := [v for k, v in e.dialog()["mix"] if k == 1])
                    and c & 0xFFFF
                    and not c >> 24
                    and words[0] in SUMMON
                    and (
                        v := next(
                            (r for r, u in zip(rows[:6], about) if r[0] == "CardMove" and (u == c & 0xFFFF or r[4] == self.card(c & 0xFFFF))), None
                        )
                    )
                ):
                    return [say(1), say(0)] if v[1] >> 16 & 255 == 3 else [say(0), say(1)]
                if (
                    words and words[0] == 270 and rows and rows[0][0] in ("ChainSet", "CardLockon", "CardMove", "RunDialog")
                ):  # whether he uses what the card can do when it is activated, too: whether its link does anything
                    link = next((r[3] for r in rows[:12] if r[0] == "ChainSet"), 0)
                    k = next((k for k, r in enumerate(rows) if r[0] == "ChainRun" and r[3] == link), None)
                    k = k and next((j for j in range(k, min(len(rows), k + 4)) if rows[j][0] == "ChainStep"), None)
                    return [say(0), say(1)] if k is not None and k + 1 < len(rows) and rows[k + 1][0] == "ChainEnd" else [say(1), say(0)]
                if not c >> 24 and n is None:
                    return (
                        [say(1), say(0)] if rows and rows[0][0] == "CardMove" and rows[0][1] >> 16 & 255 == 8 else [say(0), say(1)]
                    )  # whether he Tributes for the summon
                return [say(1), say(0)] if n is not None and n < m else [say(0), say(1)]
            if a == 3:
                return [say(0), say(1)] if rows and rows[0][0] == "ChainEnd" else [say(1), say(0)]  # what he agrees to is mostly seen
            if a == 4 and b == 1:  # the engine says with the question whether he can use anything: 1 a card, 2 what the time itself offers
                if c==1 and control.expires_first(self):
                    self.stats["earlier control change expired without a move"] += 1
                    return [say(1)]
                if (c & 1 and self.waiting[-1] == him and rows and rows[0][0] == "CardFlipTurn"
                        and eligibility.field_response(self,self.cursor,paid=True)):
                    return [say(1)]
                if rows and rows[0][0] == "ChainRun" and self.public.chain:
                    # The existing link resolves next. No new response
                    # was added at this window.
                    return [say(0)]
                act = not self.soon() and self.deed(False)
                if not c:
                    # This window has neither a card nor a phase action.
                    # Any later activation must arise in a later window
                    # or requires the hidden eligibility to be corrected.
                    return [say(0)]
                if c & 1 and self.immediate_response(self.cursor):
                    if self.automatic_after_draw():
                        self.stats["automatic effect after draw response"] += 1
                        return [say(0)]
                    self.stats["public response before priority"] += 1
                    return [say(1)]
                if act and self.battle_steps and self.later_battle_window(self.cursor + act[3]):
                    self.stats["early battle responses excluded"] += 1
                    return [say(0)]
                if act and act[3] and self.permitted_flip(self.cursor) == act:
                    timing = self.battle_steps.get(self.cursor+act[3]+1)
                    if timing is not None and timing != d.battle_step(e):
                        return [say(0)]
                    return [say(int(bool(c & 1 or c & 2 and self.public.chain)))]
                if (act and not act[3] and c & 1 and not self.public.chain
                        and self.battle_steps.get(self.activation_at(self.cursor)) == (1, 0)
                        and d.battle_step(e) == (1, 0) and self.visible_activation(self.cursor, 1)):
                    # The source may only be offered in a subsequent
                    # response window of this same Start Step.
                    return [say(int(self.start_step_response()))]
                if c & 2 and not self.soon() and self.maintenance_source(rows):
                    # After a pass the engine applies the last upkeep
                    # automatically. The two subsequent timing windows
                    # distinguish that path from selecting it manually.
                    prompts = itertools.takewhile(lambda q: q["end"] == self.cursor + 3, self.asked[self.next:])
                    if sum(q["ask"][:3] == ["RunDialog", 4, 1] for q in prompts) > 1:
                        return [say(0)]
                    if (self.next < len(self.asked) and self.asked[self.next]["end"] == self.cursor + 3
                            and self.asked[self.next]["ask"] == ["RunDialog", 4, 1, 1]):
                        # Passing would open our card response *before*
                        # the payment. It was already paid at our prompt.
                        with d.aside(e):
                            prompt = d.after(e, say(1))
                            if prompt and prompt[:2] == ("WaitInput", 4) and self.maintenance(rows):
                                return [say(1)]
                if (c & 2 and act and not act[3] and self.public.chain and not self.public.resolving
                        and rows[0][0] == "CardFlipTurn"
                        and all(link.get("state") == 0 for link in self.public.chain)
                        and (source := self.activation_at(self.cursor)) is not None
                        and (source not in self.battle_steps or self.battle_steps[source] == d.battle_step(e))
                        and self.visible_activation(self.cursor, self.public.chain[-1]["number"] + 1, same_zone=True)):
                    # The opponent's set card has already opened the
                    # next link in this response window.
                    return [say(1)]
                if (c==2 and act and not act[3] and rows[0][0]=="CardHappen"
                        and self.disclosed_continuation(act)):
                    self.stats["continuation proved by next chain link"] += 1
                    return [say(1)]
                if (c == 3 and act and not act[3] and self.public.chain and not self.public.resolving
                        and rows[0][0] == "CardHappen"
                        and self.visible_activation(self.cursor, self.public.chain[-1]["number"] + 1)):
                    # The other seat added a public link before our next
                    # response. The activation can be behind a second
                    # menu, so the first command mask alone is insufficient.
                    return [say(1)]
                if c & 1 and self.soon() and self.asked[self.next]["ask"][:2] == ["WaitInput", 7]:
                    with d.aside(e):
                        pending = d.after(e, say(1))
                        if pending and pending[:2] == ("WaitInput", 4) and self.return_command():
                            return [say(1)]
                if (c & 1 and not act and not self.soon() and rows and rows[0][0] == "CardMove"
                        and place(rows[0][2])[0] == him and place(rows[0][2])[1] < HAND
                        and e("DuelGetCurrentPhase") in (1, 5)):
                    # Maintenance actions can be ordered without a
                    # CardHappen. Opening the phase list makes it possible
                    # to apply the recorded departure before another cost.
                    with d.aside(e):
                        pending = d.after(e, say(1))
                        if pending and pending[:2] == ("WaitInput", 4) and any(
                                x[0] == rows[0][4] or about[0] and about[0] in (x[1], x[5])
                                for x in self.items()):
                            return [say(1), say(0)]
                if act and c & 3 and (sure := self.offers(act)) is not None:
                    if sure is LATER_COMMAND:
                        self.stats["priority resolved by public response window"] += 1
                        return [say(0)]
                    return [say(sure), say(1 - sure)]
                return [say(1), say(0)] if c & 3 and act else [say(0), say(1)] if act or c & 2 else [say(0)]
            if a == 4:
                return [say(1), say(0)]
            if a == 5:
                # This is a client acknowledgement, not a choice by the
                # opponent. Declining lists the same triggers one by one
                # and reopens the same question without a public event.
                return [say(1)] if self.room else [say(1), say(0)]
            if a == 6:
                items = e.dialog()["items"]
                on = [i for i, x in enumerate(items) if x[1]]
                if b == 260 and (kind := self.public_card_type(rows)):
                    matches = [i for i in on if items[i][0] == kind]
                    if len(matches) == 1:
                        return [say(matches[0])]
                if (b == 368 and rows and rows[0][0] == "CardMove" and rows[0][1] >> 16 & 255 == 3
                        and place(rows[0][3])[1] < 7):
                    # The dialog asks whose field to summon to. It is
                    # answered before the client asks for a specific zone.
                    side = 369 if place(rows[0][3])[0] == him else 370
                    available = [i for i in on if items[i][0] == side]
                    if len(available) == 1:
                        return [say(available[0])]
                stop = [i for i in on if e("DuelDlgGetSelectItemDefault", i) & 255]
                told = [r[3] for r in rows[:4] if r[0] == "RunDialog" and r[1] == him and r[2] == 4][:1]
                words, r = [v for k, v in e.dialog()["mix"] if k == 1][:1] if b == 1 else [b], rows[0] if rows else None
                way = None
                if 763 in words and r and r[0] == "CardMove":
                    way = 584 + (place(r[2])[0] != him)  # whose deck
                if 231 in words:
                    way = next((193 if x[2] == 3 else 194 for x in rows if x[0] == "PhaseChange"), None)
                if 346 in words:
                    way = 493 if r and r[0] == "CardLockon" else 492 if r and r[0] == "CardMove" and place(r[2])[1] == HAND else 494
                if told and told[0] >= SYSTEM and not any(x[0] in told for x in items) and all(x[0] < SYSTEM for x in items):
                    return [say(i) for i in on if i == (told[0] >> 16) - 10] + [
                        say(i) for i in on if i != (told[0] >> 16) - 10
                    ]  # the log names the card's own line
                if way is None and r and r[0] == "CardHappen":
                    way = next((x[0] for x in items if x[0] >= SYSTEM and (x[0] >> 16) + 1 == r[3] >> 16), None)
                if way is not None:
                    told = [way]
                return [say(i) for i in on if items[i][0] in told] or [say(i) for i in on if i not in stop] + [say(i) for i in stop] or [say(0)]
            if a == 7:
                return [[("DuelComMovePhase", k)] for k in (3, 4, 5) if e("DuelComGetMovablePhase") >> k & 1]
            if a == 10:
                stances = d.STANCES.get(c >> 16, (0,))
                v = goal(c & 0xFFFF)
                if (announced := self.flip_position(c & 0xFFFF)) is not None:
                    v = announced
                elif (rows and rows[0][0] == "CardFlipTurn" and not rows[0][2] and c & 0xFFFF
                        and self.uid(*place(rows[0][1])) == c & 0xFFFF):
                    v = rows[0][1]
                stance = (
                    None if v is None else 0 if v >> 14 & 3 == 1 else 1 if v >> 14 & 1 and 1 in stances else 2
                )  # 2: face-down, or in Defense Position where that is one with it
                if stance == 2 and 2 not in stances and 1 in stances:
                    stance = 1  # the second button sets the card face-down
                return [say(stances.index(stance))] if stance in stances else [say(k) for k in range(len(stances))]
            told = [r[3] for r in rows[:6] if r[0] == "RunDialog" and r[1] == him and r[2] in (5, 6, 7)]
            if a == 8:
                return [say(k) for k in sorted((k for k in range(1, 32) if c >> k & 1), key=lambda k: (k not in told, k))]
            if a == 9:
                return [say(1 << k) for k in sorted((k for k in range(1, 8) if c >> 16 + k & 1), key=lambda k: (k not in told, k))]
            if a == 13:
                if b==218 and (change:=observed_values.target_level(self,c)):
                    return observed_values.ordered(self,change,[say(k) for k in range(
                        c>>16&15,(c>>24&255)+1,c>>20&15 or 1)])
                if (b==362 and rows and rows[0][0]=="ChainEnd" and (change:=self.resolved_level())):
                    self.stats["numeric choice verified by source level"] += 1
                    return [change]
                if b==301 and rows and rows[0][0]=="LifeDamage" and (amount:=payments.lp_units(self)):
                    self.stats["numeric LP cost confirmed by debit"] += 1
                    return [say(amount)]
                if queued.empty_cost(self):
                    amount = queued.observed_count(self)
                    return [say(amount)] if amount else []
                if queued.equipment_prompt(self):
                    paid = queued.equipment_count(self)
                    return [say(paid)] if paid else []
                if amount := self.counter_quantity():
                    self.stats["number bound by removed counters"] += 1
                    return [say(amount)]
                if b==317 and rows and rows[0][0]=="ManaSet" and (amount:=payments.active_counters(self)):
                    self.stats["number bound by delayed counter payment"] += 1
                    return [say(amount)]
                if b == 753 and payments.hand_exit_prompt(self):
                    amount = payments.banished_hand(self)
                    if amount is None:
                        return []
                    self.stats["number bound by hand departures"] += 1
                    return [say(amount)]
                # The next public moves give the size of a cost even
                # when an unknown deck makes the private engine's
                # number range narrower than the one the player saw.
                if paid := self.paid_count():
                    return [say(paid)]
                if any(v in (218, 362) for v in ([v for k, v in e.dialog()["mix"] if k == 1] if b == 1 else [b])) and (
                    n := self.tuned(rows) or max((abs(x - y) for x, y in self.shown_(0).values()), default=0)
                ):
                    return [say(k) for k in sorted(range(c >> 16 & 15, (c >> 24 & 255) + 1, c >> 20 & 15 or 1), key=lambda k: k != n)]
                number = [r[3] for r in rows[:6] if r[0] == "RunDialog" and r[1] == him and r[2] == 8]
                shown = sum(1 for _ in itertools.takewhile(lambda x: x[1][0] == "CardLockon" and x[1][2] >> 8 == x[0], enumerate(rows)))
                moved = sum(1 for _ in itertools.takewhile(lambda r: r[0] == "CardMove", rows))
                return [
                    say(k)
                    for k in sorted(
                        range(c >> 16 & 15, (c >> 24 & 255) + 1, c >> 20 & 15 or 1), key=lambda k: (k not in number, k not in (shown, moved), k)
                    )
                ]
            if a in (11, 12):
                return [say(k) for k in range(2)]
            return [d.unoffered(e, view, a, b, c, FIRST)]
        items = e.list()
        low, high, multi = items["min"], items["max"], bool(items["multi"])
        if (b in (6,39) and not multi and low==high==1 and rows and rows[0][:2]==["CardMove",0]
                and (self.public.said or {}).get("text")==88):
            # Do not expand unchosen private deck rows into names.
            cards = [[0 if x[2]==DECK else x[0],x[1],x[2]] for x in items["items"]]
            if (group:=piles.recovered_group(self,cards)) is not None:
                self.offer = [u for _,u,_ in cards]
                if group:
                    self.stats["recoveries bound by arrival and confirmed prefix"] += 1
                return group
        xs = self.items()
        # An anonymous card can pass the first selection yet leave a
        # mandatory follow-up empty. Never send a fictitious index to
        # the engine, even for a list the client normally accepts itself.
        if low > len(xs):
            return []
        if b == 138:
            # A blind list hides its permutation from the player. The
            # log identifies what left the already revealed group. Match
            # it in this simulation only, without submitting candidate
            # indices or exposing the permutation to the SDK.
            if multi or not xs:
                return []
            if low == high == 1 and not any(self.public.shown[DECK]):
                from .reciprocal import paired
                if paired(self,xs) is not None:
                    # One representative of a fully anonymous menu.
                    # Only the received exits determine the cards.
                    self.stats["paired anonymous selections"] += 1
                    return [d.submit(e,view,b,dict(api="blind",args=[0]))]
            if (self.cursor >= len(xs) and self.next < len(self.asked)
                    and self.asked[self.next]["end"] == self.cursor):
                player, zone = self.me, DECK
                moved = self.blind_placement(len(xs))
                if (moved is None and low==high==1 and len(xs)==len(self.public.shown[zone][player])
                        and all(x[:3]==[0,0,DECK] for x in xs)):
                    from .display import remaining_choice
                    moved = remaining_choice(self,self.public.shown[zone][player],CARD_TYPES)
                    if moved:
                        self.stats["blind choice bound by the remaining menu"] += 1
            elif rows and rows[0][0] == "CardMove":
                player, zone, _ = place(rows[0][2])
                moved = self.blind_exit(rows)
            else:
                return []
            if zone not in self.public.shown or not all(x[2] == zone for x in xs):
                return []
            shown = self.public.shown[zone][player]
            disclosed = {uid: self.card(uid) for uid in shown}
            pick = queued.blind_index(e.work, len(xs), disclosed, moved)
            if pick is None:
                return []
            self.stats["blind choices bound to public exits"] += 1
            return [d.submit(e, view, b, dict(api="blind", args=[pick]))]
        if b == 6 and rows and not multi:
            if (index := self.extra_summon(rows[0],xs)) is not None:
                return [d.submit(e,view,b,dict(api="list",args=[index]))]
            if (rows[0][:2] == ["CardMove",3<<16] and piles.extra_receipt(self,self.cursor)
                    and any(x[2] == EXTRA and x[0] == rows[0][4] for x in xs)):
                return []
        if b in (106,107,108) and multi and xs:
            picks = piles.pendulum_selection(self,xs,low,high)
            if picks is not None:
                if picks is False:
                    return []
                self.stats["pendulum candidates bound by summon group"] += 1
                return [d.submit(e,view,b,dict(api="multi",args=picks))]
        if b in (106, 107, 108) and not low and rows and xs:
            # The other half of a Pendulum Summon ends before a later
            # Normal Summon, even when it names a card in this list.
            group = list(itertools.takewhile(lambda r: r[0] in ("RunSpSummon", "CutinSuccess")
                                             or r[0] == "CardMove" and r[1] >> 16 & 255 == 3, rows))
            sources = {place(r[2])[1] for r in group if r[0] == "CardMove"}
            if sources and len(group) < len(rows) and sources.isdisjoint(x[2] for x in xs):
                return [[("DuelDlgSetResult", 0), ("DuelListSetIndex", 0)]]
        if (
            (self.public.said or {}).get("text") in (276, 402, 403) and xs and not multi and all(x[3] for x in xs)
        ):  # effects triggered together: the one that is activated next, or none
            optional = self.public.said["text"] == 403
            can_pass = 39 <= b <= 71 or low == 0
            if optional and not rows and getattr(self,"asked",None) and self.next < len(self.asked):
                # Our own response or priority window was already
                # published with no new opposing activation.
                here = self.asked[self.next]
                if here["end"] == self.cursor and here.get("ask",[])[:2] in (["WaitInput",3],["RunDialog",4]):
                    if (not can_pass or self.e.waiting != self.waiting or self.waiting != ("RunList",him,b,0,him)
                            or not self.published_priority(here)):
                        return []
                    return [d.submit(e,view,b,dict(api="pass",args=[]))]
            if optional and rows and rows[0][0] == "BattleAttack":
                # A new attack has already started. An activation after
                # it cannot belong to the preceding optional trigger list.
                if (self.next >= len(self.asked) or not self.cursor < self.asked[self.next]["end"] <= len(self.want)
                        or e.waiting != self.waiting or self.waiting != ("RunList",him,b,0,him)
                        or not can_pass
                        or self.public.chain or self.public.resolving or self.public.activating
                        or e("DuelGetCurrentPhase") != 3):
                    return []
                attacker,player = rows[0][1],e("DuelWhichTurnNow")
                if (player not in (0,1) or attacker&255 != player or not 0 <= attacker>>8 < 7
                        or not self.uid(player,attacker>>8,0)
                        or rows[0][2:] != [1-player,-1,0]):
                    return []
                if len(rows)==1:
                    # A replay asks whether to continue the attack
                    # before the target can be selected again.
                    q = self.asked[self.next]
                    if self.attack_target_prompt(q,rows[0]):
                        self.stats["optional trigger closed by attack target prompt"] += 1
                        return [d.submit(e,view,b,dict(api="pass",args=[]))]
                    if player != self.me or q.get("ask") != ["RunDialog",3,223,0] or not q.get("said"):
                        return []
                    packet = q["said"][0]
                    frame,facts = packet["frame"],packet["facts"]
                    board = frame["board"]
                    if (facts.get("ask") != q["ask"] or (facts.get("asking") or {}).get("text") != 223
                            or frame.get("window") != "RunDialog" or frame.get("subtype") != 3
                            or board.get("my_player") != player or board.get("turn_player") != player
                            or board.get("turn") != e("DuelGetTurnNum") or board.get("phase") != 3
                            or facts.get("chain") != [] or facts.get("locked") != []
                            or facts.get("activating") is not None or facts.get("resolving") is not None
                            or not eligibility.visible_object(self,board,(player,attacker>>8,0),self.uid(player,attacker>>8,0))):
                        return []
                elif rows[1][0]=="PhaseChange":
                    # A changed defending field can cause a replay. If
                    # the attacker withdraws, there is no second target.
                    if player != him or rows[1] not in (["PhaseChange",player,4,0,0],["PhaseChange",player,5,0,0]):
                        return []
                    if not self.replayed_attacker(rows[0]):
                        return []
                elif rows[1][0]=="BattleAttack" and rows[1][3]==-1:
                    # The same withdrawal can be followed by a different
                    # monster attacking. The next pair is evidence only.
                    new = rows[1][1]
                    if (player!=him or len(rows)<3 or not self.replayed_attacker(rows[0])
                            or new==attacker or new&255!=player or not 0<=new>>8<7
                            or rows[1][2:]!=[1-player,-1,0]
                            or not self.uid(player,new>>8,0)
                            or self.uid(player,new>>8,0)==self.uid(player,attacker>>8,0)
                            or rows[2][:3]!=rows[1][:3] or rows[2][4] or not 0<=rows[2][3]<=7
                            or rows[2][3]<7 and not self.uid(1-player,rows[2][3],0)):
                        return []
                else:
                    defender,target = rows[1][2:4]
                    if (rows[1][:3] != rows[0][:3] or rows[1][4] or not 0 <= target <= 7
                            or target < 7 and not self.uid(defender,target,0)):
                        return []
                self.stats["optional trigger closed by attack"] += 1
                return [d.submit(e,view,b,dict(api="pass",args=[]))]
            n = next(
                (
                    n
                    for n, r in enumerate(rows)
                    if r[0] in ("ChainRun", "ChainEnd", "PhaseChange", "TurnChange")
                    or r[1] & 1 == him
                    and r[0] in ("CardHappen", "CardMove", "CardFlipTurn")
                ),
                None,
            )
            stop = [d.submit(e,view,b,dict(api="pass",args=[]))] if optional and can_pass else []
            # A later Extra Deck receipt belongs to the next timing
            # window if battle calculation or a summon already began.
            if stop and any(r[0] in ("BattleRun","RunSummon","RunSpSummon")
                            for r in itertools.takewhile(lambda r:r[0] not in ("CardHappen","ChainSet"),rows)):
                return stop if self.waiting==e.waiting==("RunList",him,b,0,him) else []
            r = rows[n] if n is not None and rows[n][0] == "CardHappen" else None
            if r and piles.extra_receipt(self,self.cursor+n):
                k = piles.extra_trigger(self,self.cursor+n,xs)
                return [d.submit(e,view,b,dict(api="list",args=[k]))] if k is not None else []
            here = self.uid(*place(r[1])) if r and place(r[1])[1] < DECK else 0
            if r and place(r[1])[1] in (GRAVE, OUT):
                # Ordering simultaneous triggers also promotes the
                # source. The ledger records the object before promotion.
                here = self.activated_copy(him, place(r[1])[1], r[4], n, about[n])
            k = next(
                (
                    k
                    for k, x in sorted(enumerate(xs), key=lambda x: (x[1][1] != here, x[1][2] != place(r[1])[1] if r else 0))
                    if r and x[3] & 0xFFFF == r[2] and (x[3] >> 16) + 1 == r[3] >> 16
                ),
                None,
            )
            give = lambda k: d.submit(e, view, b, dict(api="list", args=[k]))
            if (stop and b==39 and n==0 and k==0 and len(xs)==1 and low==high==1
                    and declared.grave_activation(self,xs[0])):
                self.stats["trigger bound by grave arrival and link"] += 1
                return [give(0)]
            if self.public.said["text"] == 276:
                # A copied effect is identified by its displayed effect
                # text. Its physical source can be a different card.
                if n == 0 and k is not None and sum(x[3] == xs[k][3] for x in xs) == 1:
                    return [give(k)]
            elif (stop and n == 0 and r and r[2] and r[3] >> 16 and k is None
                  and all(x[3] & 0xFFFF and self.first(x[3] & 0xFFFF) != self.first(r[2]) for x in xs)):
                # Optional simultaneous triggers can be declined. Opening
                # another named effect would contradict the next link.
                return stop
            elif k is not None or stop:
                return ([give(k)] if k is not None else []) + stop + [give(i) for i in range(len(xs)) if i != k]
        if self.say:
            self.say("       list", b, low, high, multi, [x[:3] for x in xs][:16], "wants", about[:8])
        if (not multi and low and b == 6 and rows and rows[0][0] == "ChainEnd"
                and xs and all(x[2] == HAND and self.free(x[1]) for x in xs)):
            # The link has ended without taking a hand card. None of
            # the anonymous candidates satisfies this mandatory choice.
            self.none = [x[1] for x in xs]
        if (low and rows and rows[0][0] == "TurnChange" and xs
                and all(x[2] == DECK and self.free(x[1]) for x in xs)):
            # A scheduled End Phase search can resolve with no target.
            # The next turn excludes every anonymous match in this list.
            self.none = [x[1] for x in xs]
        if (
            not multi and low and not 39 <= b <= 71 and rows and xs and all(x[1] & 1 == him and x[2] == DECK and self.free(x[1]) for x in xs)
        ):  # his effect finds nothing, or nothing more: he has none of these
            come = sum(
                r[0] == "CardMove" and place(r[2])[:2] == (him, DECK)
                for r in itertools.takewhile(lambda r: r[0] not in ("ChainEnd", "ChainRun"), rows)
            )
            pile = self.pile(him, DECK)
            got = sum(
                p.offer[call[1]] in pile
                for p in itertools.takewhile(lambda p: p.cursor == self.cursor and p.why != "mine", reversed(self.stack))
                if p.why == "RunList %d %d" % (a, b)
                for call in p.ways[p.n - 1]
                if call[0] == "DuelListSetCardExData" and call[2] == 1 and call[1] < len(p.offer)
            )
            if rows[0][0] == "ChainEnd" or got and got >= come and any(r[0] == "DeckShuffle" and r[1] & 1 == him for r in rows):
                self.none = [x[1] for x in xs]
        if b >= 140:
            names = {x[0] for x in xs if x[0] > 0}
            said = [v for r in rows if r[0] == "RunDialog" for v in (r[3], r[4])]
            # A declaration list can contain a specific artwork. Preserve
            # its exact ID whenever that is the value the client offered.
            name = next((r[4] if r[4] in names else self.first(r[4])
                         for r in rows[:1] if r[0] == "RunDialog" and r[2] == 5 and r[4]), 0)
            if name and name not in names and (u := next((x[1] for x in xs if x[1] & 1 == him and x[2] == DECK and self.loose(x[1])), 0)):
                self.name(u, name)  # the card he names is in his deck
            if name:
                return [[("DuelDlgSetResult", name)]]
            names = sorted(names)
            return [[("DuelDlgSetResult", n)] for n in sorted(names, key=lambda n: (n not in said, n))]
        xs = self.unmask(xs, self.me)
        self.offer, taken = [x[1] for x in xs], []
        for p in reversed(self.stack):
            # A yes to "Special Summon another?" is inside the same
            # selection. No monster has moved since the previous pick.
            if (b == 6 and p.cursor == self.cursor and p.why == "RunDialog 3 35"
                    and p.n and p.ways[p.n-1] == say(1)
                    and (self.public.said or {}).get("text") == 285):
                continue
            if p.why != "RunList %d %d" % (a, b) or p.cursor != self.cursor:
                break
            taken = [
                p.offer[call[1]] for call in p.ways[p.n - 1] if call[0] == "DuelListSetCardExData" and call[2] == 1 and call[1] < len(p.offer)
            ] + taken
        cards = [x[:3] for x in xs]
        if (b==7 and multi and low==high==1 and not taken and rows and rows[0][:2]==["CardMove",1<<24]
                and self.next<len(self.asked) and (fixed:=eligibility.recovered_field_cost(
                    self,self.cursor,self.asked[self.next]["end"]))):
            uid,mid,_ = fixed
            paid = [i for i,card in enumerate(cards) if card[1]==uid]
            if (self.waiting!=("RunList",him,7,0,him) or e.waiting!=self.waiting
                    or self.public.said!=dict(text=58,mix=[]) or len(paid)!=1 or cards[paid[0]]!=[mid,uid,12]):
                return []
            self.stats["field payment bound after recovery"] += 1
            return [d.submit(e,view,b,dict(api="multi",args=paid))]
        if (b in (6,39) and not multi and low == high == 1 and not taken
                and rows and rows[0][0] == "CardLockon"
                and (fixed := declared.selection(self,cards)) is not None):
            if not fixed:
                return []
            self.stats["list bound to declared target"] += 1
            return [d.submit(e,view,b,dict(api="list",args=fixed))]
        if (multi and not taken and low == high == len(cards)
                and rows and rows[0][0] == "ChainEnd" and all(x[2]==DECK for x in cards)
                and (order := self.repeated_display_order(xs) or self.disclosed_order(xs)) is not None):
            self.stats["order bound to repeated public display"] += 1
            return [d.submit(e,view,b,dict(api="multi",args=order))]
        if (b == 39 and not multi and not taken and low == high == 1
                and rows and rows[0][0] == "CardLockon"
                and (locked := piles.chained_grave_target(self)) is not None):
            if not locked:
                return []
            uid = self.uid(*locked)
            indices = [i for i,(mid,u,z) in enumerate(cards)
                       if u == uid and z == GRAVE and mid and self.first(mid) == self.first(self.card(uid))]
            if len(indices) != 1 or sum(c[1] == uid for c in cards) != 1:
                return []
            return [d.submit(e,view,b,dict(api="list",args=indices))]
        if (b == 6 and not multi and low == high == 1
                and (index := piles.revealed_graves(self,cards)) is not None):
            self.stats["reveals bound by graveyard arrivals"] += 1
            return [d.submit(e,view,b,dict(api="list",args=[index]))]
        if (b in (6,39,42) and rows and rows[0][:2] == ["CardMove",0]
                and (indices := payments.menu(self,cards,taken,low,high,multi)) is not None):
            self.stats["pile materials bound by public transfer"] += 1
            return [d.submit(e,view,b,dict(api="multi" if multi else "list",args=indices))]
        if (b==6 and not multi and low==high==1 and not taken and len(rows)>=2
                and rows[0][:2]==["CardLockon",him] and rows[0][3]==2):
            from .reciprocal import displayed_copy
            if (index:=displayed_copy(self,cards)) is not None:
                self.stats["nomination bound to deck display"] += 1
                return [d.submit(e,view,b,dict(api="list",args=[index]))]
        if (b == 6 and not multi and low == high == 1 and not taken
                and (index := eligibility.disclosed_index(self,cards)) is not None):
            self.stats["comparison disclosure bound to deck list"] += 1
            return [d.submit(e,view,b,dict(api="list",args=[index]))]
        if (getattr(self, "arrivals", None)
                and (indices := piles.selection(self, cards, low, high, multi, taken))):
            self.stats["selected by public pile arrival"] += 1
            return [d.submit(e, view, b, dict(api="multi" if multi else "list", args=indices))]
        if (not taken and low == high == 1 and rows and rows[0][0] in ("CardMove","CardLockon")
                and (receipt := piles.extra_receipt(self,self.cursor))
                and any(x[2] == EXTRA and x[0] == receipt[-1] for x in cards)):
            return []
        if (not multi and not taken and b==6 and low==high==1 and rows
                and rows[0][:3]==["CardMove",1<<24,him|EXTRA<<1] and extra.anonymous_cost(self,xs)):
            self.stats["equivalent anonymous extra cost"] += 1
            return [d.submit(e,view,b,dict(api="list",args=[0]))]
        if (not multi and b in (6, 39) and low == high == 1 and rows and rows[0][:2] == ["CardMove", 1 << 24]
                and (decision := self.sequential_send(cards, b)) is not None):
            self.stats["hand and deck payment bound by public grave exits"] += 1
            return [d.submit(e, view, b, decision)]
        if (not multi and not taken and b == 6 and low == high == 1 and rows
                and rows[0][:3] == ["CardMove",11<<16,him | DECK<<1] and (named := self.reserved_set()) is not None):
            if not named:
                return []
            found = piles.menu_instance(cards,range(len(cards)),named[1],named[0],him,DECK,self.pile(him,DECK))
            if found is None:
                return []
            self.stats["set card bound to its reserved deck entry"] += 1
            return [d.submit(e,view,b,dict(api="list",args=[found]))]
        if (not multi and not taken and b==6 and low==high==1 and rows and rows[0][:2]==["CardMove",13<<16]
                and (placed:=self.deck_placement())):
            found = piles.menu_instance(cards,range(len(cards)),placed[1],placed[0],him,DECK,self.pile(him,DECK))
            if found is not None:
                self.stats["deck selection bound to field move"] += 1
                return [d.submit(e,view,b,dict(api="list",args=[found]))]
            if any(u==placed[0] for _,u,_ in cards):
                return []
        if (not multi and not taken and b == 6 and low == high == 1 and rows and rows[0][0] == "DeckShuffle"
                and self.next < len(self.asked) and self.cursor+4 <= self.asked[self.next]["end"]
                and (top := returned_top(rows)) and top[0][0] == him):
            origin, name = top
            uid = self.uid(*origin)
            matches = [i for i, card in enumerate(cards) if card == [name, uid, HAND]]
            if uid and len(matches) == 1 and self.card(uid) == name:
                self.stats["hand returned to the revealed top"] += 1
                return [d.submit(e, view, b, dict(api="list", args=matches))]
        if not multi and b == 6 and low == high == 1 and rows and rows[0][0] == "CardLockon":
            index = self.before_visible_choice(cards,taken)
            if index is not None:
                self.stats["deck picks bound by the disclosed menu"] += 1
                return [d.submit(e,view,b,dict(api="list",args=[index]))]
            index = self.before_blind_choice(cards, taken, xs)
            if index is not None:
                self.stats["deck selections bound by the blind reveal"] += 1
                return [d.submit(e, view, b, dict(api="list", args=[index]))]
            index = self.split_deck_group(cards, taken, xs)
            if index is not None:
                self.stats["deck selections bound by disclosed destinations"] += 1
                return [d.submit(e, view, b, dict(api="list", args=[index]))]
        if multi and not taken:
            current = self.want[self.cursor:self.asked[self.next]["end"]] if self.next < len(self.asked) else []
            if selection := self.sent_from_deck(cards, current, low, high):
                self.stats["deck group bound by public grave order"] += 1
                return [d.submit(e, view, b, dict(api="multi", args=selection))]
            if selection := self.hidden_extra_group(cards, rows, low, high):
                self.stats["anonymous extra group bound by exit count"] += 1
                return [d.submit(e, view, b, dict(api="multi", args=selection))]
        if (b == 39 and not multi and not taken and rows and rows[0][0] == "CardLockon"
                and not rows[0][3] and rows[0][2] & 255 in (GRAVE, OUT)):
            player, zone = rows[0][1] & 1, rows[0][2] & 255
            pile = self.pile(player, zone)
            slots = {(player, zone, pile.index(uid)): j for j, (name, uid, z) in enumerate(cards)
                     if z == zone and uid and uid in pile and self.card(uid) == name}
            if len(slots) == len(cards) and (target := self.remaining_locks(slots)) is not None:
                self.stats["listed target bound by public pile order"] += 1
                return [d.submit(e, view, b, dict(api="list", args=[slots[target]]))]
        if b in (8, 9) and multi and low == high and not taken:
            if (indices := self.payment_members(cards, low, about, fixed=b == 8)) is not None:
                self.stats["grave costs bound after the automatic source"] += 1
                return [d.submit(e, view, b, dict(api="multi", args=indices))]
        if b == 9 and multi and low == high and not taken:
            if (indices := piles.reveal_indices(self,cards,low)) is not None:
                self.stats["reveal group bound by hand slots and public arrivals"] += 1
                return [d.submit(e,view,b,dict(api="multi",args=indices))]
            if (indices := self.mixed_reveal(cards, rows, low)) is not None:
                self.stats["mixed reveals bound by origin"] += 1
                return [d.submit(e, view, b, dict(api="multi", args=indices))]
            if low >= 2 and (indices := self.detached_materials(cards, low)) is not None:
                self.stats["materials bound by current overlay depth"] += 1
                return [d.submit(e, view, b, dict(api="multi", args=indices))]
        if (multi and not taken and 72 <= b < 138 and low < high
                and (indices := self.variable_detach(cards, low, high)) is not None):
            self.stats["variable Xyz payment bound by public exits"] += 1
            return [d.submit(e, view, b, dict(api="multi", args=indices))]
        if (b == 6 and not multi and low == high == 1 and rows and rows[0][0] == "CardLockon"
                and (index := self.successive_target(cards, taken)) is not None):
            self.stats["successive grave targets from public order"] += 1
            return [d.submit(e, view, b, dict(api="list", args=[index]))]
        if b == 6 and not multi and (promoted := self.promoted_instance(cards, rows)) is not None:
            return [d.submit(e, view, b, dict(api="list", args=[promoted]))]
        if (b == 39 and not multi and low == high == 1 and getattr(self, "arrivals", None)
                and (member := piles.material(self, cards, taken)) is not None):
            if member is False or self.waiting!=("RunList",him,39,0,him) or e.waiting!=self.waiting:
                return []
            self.stats["successive materials bound to public arrivals"] += 1
            return [d.submit(e, view, b, dict(api="list", args=[member]))]
        if (b==39 and not multi and low==high==1 and rows and rows[0][0]=="CardLockon"
                and rows[0][3]==2 and rows[0][2]&255==HAND
                and (member:=payments.returned_fusion(self,cards,taken)) is not None):
            self.stats["fusion returns bound by public arrivals"] += 1
            return [d.submit(e,view,b,dict(api="list",args=[member]))]
        if b == 39 and not multi and (revealed := self.revealed_material(cards, taken, rows, about)) is not None:
            return [d.submit(e, view, b, dict(api="list", args=[revealed]))]
        if b == 39 and not multi and (ordered := self.ordered_grave_material(cards, taken, rows)) is not None:
            return [d.submit(e, view, b, dict(api="list", args=[ordered]))]
        if b == 39 and not multi and (member := self.grave_material(cards, taken, rows)) is not None:
            return [d.submit(e, view, b, dict(api="list", args=[member]))]
        if b == 39 and not multi and (final := self.final_material(cards, taken, rows, about)) is not None:
            return [d.submit(e, view, b, dict(api="list", args=[final]))]
        if multi and not taken and (targets := self.revived_group(cards, rows, about, low, high)) is not None:
            return [d.submit(e, view, b, dict(api="multi", args=targets))] if targets else []
        if multi and rows and rows[0][0] == "CardLockon" and rows[0][3] in (1, 2):
            # The hand reveals are followed immediately by their moves.
            # Field targets move only after all selections have been made.
            # Their interleaved locks still give the exact selection order.
            targets, places = [], set()
            for j, r in enumerate(rows):
                if r[0] == "CardMove" and j and rows[j-1][0] == "CardLockon" and rows[j-1][3] == 2 and place(r[2])[:2] == (him, HAND):
                    continue
                if r[0] != "CardLockon" or r[1] & 1 != him:
                    break
                z, slot = r[2] & 255, r[2] >> 8
                if r[3] != (2 if z == HAND else 1) or z > HAND:
                    break
                u = self.uid(*self.was((him, z, slot), j))
                k = next((i for i, x in enumerate(xs) if x[1] == u and x[2] == z and (not r[4] or x[0] == r[4])), None)
                if k is None or k in targets:
                    targets.clear()
                    break
                targets.append(k)
                places.add(z)
            if HAND in places and len(places) > 1 and low <= len(targets) <= high and targets:
                return [d.submit(e, view, b, dict(api="multi", args=targets))]
        if multi and rows and rows[0][0] == "CardLockon" and not rows[0][3]:
            # A group of locks can span more than one selection list.
            # Reverse the whole group before restricting it to this list,
            # including when the two lists contain disjoint card types.
            locked = list(itertools.takewhile(lambda r: r[:4] == rows[0][:4], rows))
            if not taken and low <= len(locked) <= high and (entries := self.entry_targets(cards, locked)):
                return [d.submit(e, view, b, dict(api="multi", args=entries))]
            resolved = [self.paired(self.cursor + k) for k in range(len(locked))]
            if not taken and low <= len(locked) <= high and not any(resolved):
                covered = self.covered_targets(cards, locked, rows)
                if covered:
                    return [d.submit(e, view, b, dict(api="multi", args=covered))]
            if len(locked) > high and not any(resolved):
                self.repeated_lock(cards, locked, about)
            if (1 < len(locked) <= high and not any(resolved)
                    and len(set(about[:len(locked)])) < len(locked) and self.next < len(self.asked)):
                # Negating a link can leave its targets in the pile.
                # Each lock promoted one distinct object, including
                # copies with the same name at the same displayed slot.
                p, z, i = rows[0][1] & 1, rows[0][2] & 255, rows[0][2] >> 8
                question = self.asked[self.next]
                after = self.want[self.cursor + len(locked):question["end"]]
                if z in (GRAVE, OUT) and len(after) == 1 and after[0][0] == "ChainSet":
                    board = question["said"][0]["frame"]["board"]
                    suffix = {x["index"]: x["card_id"] for x in board["cards"] if (x["player"], x["locate"]) == (p, z)}
                    pile, targets = set(self.pile(p, z)), []
                    for index in range(i + 1 - len(locked), i + 1):
                        card = suffix.get(index)
                        k = next((k for k, x in enumerate(xs) if k not in targets and card and x[0] == card
                                  and x[2] == z and x[1] in pile), None)
                        if k is None:
                            break
                        targets.append(k)
                    if len(targets) == len(locked) and len(targets) >= low:
                        return [d.submit(e, view, b, dict(api="multi", args=targets))]
            if (len(locked) > 1 and self.cursor not in self.ordered_locks
                    and all(k and not self.want[k][1] & (1 << 26) and self.want[k][1] >> 16 & 255 != 3 for k in resolved)):
                for j, n in enumerate(sorted(resolved, reverse=True)):
                    self.pairs[self.cursor + j] = n
                    about[j] = self.whose(self.cursor + j)
            elif self.cursor in self.ordered_locks:
                self.bind_promoted_copies(cards, resolved, about)
        near = self.chosen(cards, rows, about, None, taken)
        if (not multi and b == 6 and rows and (not near or self.cursor not in self.ordered_locks)
                and (target := self.promoted_target(cards, rows, about[0])) is not None):
            near = [target]
        if multi and xs and all(x[2] == DECK for x in xs) and rows and rows[0][0] == "CardMove":
            # A group can be summoned in mixed positions. An anonymous
            # placement still takes one card and one place in the order.
            summons = [(i, r) for i, r in enumerate(itertools.takewhile(
                lambda r: r[0] in ("RunSpSummon", "CutinSuccess") or r[0] == "CardMove" and
                r[1] >> 16 & 255 == 3 and place(r[2])[:2] == (him, DECK), rows)) if r[0] == "CardMove"]
            # Identical names still represent separate public summons.
            # The instance ledger can bind them only after selection.
            if low <= len(summons) <= high and (any(not r[4] for _, r in summons)
                    or len({r[4] for _, r in summons}) < len(summons)):
                selected = [None] * len(summons)
                names = [r[4] or self.book.card(self.cursor + i)[0] for i, r in summons]
                for j in sorted(range(len(names)), key=lambda j: not names[j]):
                    selected[j] = next((k for k, x in enumerate(xs) if k not in selected and (not names[j] or x[0] == names[j])), None)
                if None not in selected:
                    return [d.submit(e, view, b, dict(api="multi", args=selected))]
        if rows and rows[0][0] == "CardMove":
            p, z, i = place(rows[0][2])
            if z < 7 and i and (uid := self.uid(p, z, i)):
                # An overlay number is stronger evidence than a name or
                # the inferred UID of a formerly shuffled copy.
                slot = next((j for j, x in enumerate(xs) if x[1] == uid and x[0] == rows[0][4]), None)
                if slot is not None:
                    near = [slot, *[j for j in near if j != slot]]
        if b == 6 and rows and xs and all(x[2] == DECK for x in xs) and rows[0][0] == "CardMove" and rows[0][1] >> 16 & 255 == 3:
            # The two players receive one monster each. The opponent
            # chooses their own first but places ours first.
            summons = [r for r in itertools.takewhile(lambda r: r[0] in ("CardMove", "RunSpSummon", "CutinSuccess"), rows)
                       if r[0] == "CardMove" and r[1] >> 16 & 255 == 3 and place(r[2])[:2] == (him, DECK)]
            if [place(r[3])[0] for r in summons] == [self.me, him]:
                near = [i for i, x in enumerate(xs) if x[0] == summons[1][4]][:1] or near
        if b == 39 and rows and rows[0][0] == "CardMove" and rows[0][1] >> 16 & 255 == 8:
            # A ritual can Tribute monsters and banish materials from a
            # pile. They are picked in one step but move for two reasons.
            materials = list(itertools.takewhile(lambda r: r[0] == "CardMove" and r[1] >> 16 & 255 in (0, 8), rows))
            if any(place(r[2])[1] == GRAVE for r in materials):
                near = self.chosen(cards, materials, about, None, taken, 2) or near
        if b == 6 and xs and all(x[2] == EXTRA for x in xs) and rows and rows[0][0] == "CardMove":
            # Choose the summoned monster first. Some of the other Extra
            # Deck monsters are eligible as materials for it.
            summon = next((r for r in itertools.takewhile(lambda r: r[0] == "CardMove", rows)
                           if r[1] >> 16 & 255 == 3 and place(r[2])[1] == EXTRA), None)
            if summon:
                near = [i for i, x in enumerate(xs) if x[0] == summon[4]][:1] or near
        near = self.split_targets(cards, near, multi, taken, low, high) or self.copies(cards, near)
        if (
            not near and rows and not rows[0][4] and (rows[0][0] == "CardLockon" or rows[0][0] == "CardMove")
        ):  # what he takes from his hand has no name, but it is of the kind that is offered
            spot = (rows[0][1] & 1, rows[0][2] & 255, rows[0][2] >> 8) if rows[0][0] == "CardLockon" else place(rows[0][2])
            uid = self.uid(*spot) if spot[:2] == (self.him, HAND) else 0
            if uid and uid not in self.offer and any(x[2] == HAND and x[1] & 1 == self.him for x in xs):
                self.short = uid, [x[0] for x in xs if x[0]], [x[1] for x in xs if x[2] == HAND and x[1] & 1 == self.him]
        if b == 9 and rows and rows[0][0] == "CardLockon" and rows[0][3] == 2 and rows[0][2] & 255 == DECK:
            near = near[::-1]  # what he shows out of his deck is shown the last one first
        rest = [i for i in range(len(xs)) if i not in near]
        give = lambda some: d.submit(e, view, b, dict(api="multi" if multi else "list", args=list(some)))
        if (
            rows
            and rows[0][0] == "CardLockon"
            and rows[0][3] == 2
            and rows[0][2] & 255 == DECK
            and (rows[0][2] >> 8) < len(xs)
            and all(x[2] == DECK for x in xs)
            and xs[rows[0][2] >> 8][0] == rows[0][4]
            and self.cursor
            and self.want[self.cursor - 1][0] == "CardLockon"
            and self.want[self.cursor - 1][2] >> 8 == len(xs) - 1
        ):
            near = [rows[0][2] >> 8]  # one of the cards just shown, by its place among them
        if (
            not near
            and rows
            and rows[0][0] in ("CardLockon", "CardMove")
            and (z := rows[0][2] & 255 if rows[0][0] == "CardLockon" else place(rows[0][2])[1]) in (GRAVE, OUT, EXTRA)
            and len({x[0] for x in xs if x[2] == z}) == 1
        ):
            near = [next(k for k, x in enumerate(xs) if x[2] == z)]
        rest = [i for i in range(len(xs)) if i not in near]
        if b in (106, 107, 108) and not near:
            return [[("DuelDlgSetResult", 0), ("DuelListSetIndex", 0)]]  # none of this part of a Pendulum Summon
        if not multi:
            alike = {}
            [alike.setdefault((xs[i][0], xs[i][1] if xs[i][2] == EXTRA else xs[i][2]), i) for i in near[1:] + rest]
            stop = [d.submit(e, view, b, dict(api="pass", args=[]))] if 39 <= b <= 71 or low == 0 else []
            one = [give([near[0]])] if near else []
            return one + ([give([i]) for i in alike.values()] + stop if near else stop + [give([i]) for i in alike.values()]) or [
                d.unoffered(e, view, a, b, c, FIRST)
            ]
        top = min(high, len(xs))
        near = near[:top]
        far = self.chosen(cards, rows, about, None, taken, True)[:top]
        picks, sign = {}, lambda i: xs[i][0] if xs[i][0] and xs[i][2] == DECK else -1 - i

        def add(some):  # copies in a deck are the same to him
            if low <= len(some) <= top:
                picks.setdefault(tuple(map(sign, some)), list(some))

        if low == top and low > 1 and len(rows) >= low:
            group = rows[:low]
            moves = (all(r[0] == "CardMove" and r[4] for r in group)
                     and (len(near) < low or any(xs[i][2] != place(r[2])[1] for i, r in zip(near, group))))
            reveals = (all(r[0] == "CardLockon" and r[3] == 2 for r in group)
                       and len({r[2] & 255 for r in group}) > 1)
            if moves or reveals:
                # Equal names in hand, Deck and Extra Deck cannot stand
                # for each other. Each disclosed source binds one item.
                picked = []
                for r in group:
                    player, zone, _ = place(r[2]) if moves else (r[1] & 1, r[2] & 255, r[2] >> 8)
                    if zone not in (HAND, DECK, EXTRA):
                        break
                    available = [i for i, x in enumerate(xs)
                                 if x[2] == zone and x[1] & 1 == player and i not in picked]
                    index = next((i for i in available if r[4] and xs[i][0] == r[4]), None)
                    if index is None and r[4]:
                        index = next((i for i in available if xs[i][0] and self.first(xs[i][0]) == self.first(r[4])), None)
                    if index is None and moves and player == him:
                        index = next((i for i in available if self.free(xs[i][1])), None)
                    if index is None:
                        break
                    picked.append(index)
                add(picked)

        if rows and rows[0][0] == "CardLockon" and rows[0][3] == 2 and multi:
            # Showing a group that mixes field cards and cards fetched
            # from a deck emits different flags within a single choice.
            locks = list(itertools.takewhile(lambda r: r[0] == "CardLockon", rows))
            if low == high == len(locks) and any(r[3] == 1 for r in locks):
                group = []
                for r in locks:
                    p, z, i = r[1] & 1, r[2] & 255, r[2] >> 8
                    uid = self.uid(p, z, i) if z != DECK else 0
                    m = next((j for j, x in enumerate(xs) if j not in group and x[2] == z and
                              (x[1] == uid if uid else self.first(x[0]) == self.first(r[4]))), None)
                    if m is None:
                        break
                    group.append(m)
                add(group[::-1] if b == 9 else group)
        if near:
            add(near)
        if rows and rows[0][0] == "CardMove" and rows[0][1] >> 16 & 255 == 11:
            # A multi-card search logs one move and one reveal per card.
            # A reveal interrupts the move group but not the selection.
            group = []
            for j, r in enumerate(rows):
                if r[0] == "CardLockon" and r[3] == 2:
                    continue
                if r[0] != "CardMove" or r[1] >> 16 & 255 != 11 or place(r[2])[:2] != (him, DECK):
                    break
                name = r[4] or self.book.card(self.cursor + j)[0]
                ix = next((i for i, x in enumerate(xs) if i not in group and x[2] == DECK and x[0] == name), None)
                if ix is None:
                    break
                group.append(ix)
            if len(near) < len(group) <= top:
                add(group)
                picks = {tuple(map(sign, group)): group, **picks}
        if len(far) > len(near):
            add(far)
        if len(all_ := self.chosen(cards, rows, about, None, taken, 2)[:top]) > max(len(near), len(far)):
            add(all_)  # cards of the hand are shown, those on the field only pointed at
        if multi and near and rows and rows[0][0] in ("CardMove", "CardLockon"):  # all that goes the same way with the first of them
            goes = [
                (place(r[3])[1], u)
                for r, u in zip(
                    itertools.takewhile(lambda r: r[0] == "CardLockon" or r[0] == "CardMove" and r[1] >> 16 & 255 in (0, 8, 10, 6), rows), about
                )
                if r[0] == "CardMove"
            ]
            ids = [x[1] for x in xs]
            if (
                goes
                and len(more := [ids.index(u) for u in dict.fromkeys(about[:12]) if u in ids and any(z == goes[0][0] and v == u for z, v in goes)])
                > len(near)
                and len(more) <= top
            ):
                picks = {}
                add(more)
        # A multi-selection is an ordered group. Derive it from the
        # public events above. Anonymous seats that cannot be distinguished
        # fill only the unassigned mandatory slots in stable list order.
        if len(near) < low:
            add([*near, *rest[:low-len(near)]])
        return [give(some) for some in picks.values()] + [give([])] * (not low) or [d.unoffered(e, view, a, b, c, FIRST)]
