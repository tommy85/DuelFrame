"""What to do where the engine did something else than the log says: which card has to have another name or place, or which answer was another one."""

import pickle
import struct

from . import eligibility, engine as d, pending, piles
from .base import (
    DECK, EXTRA, FILLER, FUSIONS, GRAVE, HAND, IDS, LARGE, LEVEL_CLASSES, LEVELS, MATERIAL_ZONES, MONSTER,
    NODES, OUT, PLACEMENT, SLOTS, TRAP, Lost, card_slots,
)
from .ledger import paid_hand_action, place


class Mend:
    def open(self, p, usual):
        """The ways to answer his question, the likeliest first: the one that led on before, if they are the same ones as then."""
        self.offer = []
        private = eligibility.constraints(self) if self.waiting[0] == "WaitInput" and self.waiting[-1] == self.him else {}
        p.ways = eligibility.evaluate(self, private, self.ways)
        p.offer = self.offer
        p.first = p.ways[0] if p.ways else None
        first, way = usual.get(self.sort(p), (None, None))
        if way and first == p.first and way in p.ways[1:]:
            p.ways.remove(way)
            p.ways.insert(0, way)

    def won(self, runs, beyond):
        self.stack[self.mine()].fails = {}
        self.stats["most runs"] = max(self.stats["most runs"], runs)
        self.stats["ways gone back beyond the last question"] += beyond
        return runs

    def learned(self):
        """What the log has told about cards that came before: the ways that led on otherwise are gone again."""
        book, stack = self.book, self.stack
        anew, self.cause = book.changed is not None, "aimed"
        assignments = set()
        while True:
            anew |= self.turn_about()
            if book.changed is not None and book.changed < stack[-1].cursor:
                self.stats["ways gone again as cards lay otherwise"] += 1
                self.again(self.entry_before(book.changed))
            self.back(stack[-1])
            book.changed = self.bindall()
            if book.changed is None and not book.crossed:
                break
            # A reveal can settle a card from any earlier turn. Stop only
            # on a contradictory assignment with the same history.
            key = (stack[-1].no, book.changed, tuple(book.of), tuple(book.crossed),
                   tuple(stack[-1].came), tuple(sorted(self.released.items())), stack[-1].looks())
            if key in assignments:
                raise Lost("inconsistent card history at row %s: %s" % (book.changed, self.cause))
            assignments.add(key)
            anew = True
        self.held.clear()
        self.held_by_row = {}
        self.stock(len(self.want))
        self.ready(len(self.want))
        for p in (0, 1):
            self.rig(p, stack[-1])
        self.announced_phase()
        self.announced_return()
        if anew and stack[-1].why.startswith(("WaitInput", "RunList", "RunDialog")):  # what he answers there may be something else by now
            p = stack.pop()
            self.habit[self.sort(p)] = p.first, p.ways[max(0, p.n - 1)]
            self.open(p, self.habit)
            p.n = 0
            stack.append(p)

    def tribute_entry(self,row,level):
        """The summon command owns every following Tribute and placement
        question. Rebinding cards cannot resume inside that command:
        the pending selector would still hold the previous instance."""
        rows = getattr(self,"want",())
        if not 0<=row<len(rows):
            return None
        start = row
        while start and rows[start-1][:2]==["CardMove",8<<16]:
            start -= 1
        end = row
        while end<len(rows) and rows[end][:2]==["CardMove",8<<16]:
            end += 1
        if start==end or end>=len(rows):
            return None
        ask = self.stack[level].next
        if (not 0<=ask<len(self.asked) or not end<self.asked[ask]["end"]<=len(rows)
                or ask and self.asked[ask-1]["end"]>start):
            return None
        following = rows[end+1:min(end+3,self.asked[ask]["end"])]
        grave_uid = 0
        if paid:=paid_hand_action(rows[end],self.him,following,question=self.asked[ask],history=rows):
            src,dst,action = paid
        elif grave:=piles.paid_grave_action(self,end,self.asked[ask]):
            loc,dst,grave_uid = grave
            src = loc[0],GRAVE,loc[2]+1
            action = 2
            if self.uids[end:end+1+len(following)]!=[grave_uid]*(1+len(following)):
                return None
        else:
            return None
        releases = {place(r[2]) for r in rows[start:end]}
        if len(releases)!=end-start or any(z>=7 or i for _,z,i in releases):
            return None
        for j in range(level,-1,-1):
            point = self.stack[j]
            prompt = point.waiting
            if (not start<=point.cursor<=end or not prompt or len(prompt)!=5
                    or point.next!=ask or prompt[-1]!=self.him or not 1<=point.n<=len(point.ways)):
                break
            calls = point.ways[point.n-1]
            if prompt[:2]==("WaitInput",2):
                if not releases and point.cursor==start and calls==[("DuelComDoCommand",*src,action)]:
                    if grave_uid:
                        # A later hand reassignment can replace a local
                        # handle. Match the same public stay inside the
                        # saved command, not a handle from a later state.
                        receipt = self.arrivals.by_row[end]
                        arrival = self.arrivals.entered[receipt[0]]-1
                        if not piles.saved_grave_entry(point,receipt,arrival,self.him,src[2]-1):
                            return None
                    return j
                break
            if prompt[:2]==("WaitInput",8):
                if (len(calls)!=1 or len(calls[0])!=5 or calls[0][0]!="DuelComDoCommand"
                        or calls[0][4]!=12 or calls[0][1:4] not in releases):
                    break
                releases.remove(calls[0][1:4])
            elif prompt[:2]==("WaitInput",7):
                if (point.cursor!=end or calls!=[("DuelComDoCommand",*dst,12)]
                        or grave_uid and prompt[2]!=grave_uid):
                    break
            elif prompt[:3]==("RunDialog",10,247) and grave_uid:
                if (prompt[3]&65535!=grave_uid
                        or calls!=[("DuelDlgSetResult",int(rows[end][3]>>14==3))]):
                    break
            elif prompt[:2]!=("RunDialog",3) or calls not in ([("DuelDlgSetResult",1)],[("DuelDlgSetResult",0)]):
                break
        return None

    def stale_pile_link(self,point):
        """A corrected shuffle can rebind a grave or banished stay
        inside a saved link while its native continuation still owns
        the original handle. Rebuild from the arrival, without changing
        that continuation or granting another activation."""
        memory = getattr(point,"low",None)
        if (not memory or len(memory)<pending.LINKED+4 or not getattr(point,"mind",None)
                or not getattr(self,"arrivals",None)):
            return None
        level = pending.word(memory,pending.LINKED-12)
        count = pending.word(memory,pending.LINKED)
        if not 1<=level<=count<=pending.LINK_CAPACITY:
            return None
        mid,p,z,native = struct.unpack_from("<3H16xH",memory,pending.LINKS+pending.LINK_SIZE*(level-1))
        if not native or not mid or p!=self.him or z not in (GRAVE,OUT):
            return None
        public,seat = pickle.loads(point.mind)
        chain = public.get("chain",())
        if (len(chain)!=count or public.get("resolving")!=level
                or any(link.get("number")!=i or link.get("state")!=(0 if i<level else 1 if i==level else 2)
                       for i,link in enumerate(chain,1))):
            return None
        link = chain[level-1]
        uid = link.get("uid")
        stay = seat.get("stays",{}).get(uid)
        if (not uid or uid==native or uid&1!=p or native&1!=p
                or (link.get("player"),link.get("zone"),link.get("card"))!=(p,z,mid)
                or not link.get("effect") or not 0 < point.cursor <= min(len(point.came),len(self.want))):
            return None
        start = self.begin(point.cursor)
        if start >= point.cursor:
            return None
        key = [257*p,z,level,mid]
        set_at = next((n for n in range(start,point.cursor) if self.want[n]==["ChainSet",*key]),None)
        if (set_at is None or point.came[set_at]!=uid or not any(
                self.want[n]==["ChainRun",*key] and point.came[n]==uid for n in range(set_at+1,point.cursor))):
            return None
        for n in range(set_at-1,start-1,-1):
            row = self.want[n]
            if row[0]=="ChainSet":
                break
            if (row[0]=="CardHappen" and row[2:]==[mid,link["effect"]<<16,mid]
                    and place(row[1])[:2]==(p,z) and row[1]>>14&1
                    and point.came[n]==uid):
                source = self.arrivals.by_row.get(n)
                if not source or source[1:]!=(p,z,mid):
                    return None
                if stay is None:
                    if not self.departed_link_source(point,n,uid,source):
                        return None
                elif stay!=source:
                    return None
                arrival = self.arrivals.entered.get(source[0],0)-1
                if not 0<=arrival<start:
                    return None
                move = self.want[arrival]
                if (move[0]!="CardMove" or place(move[3])[:2]!=(p,z) or not move[3]>>14&1
                        or move[4]!=mid or point.came[arrival]!=uid):
                    return None
                return self.begin(arrival)
        return None

    def departed_link_source(self, point, activation, uid, source):
        """The source can leave its pile before ChainEnd. Match its public
        arrival number and its instance even if the pile was reordered."""
        _,p,z,mid = source
        exits = [i for i in range(activation+1,point.cursor)
                 if self.want[i][0]=="CardMove" and point.came[i]==uid]
        if len(exits)!=1 or self.arrivals.by_row.get(exits[0])!=source:
            return False
        _,_,slot,_,code = self.want[exits[0]]
        return place(slot)[:2]==(p,z) and bool(slot>>14&1) and code==mid

    def entry_before(self, row):
        """A hand command can already own a pending zone prompt at
        the first changed log row. Rebind the command to the new UID
        before the private engine opens that zone prompt.
        """
        level = max((i for i, point in enumerate(self.stack) if point.cursor <= row), default=0)
        while level and (start:=self.stale_pile_link(self.stack[level])) is not None:
            # Each iteration moves strictly before this link's arrival.
            level = max((i for i in range(level) if self.stack[i].cursor<=start),default=0)
            row = start
        if (command:=self.tribute_entry(row,level)) is not None:
            return command
        if level:
            source, zone = self.stack[level-1:level+1]
            if (source.cursor == zone.cursor == row and zone.waiting and zone.waiting[:2] == ("WaitInput",8)
                    and source.waiting and source.waiting[:2] == ("WaitInput",3)
                    and source.waiting[-1] == zone.waiting[-1] and 0 <= row < len(self.want)
                    and self.want[row][0] == "BattleAttack"):
                _,attacker,defender,slot,_ = self.want[row]
                owner,z = attacker&255,attacker>>8
                if (owner in (0,1) and defender == 1-owner and slot == -1 and 0 <= z < 7
                        and owner == source.waiting[-1] and 1 <= source.n <= len(source.ways)
                        and source.ways[source.n-1] == [("DuelComDoCommand",owner,z,0,0)]):
                    return level - 1
            if (source.cursor == zone.cursor == row and zone.waiting and zone.waiting[:2] == ("WaitInput", 7)
                    and source.waiting and source.waiting[:2] == ("WaitInput", 2)
                    and source.waiting[-1] == self.him):
                return level - 1
        return level

    def announced_return(self):
        """A material selection can promote two identical banished
        copies, leaving no public way to distinguish them. A subsequent
        return identifies the survivor. Restore only a pending effect
        that lost the other copy's UID when the material left.
        """
        if self.next >= len(self.asked):
            return
        point = self.stack[-1]
        rows = self.want[self.cursor:self.asked[self.next]["end"]]
        if all(row[0] == "PhaseChange" for row in rows):
            self.offered_return(point)
        for i, (view, a, source, c, _) in enumerate(rows):
            if view != "CardHappen" or place(a)[1] != d.NOWHERE or c or not source:
                continue
            for move, why, b, to, card in rows[i+1:]:
                player, zone, index = place(b)
                if move != "CardMove" or why or zone != OUT or place(to)[1] >= 7:
                    break
                if not card or any(r[0] == "CardMove" and (player, OUT) in
                                   (place(r[2])[:2], place(r[3])[:2]) for r in rows[:i]):
                    continue
                uid = self.uid(player, OUT, index)
                if not uid or self.card(uid) != card or not self.up(player, index):
                    continue
                changed = self.return_slot(point, a & 1, source, player, card, uid)
                if changed:
                    self.back(point)
                    self.stats["return identified by a surviving copy"] += 1

    def offered_return(self, point):
        """An end-phase menu can disclose a return before the move.
        Only use the live link's unique surviving instance. The dialog
        and its following selector can share one public log position."""
        end = self.asked[self.next]["end"]
        for question in self.asked[self.next:]:
            if question["end"] != end:
                break
            if question["ask"][:2] != ["WaitInput", 4]:
                continue
            frame = question["said"][0]["frame"]
            if frame["board"]["phase"] != 5:
                continue
            sources = {r["card_id"] for r in frame["choices"] if r.get("phase_item") == 0 and r.get("card_id")
                       and r["api"] == "command" and r["args"][:2] == [self.me, d.NOWHERE]}
            for source in sorted(sources):
                bindings = []
                for player in (self.me, self.him):
                    for index, uid in enumerate(self.pile(player, OUT)):
                        if not self.up(player, index):
                            continue
                        pair = self.cleared_return(point, self.me, source, player, self.card(uid), uid)
                        if pair:
                            bindings.append(pair)
                if len(bindings) == 1:
                    at, value = bindings[0]
                    struct.pack_into("<I", point.low, at + 4, value)
                    self.back(point)
                    self.stats["return identified by end-phase command"] += 1

    def return_slot(self, point, owner, source, player, card, uid):
        pair = self.cleared_return(point, owner, source, player, card, uid)
        if not pair:
            return False
        at, value = pair
        struct.pack_into("<I", point.low, at + 4, value)
        return True

    def cleared_return(self, point, owner, source, player, card, uid):
        """The record stores a UID above four position bits. Departure
        clears the UID and can reset the position to the empty marker.
        Retain the original flags of a proven surviving copy."""
        departure = next((n for n in range(self.cursor-1, -1, -1)
                          if self.want[n][0] == "CardMove" and self.want[n][4] == card
                          and place(self.want[n][2])[:2] == (player, OUT)), None)
        if departure is None:
            return False
        other = self.uids[departure]
        if (not other or other == uid or self.card(other) != card
                or any(self.uids[n] == uid and self.want[n][0] == "CardMove" for n in range(departure, self.cursor))):
            return False
        before = next((p for p in reversed(self.stack) if p.cursor <= departure), None)
        if before is None:
            return False
        direct = (before.why.startswith("RunList ") and
                  all(row[0] == "CardMove" for row in self.want[before.cursor:departure]))
        if not direct:
            before = self.resolved_return_target(owner, source, player, card, uid, other, departure)
            if before is None:
                return False
        # Both UIDs had the same public name and were in the same pile
        # at the selection. A later independently banished copy cannot
        # acquire this record.
        start = SLOTS[OUT][player]
        printed, artwork = card.to_bytes(2, "little"), 0
        if hasattr(self, "forms"):
            self.first(card)
            printed, artwork = self.forms[card]
        for candidate in (uid, other):
            offset = IDS + 8 * candidate
            name = before.low[offset:offset+2]
            if name != printed or before.low[offset+4] != artwork:
                return False
            if not any(start <= pos < start + 600 for pos in card_slots(before.low, candidate, name)):
                return False
        matches = []
        for at in self.records(self.players(owner)):
            new = struct.unpack_from("<HHIHH", point.low, at)
            old = struct.unpack_from("<HHIHH", before.low, at)
            flags = old[2] & 15
            if (new[0] == new[3] == source and new[1] & 15 == 1 and new[2] in (flags, 1)
                    and old == (*new[:2], other << 4 | flags, *new[3:])):
                matches.append((at, uid << 4 | flags))
        return matches[0] if len(matches) == 1 else None

    def resolved_return_target(self, owner, source, player, card, uid, other, departure):
        """A target selected before responses may leave only on resolution.
        The end-phase command can cover several returns. Its presence alone
        cannot establish that this particular copy also returned."""
        if (departure < 4 or self.cursor+2 >= len(self.want) or owner == player
                or self.want[self.cursor] != ["CardHappen", 2*d.NOWHERE+owner, source, 0, source]):
            return None
        # Only moves already reported, immediately following this public
        # activation. The command and placement can occupy separate prompts.
        arrived = {}
        for view, why, old, new, name in self.want[self.cursor+1:]:
            if view != "CardMove" or why or place(old)[1] != OUT or place(new)[1] >= 7:
                break
            who = place(old)[0]
            if (who in arrived or place(new)[0] != who or place(new)[2] or not old >> 14 & 1
                    or name != (source if who == owner else card)):
                return None
            arrived[who] = old
        if (set(arrived) != {owner, player} or self.uid(*place(arrived[player])) != uid
                or self.card(self.uid(*place(arrived[owner]))) != source):
            return None
        for prompt in self.asked[self.next:]:
            if prompt["end"] > self.cursor+2:
                break
            if prompt["end"] > self.cursor and prompt["ask"][:2] != ["WaitInput", 7]:
                return None
        lock, link, run, step = self.want[departure-4:departure]
        _, why, frm, to, name = self.want[departure]
        p, z, i = place(frm)
        if (why or (p, z, name) != (player, OUT, card) or not frm >> 14 & 1 or place(to)[:2] != (player, HAND)
                or lock != ["CardLockon", player, i << 8 | OUT, 0, 0]
                or link[0] != "ChainSet" or link[1] & 1 != player or link[2] != OUT or link[3] <= 0 or link[4] != card
                or run != ["ChainRun", *link[1:]] or step != ["ChainStep", *link[1:3], 0, card]
                or self.uids[departure-4:departure] != [other, uid, uid, 0]):
            return None
        chosen = next((q for q in reversed(self.stack)
                       if q.cursor == departure-4 and q.why == f"RunList {player} 6"), None)
        if not chosen or not 0 < chosen.n <= len(chosen.ways) or chosen.offer.count(other) != 1:
            return None
        index = chosen.offer.index(other)
        if chosen.ways[chosen.n-1] == [("DuelListSetCardExData", index, 1), ("DuelListSetIndex", index)]:
            return chosen

    def turn_about(self):
        """Apply identities disclosed after a shuffle to the saved states.
        If the identities affected a pending link or a shuffled monster
        left the field, mark where to replay the public history.
        Return whether any exchanges were reported.
        """
        some, self.book.crossed = self.book.crossed, []
        for row, x, y in some:
            if row >= max(p.cursor for p in self.stack):
                continue  # the engine has not come to that shuffle yet
            # A draw after a shuffle may reuse a UID that was returned
            # to the Deck in between. Resolve each subsequent exchange
            # from the updated history, including that later draw.
            one, two = self.crossing_owner(row, x), self.crossing_owner(row, y)
            if not one or not two:
                self.book.changed = row if self.book.changed is None else min(self.book.changed, row)
                continue
            # An in-flight effect still uses the original identifier in
            # its callbacks. Replay that link with the resolved identities.
            active = {(link["number"], link["uid"]) for link in self.public.chain if link["uid"] in (one, two)}
            if active:
                start = self.begin(self.cursor)
                if row < start or self.activated_after_shuffle(row, active):
                    self.book.changed = start if self.book.changed is None else min(self.book.changed, start)
            target = self.rebound_target(row, one, two)
            if target is not None:
                self.book.changed = target if self.book.changed is None else min(self.book.changed, target)
                self.stats["chain targets rebound at selection"] += 1
            attack = self.rebound_attack(row,one,two)
            if attack is not None:
                # The native battle still holds the participants it
                # captured at declaration. Reapply the same recorded
                # attack, including its target, with the resolved UIDs.
                self.book.changed = attack if self.book.changed is None else min(self.book.changed,attack)
                self.stats["attack participants rebound at declaration"] += 1
            monsters = self.want[row][0] == "MonstShuffle"
            if self.want[row][0] == "HandShuffle":
                self.rebound_release(row,one,two,self.stack[-1].came)
                # Changing a hand assignment can put a monster's past
                # summons and material use on the wrong copy. These are
                # native per-instance records, independent of its slot.
                entry = self.rebound_monster(row + 1, one, two, self.stack[-1].came)
                if entry is not None:
                    entry = max(row, entry)
                    self.book.changed = entry if self.book.changed is None else min(self.book.changed, entry)
                    self.stats["monster histories rebound at placement"] += 1
            if monsters:
                # Once either card has left its slot, the surviving
                # monster's field state cannot be reconstructed from a
                # four-byte pile entry. Reapply that exit with the two
                # complete field records in their disclosed positions.
                left = self.first_shuffled_exit(row, one, two)
                if left is not None:
                    start = max(row, self.begin(left))
                    self.book.changed = start if self.book.changed is None else min(self.book.changed, start)
                    self.stats["monster shuffle resolved after an exit"] += 1
            for p in self.stack:
                if p.cursor > row:
                    self.exchange_history(p, one, two, row + 1, monsters)
            self.stats["cards that lay the other way round"] += 1
        return bool(some)

    def rebound_release(self,shuffle,one,two,came):
        """A later draw can retire the old name of a card returned to
        the Deck. If a hand shuffle now assigns that return to another
        instance, its cutoff must move with the return. A continuously
        Set card cannot have left the Deck during that field stay."""
        if not getattr(self,"released",None) or not one or not two or one==two:
            return
        p = self.want[shuffle][1]
        if (self.want[shuffle]!=["HandShuffle",p,0,0,0] or p!=self.him
                or one&1!=p or two&1!=p):
            return
        move = {}
        for old,new in ((one,two),(two,one)):
            at = self.released.get(old,0)-1
            if (not shuffle+1<at<len(came) or self.want[at][0]!="CardMove"
                    or self.want[at][2]!=p | DECK<<1 or came[at] in (0,one,two) or came[at]&1!=p):
                continue
            owner,zone,_ = place(self.want[at][3])
            if zone==DECK or zone>OUT or zone>=HAND and owner!=p:
                continue
            # A marker predating the exchanged portion, or a card
            # already elsewhere by this exit, is not interchangeable.
            prior = next((i for i in range(at-1,shuffle,-1)
                          if came[i]==old and self.want[i][0]=="CardMove"),None)
            if prior is None:
                continue
            _,_,src,dst,mid = self.want[prior]
            if not mid and not src>>14 and place(src)[:2]==(p,HAND) and dst==p | DECK<<1:
                move[new] = at+1
        if not move or len(move)==1 and next(iter(move)) in self.released:
            return
        for other in (one,two):
            self.released.pop(other,None)
        self.released.update(move)
        self.stats["hidden deck exits rebound after hand shuffle"] += len(move)

    def rebound_target(self, shuffle, one, two):
        """A late hand disclosure can exchange two face-down occupants.
        The native chain still holds the handle recorded when a target
        was selected. Reapply the recorded choice before resolving it.
        An intact field shuffle does not substitute object handles.
        """
        if self.want[shuffle][0] != "HandShuffle":
            return None

        def affected(items):
            return {(t["uid"], tuple(t["slot"])) for t in items if t["uid"] in (one, two)}

        pending = affected(getattr(self.public, "locked", ()))
        active = {(link["number"], link["uid"]): affected(link["targets"])
                  for link in self.public.chain if link.get("targets") and link.get("state") != 2}
        if not pending and not any(active.values()):
            return None
        recorded = self.stack[-1].came
        start = max(shuffle, self.begin(self.cursor))
        for n in reversed(range(max(start, shuffle + 1), min(self.cursor, len(recorded)))):
            event, a, b, c, _ = self.want[n]
            if event == "ChainSet":
                pending = active.get((c, recorded[n]), ())
            elif event == "CardHappen":
                pending = ()
            elif event == "CardLockon" and not c and (recorded[n], (a & 1, b & 255, b >> 8)) in pending:
                return start
        return None

    def rebound_attack(self, shuffle, one, two):
        """Locate an unfinished attack affected by a late disclosure.
        A chain can finish inside the Damage Step without ending the
        attack. Use the saved field, not identities on a later board.
        """
        stop = min(self.stack[-1].cursor,len(self.want))
        for n in range(stop-1,shuffle,-1):
            view,a,b,c,mid = self.want[n]
            if view in ("BattleRun","BattleEnd","PhaseChange","TurnChange","DuelEnd"):
                return None
            if view != "BattleAttack":
                continue
            player,zone = a&255,a>>8
            start = n if c == -1 else n-1
            if (player not in (0,1) or b != 1-player or not 0 <= zone < 7 or not -1 <= c <= 7
                    or mid or start <= shuffle or self.want[start] != ["BattleAttack",a,b,-1,0]):
                return None
            point = self.stack[self.entry_before(start)]
            waiting = getattr(point,"waiting",None)
            if point.cursor != start or waiting and waiting[:2] == ("WaitInput",8):
                return None
            places = [(player,zone)]
            if 0 <= c < 7:
                places.append((b,c))
            for side,index in places:
                pos = self.zone(side,index)
                data = point.low[pos:pos+4]
                if len(data)==4 and any(data[:2]) and (data[3]*2+(data[2]&1)) in (one,two):
                    return start
            return None
        return None

    def rebound_monster(self, since, one, two, came):
        """Rebuild from the command that assigned the first monster
        placement in the exchanged history. A Deck exit can itself
        be the placement. Reuse recorded choices so the
        engine creates the matching summon and material history itself.
        """
        for n in range(since, len(came)):
            if came[n] not in (one, two):
                continue
            view, action, src, dst, _ = self.want[n]
            if view != "CardMove":
                continue
            if (place(src)[1]<7 and not place(src)[2] and not src>>14&1
                    and place(dst)[1]==OUT and not dst>>14):
                # A face-down banishment can retain a native reference
                # for a delayed return beyond ChainEnd. Rebind at the
                # effect that took this instance, not at its normal Set.
                return self.begin(n)
            if place(dst)[1] >= 7 or place(dst)[2]:
                continue
            # A normal Set, even with a Tribute, has no summon history.
            # Rebind its hidden slot in place. A face-down Special
            # Summon still belongs to the summoned instance.
            if action >> 16 & 255 == 5:
                continue
            if place(src)[1] >= 7 or place(src)[2]:
                return self.begin(n)
        return None

    def first_shuffled_exit(self, row, one, two):
        point = self.stack[-1]
        for n in range(row + 1, min(point.cursor, len(point.came))):
            if point.came[n] not in (one, two):
                continue
            view, _, b, _, _ = self.want[n]
            if view == "CardMove" and place(b)[1] < HAND and not place(b)[2]:
                return n
        return None

    def activated_after_shuffle(self, row, active):
        """A hand can shuffle after ChainEnd but before the next link.
        Require its source and ChainSet together. CardHappen alone can
        also report a continuous effect without creating a link.
        """
        recorded = self.stack[-1].came
        sources = set()
        for n in range(row + 1, min(self.cursor, len(recorded))):
            view, a, b, c, _ = self.want[n]
            uid = recorded[n]
            if view == "CardHappen":
                sources.add((uid, *place(a)[:2]))
            elif view == "ChainSet":
                if (c, uid) in active and (uid, a & 1, b) in sources:
                    return True
                sources.clear()
        return False

    def crossing_owner(self, row, way):
        """Use the updated history. If identical copies changed slots in
        a later pile, require membership in the hand that was shuffled.
        """
        first, point = self.book.first[way], self.stack[-1]
        now = point.here.get(way) or (point.came[first] if first is not None and first < point.cursor else 0)
        if self.want[row][0] != "HandShuffle":
            return now
        before = next((p for p in reversed(self.stack) if p.cursor <= row), None)
        prior = before.here.get(way) if before is not None else None
        if not prior or prior == now:
            return now
        side = self.want[row][1] & 1
        hand = set()
        for pos in range(SLOTS[HAND][side], SLOTS[DECK][side], 4):
            if not before.low[pos] and not before.low[pos+1]:
                break
            hand.add(before.low[pos+3] * 2 + (before.low[pos+2] & 1))
        for n in range(before.cursor, row):
            view, _, b, c, _ = self.want[n]
            if view == "CardMove":
                if place(b)[:2] == (side, HAND):
                    hand.discard(point.came[n])
                if place(c)[:2] == (side, HAND):
                    hand.add(point.came[n])
        return prior if prior in hand and now not in hand else now

    def exchange_history(self, point, one, two, since, whole=False):
        """Update the saved event and visible-slot bindings together.
        Copies can move again from the same pile before our next prompt.
        """
        moved_intact = self.cross(point.low, one, two, whole)
        swap = {one: two, two: one}
        # Only links set inside the exchanged history are rebound
        # on replay. A pre-existing link can run or end after the
        # shuffle, still referring to the original engine handle.
        rebound = set()
        rows = getattr(self,"want",())
        for n in range(since,len(point.came)):
            if n < len(rows):
                view,_,_,number,_ = rows[n]
                if view=="ChainSet":
                    if number==1:
                        rebound.clear()
                    rebound.add(number)
                elif view in ("ChainRun","ChainEnd"):
                    recorded = number in rebound
                    if view=="ChainEnd" and number==1:
                        rebound.clear()
                    if not recorded:
                        continue
            point.came[n] = swap.get(point.came[n],point.came[n])
        # The saved seat belongs to this exact engine snapshot. A later
        # disclosure may have exchanged a hidden UID with one already in
        # a visible pile. Its public stay follows the same exchange.
        if getattr(point, "mind", None):
            mind = pickle.loads(point.mind)
            public, seat = mind
            # A late hand disclosure substitutes object handles even
            # after the cards reached the field. A physical shuffle of
            # intact field records moves the objects with their handles.
            if not moved_intact:
                uid = lambda u: swap.get(u,u)
                def keys(table):
                    return {uid(u): value for u,value in table.items()}

                if "equips" in public:
                    public["equips"] = {uid(u): uid(v) for u,v in public["equips"].items()}
                for zone, sides in public.get("shown",{}).items():
                    public["shown"][zone] = tuple(keys(table) for table in sides)
                for name in ("stays", "pile_entry", "pile_prints", "backs", "visible", "under", "face_types"):
                    if name in seat:
                        seat[name] = keys(seat[name])
                if "met" in seat:
                    seat["met"] = {uid(u) for u in seat["met"]}
                if seat.get("commanded"):
                    seat["commanded"] = uid(seat["commanded"])
                if placed := seat.get("placed"):
                    seat["placed"] = uid(placed[0]), placed[1]
                if saved := seat.get("resolved_field"):
                    seat["resolved_field"] = (saved[0],uid(saved[1]),*saved[2:])
                for name in ("coin_source","awaiting_coin"):
                    if saved := seat.get(name):
                        seat[name] = (saved[0],uid(saved[1]),*saved[2:6],uid(saved[6]),saved[7])
                # Slot validity is an equality test. Apply the same
                # permutation to the references as to the occupants,
                # including stale targets that must remain stale.
                references = list(public.get("locked", ()))
                for link in public.get("chain", ()):
                    references.extend(link["targets"])
                    if link.get("number") in rebound:
                        references.append(link)
                if public.get("activating"):
                    active = public["activating"]
                    references.append(active)
                    # ChainSet looks up the last occurrence by UID. Only
                    # the pending activation changes, never an older use.
                    last = next((h for h in reversed(public.get("happened", ()))
                                 if all(h.get(k) == v for k, v in active.items())), None)
                    if last:
                        references.append(last)
                for item in {id(item): item for item in references}.values():
                    item["uid"] = uid(item["uid"])
                point.mind = pickle.dumps(mind, -1)
        point.here = {w: swap.get(u, u) if self.book.first[w] is not None and self.book.first[w] >= since else u
                      for w, u in point.here.items()}

    def cross(self, low, one, two, whole=False):
        """Two cards change places in a state, wherever they lie; how a card lies stays with the place, but what lasts on a monster goes with it where
        the monsters themselves were shuffled (whole)."""
        if whole:
            holds = lambda at, uid: low[at + 3] == uid >> 1 and low[at + 2] & 1 == uid & 1 and low[at : at + 2] != bytes(2)
            zones = [self.zone(p, z) for p in (0, 1) for z in range(HAND)]
            x, y = (next((at for at in zones if holds(at, uid)), None) for uid in (one, two))
            if x is not None and y is not None:
                low[x : x + 28], low[y : y + 28] = low[y : y + 28], low[x : x + 28]
                return True
        spots = []
        for uid in (one, two):
            card = bytes(low[IDS + 8 * uid : IDS + 8 * uid + 2])
            spots.extend((p, two if uid == one else one) for p in card_slots(low, uid, card))
        for p, uid in spots:
            low[p : p + 2] = low[IDS + 8 * uid : IDS + 8 * uid + 2]
            low[p + 2], low[p + 3] = low[p + 2] & ~1 | uid & 1, uid >> 1
        # Material cards live in a linked list, outside the field and
        # pile arrays. There must never be two copies of a single UID.
        if len(spots) < 2:
            replace = {one: two, two: one}
            pos = NODES
            while (pos := low.find(b"\xfb\x03", pos, NODES + 256 * 16)) >= 0:  # record 1019: Xyz material
                if (pos - NODES) % 16 == 0 and low[pos + 2] & 15 == 5:
                    old = int.from_bytes(low[pos + 4 : pos + 8], "little")
                    if old in replace:
                        low[pos + 4 : pos + 8] = replace[old].to_bytes(4, "little")
                pos += 1
        return False

    def sort(self, p):
        """What makes a question of his the same one when the way is gone again."""
        n = 0
        for x in reversed(self.stack):
            if x.cursor != p.cursor:
                break
            n += x.why == p.why
        return p.cursor, p.why, n

    def twin(self, act):
        """The chosen hand slot is known after a shuffle. For an unnamed
        Set, only a copy which can be Set qualifies for that slot."""
        (p, z, i), ks, cid, offset = act
        one, x = self.uid(p, z, i), self.way(self.uid(p, z, i))
        if z != HAND or not x or not cid and ks not in ((6,), (7,)):
            return False
        for j in range(self.e("DuelGetCardNum", p, z)):
            two = self.uid(p, z, j)
            if two == one or cid and self.card(two) != cid or not any(self.e("DuelComGetCommandMask", p, z, j) >> k & 1 for k in ks):
                continue
            if (m := self.mixed(x, y := self.way(two))) is not None:
                self.book.trade(m, x, y)
                if not cid and not all(self.book.sound(self.book.ways[w]) for w in (x, y)):
                    self.book.trade(m, x, y)
                    continue
                # The Set moved to this anonymous hand slot at the
                # shuffle. Its Tribute requirement moves with it. Apply
                # that evidence before submitting the Set in the shadow.
                if not cid and ks == (6,) and self.free(two) and self.card(two) == MONSTER:
                    stay = self.book.about[self.cursor + offset]
                    kind = self.book.kind[stay]
                    if self.book.of[stay] == y and kind in ("m1", "m2"):
                        self.name(two, FILLER[kind])
                        self.stats["tribute class transferred at a hand shuffle"] += 1
                self.stats["copies the other way round"] += 1
                self.exchange(p, z, i, j)
                return True
        return False

    def mixed(self, x, y):
        """The last time two cards were shuffled together, None if they never were."""
        some = self.book.shuffles
        both = (m for m in range(len(some) - 1, -1, -1) if some[m][0] < self.cursor and {x, y} <= {self.book.of[s] for s in some[m][1]})
        return next(both, None) if x and y and x != y else None

    def bind_hand_selection(self):
        """A unique legal cost in a shuffled hand and the slot that
        publicly leaves are the same object. Bind it in the open list.
        The UID's first binding may predate a return to the deck."""
        n, book, player = self.cursor, self.book, self.him
        if n + 1 >= len(self.want):
            return
        if (getattr(self,"waiting",None) == ("RunList",player,39,0,player)
                and piles.bind_remaining_material(self)):
            return
        if (getattr(self,"waiting",None) == ("RunList",player,39,0,player) and self.want[n][0] == "CardLockon"
                and (not self.stack or self.stack[-1].cursor != n or self.stack[-1].why != f"RunList {player} 39")
                and (piles.bind_anonymous_material(self) or piles.bind_shuffled_material(self))):
            return
        mark, move = self.want[n:n + 2]
        if (mark[0] != "CardLockon" or mark[1] & 1 != player or mark[2] & 255 != HAND or mark[3] != 1
                or move[0] != "CardMove" or place(move[2]) != (player, HAND, mark[2] >> 8)):
            return
        stay = book.about[n]
        m = book.mixed[stay]
        if m is None or book.about[n + 1] != stay:
            return
        pile = self.pile(player, HAND)
        legal = {uid for _, uid, z, *_ in self.e.list()["items"] if z == HAND and uid in pile}
        i = mark[2] >> 8
        if i >= len(pile) or len(legal) != 1 or pile[i] in legal or self.free(pile[i]):
            return
        uid = legal.pop()
        x = book.of[stay]
        y = next((book.of[t] for t in book.shuffles[m][1] if self.owner(book.of[t]) == uid), None)
        if not y or self.owner(x) != pile[i]:
            return
        lhs, rhs = book.cut(x, m), book.cut(y, m)
        if not (book.sound(book.ways[x][:lhs] + book.ways[y][rhs:])
                and book.sound(book.ways[y][:rhs] + book.ways[x][lhs:])):
            return
        book.trade(m, x, y)
        self.exchange(player, HAND, i, pile.index(uid))
        self.stats["hand costs bound by the list"] += 1

    def other(self, one, two, tried):
        """The engine takes another card of his hand than the log. Once they were shuffled nobody knows which lay where: as far as nothing that is
        known of them speaks against it the two change places at the last question."""
        book, x, y = self.book, self.way(one) if one else 0, self.way(two) if two else 0
        if (m := self.mixed(x, y)) is None or tried["twin", m, min(x, y), max(x, y)]:
            return False
        tried["twin", m, min(x, y), max(x, y)] += 1
        book.trade(m, x, y)
        if not (book.sound(book.ways[x]) and book.sound(book.ways[y])):
            book.trade(m, x, y)
            return False
        self.stats["hand cards the other way round"] += 1
        top = self.stack[-1]
        if book.shuffles[m][0] < top.cursor:
            self.back(top)
            pile = self.pile(self.him, HAND)
            if one in pile and two in pile:
                self.exchange(self.him, HAND, pile.index(one), pile.index(two), top)
        return True

    def aim(self, uid, tried):
        """An effect works on the card it was aimed at: where it takes another one from a pile than by the log, the row that names the pile's last
        place only was about that other one."""
        book, row = self.book, self.cursor
        x = book.of[book.about[row]] if book.about[row] else 0
        if not x or self.way(uid) == x:
            return False
        pile, aimed, about = place(self.want[row][2])[:2], [], lambda n: book.of[book.about[n]] if book.about[n] else 0
        for n in range(row - 1, -1, -1):
            view, a, b, c, _ = self.want[n]
            if view == "ChainEnd" and c == 1 or view == "CardMove" and about(n) == x:
                break  # it came there only then
            if view == "CardLockon" and not c and (a & 1, b & 255) == pile:
                aimed.append(n)
        n = next((n for n in aimed if self.uids[n] == uid and not tried["aim", n]), None)
        if n is None:
            return False
        tried["aim", n] += 1
        self.stats["aimed at another card"] += 1
        was, twin = about(n), next((k for k in aimed if k != n and about(k) == x), None)
        book.aim(n, x)
        if was and twin is not None:
            book.aim(twin, was)  # the two were aimed at the other way round
        return True

    def gone(self, uid, tried):
        """A link does nothing to a card the engine has it aimed at: it was aimed at one that has left the pile since, as another link was paid for or
        resolved."""
        book, want, row, start = self.book, self.want, self.cursor, self.begin(self.cursor)
        link = next((r[3] for r in reversed(want[start:row]) if r[0] == "ChainRun"), 0)
        end = next((n for n in range(start, row) if want[n][0] == "ChainSet" and want[n][3] == link), start)
        for n in range(end - 1, start, -1):
            view, a, b, c, _ = want[n]
            if view == "CardHappen":
                break
            if view != "CardLockon" or c or self.uids[n] != uid:
                continue
            for k in range(end + 1, row):
                x = book.of[book.about[k]] if want[k][0] == "CardMove" and place(want[k][2])[:2] == (a & 1, b & 255) and book.about[k] else 0
                if x and not tried["gone", n, x]:
                    tried["gone", n, x] += 1
                    self.stats["aimed at a card that left"] += 1
                    book.aim(n, x)
                    return True
        return False

    def drop(self, level):
        """Back to there: the ways gone from the questions after it are the first to be tried when they come again."""
        while len(self.stack) > level + 1:
            p = self.stack.pop()
            if p.n and len(p.ways) > 1:
                self.habit[self.sort(p)] = p.first, p.ways[p.n - 1]

    def again(self, level):
        """The way that led on from there is gone again."""
        if not self.stack[level].ways:
            level += 1  # where the cards were put no way led to
        if level == len(self.stack):
            return
        self.drop(level)
        p = self.stack[level]
        p.ways.insert(0, p.ways.pop(p.n - 1))
        p.n = 0

    def empty_search(self):
        """A mandatory selection cannot take a card when its link has
        ended with no movement. Retire already consumed copies together,
        before any list index, position or zone can be selected.
        """
        at = self.cursor
        if (at >= len(self.want) or self.want[at][0] != "ChainEnd"
                or self.want[at][3] != self.public.resolving
                or self.next < len(self.asked) and self.asked[self.next]["end"] <= at):
            return False
        group = self.e.list()
        rows = group["items"]
        if not group["min"] or group["multi"] or not rows:
            return False
        if len(rows) == 1 and rows[0][2] == EXTRA and rows[0][1] in self.pile(self.him, EXTRA):
            # An effect can be legal at activation, then lose the field
            # material in response. Inspect the only remaining summon.
            # If all its payments are in hand and no payment occurred,
            # an anonymous hand card cannot be an eligible substitute.
            with d.aside(self.e):
                seen = []
                calls = d.submit(self.e, "RunList", 6, dict(api="list", args=[0]))
                request = d.after(self.e, calls, seen)
                if (not request or request[:2] != ("WaitInput", 8) or self.e.waiting[-1] != self.him
                        or request[3] & 5 or any(view in d.LOGGED for view, *_ in seen)):
                    return False
                slots = [(p, z, i) for p, z, i, mask in self.e.commands() if mask & d.TARGET]
                if not slots or any(at[:2] != (self.him, HAND) for at in slots):
                    return False
                hand = [self.uid(*at) for at in slots]
            if not self.exclude(hand):
                return False
            self.stats["summon without a remaining hand payment"] += 1
            return True
        if any(x[2] != DECK or (x[1] & 1) != self.him for x in rows):
            return False
        pairs = self.consumed_copies([x[1] for x in rows])
        if not pairs:
            return False
        for uid, departure in pairs.items():
            self.release(uid, departure + 1)
            self.excluded[at, uid] = {self.card(uid)}
            self.name(uid, MONSTER)
        self.stats["prior exits confirmed at resolution"] += len(pairs)
        return True

    def later_hand_requirement(self, uid):
        """A later Set or face-down summon can involve a monster that joins the
        hand after a link ends. Its type requirement must not create a
        mandatory payment now. Move that suffix only if a single known
        arrival can take it and both public histories remain valid.
        """
        book, way = self.book, self.way(uid)
        kind = book.must(way) if way else None
        if not way or book.label(way) or kind != "n" and kind not in LEVELS:
            return False
        path = book.ways[way]
        start = next(i for i, stay in enumerate(path) if book.kind[stay])
        mix = book.mixed[path[start]]
        if mix is None:
            return False
        row, group = book.shuffles[mix]
        if row <= self.cursor or self.want[row][:2] != ["HandShuffle", self.him]:
            return False
        arrivals = {book.of[book.about[n]] for n in range(self.cursor, row)
                    if self.want[n][0] == "CardMove" and self.want[n][4]
                    and place(self.want[n][3])[:2] == (self.him, HAND)}
        compatible = []
        for stay in group:
            other = book.of[stay]
            if other not in arrivals or other == way:
                continue
            k = book.cut(other, mix)
            head, tail = book.ways[other][:k], book.ways[other][k:]
            if kind in LEVELS and not self.suits(book.label(other), kind):
                continue
            if (not any(book.name[s] for s in head) or any(book.name[s] or book.kind[s] for s in tail)
                    or not book.sound(head + path[start:]) or not book.sound(path[:start] + tail)):
                continue
            compatible.append(other)
        if len(compatible) != 1:
            return False
        book.trade(mix, way, compatible[0])
        self.stats["hand requirements bound to a later arrival"] += 1
        return True

    def exclude(self, candidates):
        """A mandatory search resolved without taking a card. Keep the
        negative evidence local to this search. A wildcard can otherwise
        put the same card back in the list under every placeholder name.
        A later reveal or move of an identified copy takes precedence.
        """
        changed = False
        for uid in dict.fromkeys(candidates):
            if not self.loose(uid):
                continue
            card = self.card(uid)
            ruled_out = self.excluded.setdefault((self.cursor, uid), set())
            if card in ruled_out:
                continue
            ruled_out.add(card)
            changed = True
            other = TRAP if not self.back_row(card) else MONSTER
            if other not in ruled_out and (not self.book.must(self.way(uid)) or (
                    self.waiting[:2] == ("WaitInput", 8) and self.cursor < len(self.want)
                    and self.want[self.cursor][0] == "ChainEnd" and uid in self.pile(self.him, HAND)
                    and self.later_hand_requirement(uid))):
                self.name(uid, other)
        return changed

    def missing_hand_target(self, candidates, tried):
        """A mandatory hand selection ended without a selection. If a
        previously revealed candidate is still in our copy of that hand,
        it must have left it. Match it to an anonymous exit after their
        last shared shuffle. Replay the shuffle, keeping the reveal."""
        book = self.book
        for uid in candidates:
            known = self.real(uid)
            if not known or uid not in self.pile(self.him, HAND):
                continue
            w = self.way(uid)
            for n in range(self.cursor - 1, -1, -1):
                view, _, src, dst, card = self.want[n]
                if view != "CardMove" or card or place(src)[:2] != (self.him, HAND) or place(dst)[1] >= HAND:
                    continue
                other = self.uids[n]
                if not self.free(other):
                    continue
                x = book.of[book.about[n]]
                m = self.mixed(w, x)
                if m is None or book.shuffles[m][0] >= n:
                    continue
                at = book.shuffles[m][0]
                key = "hand exit", self.cursor, w, x, at, n
                if tried[key] or not any(book.name[s] == known for s in book.ways[w][:book.cut(w, m)]):
                    continue
                level = next((i for i in range(len(self.stack)-1, -1, -1)
                              if self.stack[i].cursor <= at and self.stack[i].n), None)
                if level is None:
                    continue
                tried[key] += 1
                book.trade(m, w, x)
                if book.sound(book.ways[w]) and book.sound(book.ways[x]):
                    self.stats["revealed hand cards already played"] += 1
                    return level
                book.trade(m, w, x)
        return None

    def lacks(self, tried):
        """At his question: cards he uses next by the log are not in his deck here. They are named, and the way to the question gone again."""
        n = len(self.names)
        self.stock(min(len(self.want), self.cursor + 30))
        if self.waiting[:2] == ("WaitInput", 2) and self.cursor < len(self.want):
            self.equipped_tribute()
            self.tribute_trigger()
            self.paid_set(self.cursor)
        if self.waiting[:2] == ("RunDialog", 13) and (paid := self.paid_count()):
            spec = self.waiting[3]
            choices = range(spec >> 16 & 15, (spec >> 24 & 255) + 1, spec >> 20 & 15 or 1)
            if paid not in choices and not tried["cost class", self.cursor]:
                # Only the placeholder Level made this known payment
                # impossible. Represent the required class in an otherwise
                # unconstrained slot. The real identity remains undisclosed.
                for uid in reversed(self.pile(self.him, DECK)):
                    current = self.card(uid)
                    target = LEVEL_CLASSES.get(current, {}).get(paid)
                    if self.loose(uid) and target and self.kind(current)[2] in choices:
                        tried["cost class", self.cursor] += 1
                        self.name(uid, target)
                        self.stats["numeric cost from public moves"] += 1
                        break
        if len(self.names) == n:
            return None
        key = "named", self.cursor, tuple(self.names[n:])
        if tried[key]:
            return None
        tried[key] += 1
        return len(self.stack) - 1

    def tribute_trigger(self):
        """The public activation after this summon establishes the
        existence of a legal Tribute candidate, even when the link is
        negated and that candidate is never identified."""
        rows = self.rows(5)
        if len(rows) < 4:
            return
        _, reason, src, dst, card = rows[0]
        if (rows[0][0] != "CardMove" or place(dst)[0] != self.him or reason >> 16 & 255 not in (2, 3)
                or not PLACEMENT.get(card, {}).get("tribute_summon") or rows[1][0] not in ("RunSummon", "RunSpSummon")
                or rows[3][0] != "CardHappen" or rows[3][4] != card or place(rows[3][1]) != place(dst)):
            return
        hand = [u for u in self.pile(self.him, HAND) if u != self.uid(*place(src))]
        if any(self.suits(self.card(u), "m1") or self.suits(self.card(u), "m2") for u in hand):
            return
        slot = next((u for u in hand if self.loose(u) and not self.book.must(self.way(u))), None)
        if slot:
            self.name(slot, FILLER["m1"])
            self.stats["tribute candidates established by activation"] += 1

    def equipped_tribute(self):
        """An equipped monster counted twice for an unknown Set. Model its
        Tribute class with a compatible public specimen, preserving the UID
        and leaving the actual card unknown in the ledger."""
        rows = self.rows()
        if rows[0][0] != "CardHappen" or place(rows[0][1])[1] != d.NOWHERE or rows[0][3]:
            return
        act = self.deed(True)
        if not act or act[1] != (6,) or act[2]:
            return
        uid = self.uid(*act[0])
        if not self.free(uid) or self.suits(self.card(uid), "m2"):
            return
        paid = [place(r[2]) for r in rows[:act[3]] if r[0] == "CardMove" and r[1] >> 16 & 255 == 8]
        if len(paid) != 1:
            return
        host = self.uid(*paid[0])
        if self.card(host) == rows[0][2]:
            required = PLACEMENT.get(self.card(host), {})
            sample = required.get("double_race") or required.get("double_attribute")
            if sample:
                self.name(uid, sample)
                self.stats["double Tributes by material condition"] += 1
                return
        if not any(self.card(equip) == rows[0][2] and target == host for equip, target in self.public.equips.items()):
            return
        kind = self.kind(self.card(host))[0]
        same = next((r[4] for r in reversed(self.want[:self.cursor]) if r[4] and r[0] in ("CardMove", "CardHappen")
                     and self.kind(r[4])[0] == kind and self.suits(r[4], "m2")), None)
        if same:
            self.name(uid, same)
            self.stats["double Tributes indicated by an equip"] += 1

    def redraw(self, off, tried):
        """The card that comes out of his deck lies the other way round with one that may be the one that came."""
        self.again(len(self.stack) - 1)
        top = self.stack[-1]
        self.back(top)
        deck, uid = self.pile(self.him, DECK), off.uid
        kind = self.book.must(self.book.of[self.book.about[off.row]])
        others = [u for u in deck if u != uid] if uid in deck else []
        other = (
            (next((u for u in others if self.real(u) == off.card), 0) if off.card else 0)
            or next((u for u in others if self.free(u)), 0)
            or (0 if off.card else next((u for u in others if kind and self.suits(self.card(u), kind)), 0))
        )
        # Once the same anonymous exit still names the same UID after
        # this exchange, a preceding list already fixed the UID. Moving
        # it again cannot establish which hidden copy left the deck.
        key = "draw", off.row, uid, off.card, other
        if other and not tried[key]:
            tried[key] += 1
            self.exchange(self.him, DECK, deck.index(uid), deck.index(other), top)
            self.stats["draws put right"] += 1
        else:
            self.waive.add((off.row, uid))
            self.stats["draws let be"] += 1

    @staticmethod
    def about(raw):
        """The unique id an event names."""
        if raw[0] == "HandOpen" and raw[2] == 3:
            return raw[3]
        if raw[0] == "RunDialog" and raw[1] == 2:
            return raw[3] & 0xFFFF
        k, half = d.LOGGED.get(raw[0]) or (0, None)
        v = raw[1 + k]
        return 0 if half is None else v & 0xFFFF if half == "lo" else v >> 16 if half == "hi" else v

    def fill(self, uid, cards, hand, tried):
        """The card of his hand that is taken unnamed is one of those that are offered: nobody knows it and it gets such a name, or it lies the other
        way round with one of them."""
        key = "fill", uid, self.cursor, tuple(cards)
        top = self.stack[-1]
        kind = self.book.must(self.way(uid))
        level = len(self.stack) - 1
        if not tried[key] and self.free(uid) and (card := next((n for n in cards if not kind or self.suits(n, kind)), 0)):
            tried[key] += 1
            self.stats["cards taken unnamed"] += 1
            self.name(uid, card)
            return level
        if any(self.other(uid, h, tried) for h in hand):
            return level
        # This selection is already open. A failed assignment must
        # leave its list, not the preceding command, in the engine.
        pile = self.pile(self.him, HAND)
        # A direct exchange outside a shuffle requires equivalent
        # identities. Each assignment is considered once per event.
        h = next((u for u in hand if u in pile and u != uid and not tried["slot", self.cursor, uid, u]
                  and (self.card(u) == self.card(uid) or self.free(u) and self.free(uid))
                  and (not kind or self.suits(self.card(u), kind))), None)
        if uid not in pile or not h:
            return None
        tried["slot", self.cursor, uid, h] += 1
        self.back(top)
        pile = self.pile(self.him, HAND)
        if uid not in pile or h not in pile:
            raise Lost("hand assignment belongs to a different command")
        self.exchange(self.him, HAND, pile.index(uid), pile.index(h), top)
        return level

    def paid_set(self, start):
        """Bind a concealed Set to the Tribute class proved by an LP
        payment. Its level is not revealed. Other links can intervene
        between the payment and the placement."""
        if start is None or self.want[start][0] != "CardHappen":
            return
        _, origin, _, _, source = self.want[start]
        price = PLACEMENT.get(source, {}).get("lp_per_tribute")
        if not price or origin & 1 != self.him:
            return
        paid = link = 0
        resolving = False
        for n in range(start + 1, len(self.want)):
            view, a, b, c, cid = self.want[n]
            if view in ("PhaseChange", "TurnChange"):
                return
            if not link:
                if view == "CardHappen":
                    return
                if view == "LifeDamage" and a == self.him and c >> 8:
                    paid = -b
                if view == "ChainSet":
                    if cid != source or paid not in (price, price * 2):
                        return
                    link = c
                continue
            if view == "ChainRun" and c == link:
                resolving = True
            if view == "ChainEnd" and c == link:
                return
            if not resolving or view != "CardMove" or place(b)[:2] != (self.him, HAND):
                continue
            if a >> 16 & 255 != 5 or place(c)[1] >= 7 or cid or self.book.card(n)[0]:
                return
            uid = self.whose(n) or self.uid(*place(b))
            sample = FILLER["m1" if paid == price else "m2"]
            if uid in self.pile(self.him, HAND) and self.free(uid) and self.card(uid) != sample:
                self.name(uid, sample)
                self.stats["tribute classes from public payment"] += 1
                return next((i for i in range(len(self.stack)-1, -1, -1)
                             if self.stack[i].cursor < start and self.stack[i].n), None)
            return

    def mend(self, off, tried):
        """What lies otherwise in the shadow than in the real duel, put right in the states kept: the level to go on from, or None."""
        want, got, raw = off.want, off.got, off.raw
        stack = self.stack
        top = len(stack) - 1
        row = self.cursor
        if not want or not got:
            return None
        view, a, b, c, cid = want
        if (view == "CardMove" and a >> 24 & 1 and cid and place(b)[0] == self.him
                and place(b)[1] < 7 and b >> 14 & 1 and place(c) == (self.him, HAND, 1)
                and got[0] == "ChainSet" and got[1] & 1 == self.him
                and row + 1 < len(self.want) and self.want[row+1] == got):
            # The link is the right one, but it skipped a public return
            # into a one-card hand. The sole name seen before a shuffle
            # can belong to an intervening Set. Keep that earlier reveal
            # and allow the unobserved survivor to meet the requirement.
            hand = self.pile(self.him, HAND)
            if len(hand) == 1 and self.real(hand[0]):
                return self.missing_hand_target(hand, tried)
        if (view == got[0] == "CardMove" and raw and got[:4] == want[:4] and cid and got[4] and cid != got[4]
                and place(b)[:2] == (self.him, EXTRA) and self.first(cid) == self.first(got[4])
                and (uid := self.about(raw)) and not tried["artwork", row, uid, cid]):
            # A list reports the primary illustration. Only the public
            # move identifies the selected copy's actual artwork. Keep
            # the UID, the list index and the choice made by our agent.
            tried["artwork", row, uid, cid] += 1
            self.name(uid, cid)
            if uid in self.shown:
                self.shown[uid] = cid
            self.stats["extra artwork identified"] += 1
            return top
        if view == "CardLockon" and not c and got[0] == "ChainSet" and got[1] & 1 == self.him:
            # The activation is public, including the targeted material.
            # An anonymous Extra Deck cannot make a target disappear. Give
            # one free slot a representative with the required material
            # relation. No identity is committed to the ledger.
            material, _ = self.book.card(row)
            options = MATERIAL_ZONES.get((material, b & 255), FUSIONS.get(material, ()))
            if options and not tried["material", row] and (start := self.begun(row)) is not None:
                level = next((i for i in range(top, -1, -1) if stack[i].cursor < start and stack[i].n), None)
                slot = next((u for i, u in enumerate(self.pile(self.him, EXTRA))
                             if self.loose(u) and not self.e("DuelGetCardFace", self.him, EXTRA, i) & 255
                             and self.card(u) == LARGE), None)
                if slot and level is not None:
                    tried["material", row] += 1
                    self.name(slot, options[0])
                    self.stats["anonymous fusion materials"] += 1
                    return level
        if view == "LifeDamage" and c >> 8 and a == self.him:
            if (level := self.paid_set(self.begun(row))) is not None:
                return level
        if (got[0] == "CardMove" and place(got[2])[:2] == (self.him, HAND) and raw and
                (got[1] >> 16 & 255 == 10 or got[1] == 0 and place(got[3])[1] in (GRAVE, OUT)
                 and row and self.want[row-1][0] == "CardMove" and place(self.want[row-1][2])[1] == HAND
                 and place(self.want[row-1][3])[1] == place(got[3])[1])):
            # A mandatory discard of all matching cards skips the other
            # hand slots. An unknown card in a skipped slot does not match.
            # A replacement that banishes them can remove the reason code.
            uid = self.about(raw)
            if (self.free(uid) and not tried["discard", uid, row] and
                    (view == "ChainEnd" or view == "CardMove" and a == got[1] and place(b)[1] == HAND
                     and (place(b)[0] != self.him or place(b)[2] > place(got[2])[2]))):
                tried["discard", uid, row] += 1
                self.name(uid, MONSTER if self.back_row(self.card(uid)) else TRAP)
                return top
        if view == got[0] == "LifeDamage" and got[1] == a and got[3] == c and got[2] and b != got[2]:
            # A number chosen to lower a Level can become observable only
            # in the damage from Tributing that monster. Solve the ratio
            # against the Level at the number prompt, then verify by replay.
            level = next((k for k in range(top, -1, -1) if stack[k].why == "RunDialog 13 362"), None)
            if level is not None and not tried["damage", row]:
                point = stack[level]
                tribute = next((r for r in reversed(self.want[point.cursor:row]) if r[0] == "CardMove" and r[1] >> 16 & 255 == 8), None)
                if tribute and place(tribute[2])[1] < 7 and point.n:
                    tried["damage", row] += 1
                    before = self.keep()
                    self.back(point)
                    p, z, i = place(tribute[2])
                    original = self.e.basic(p, z, i)[9] if self.card(self.uid(p, z, i)) == tribute[4] else 0
                    self.back(before)
                    applied = point.ways[point.n - 1][0][1]
                    actual, rem = divmod((original - applied) * b, got[2])
                    way = [("DuelDlgSetResult", original - actual)]
                    if original > applied and not rem and way in point.ways:
                        point.n = point.ways.index(way) + 1
                        self.stats["level changes measured by damage"] += 1
                        return level
        if view == "ChainEnd" and got[0] == "CardLockon" and got[1] & 1 == self.him and got[3] == 2 and not tried["empty", row]:
            # A reveal cannot take place when the associated deck search
            # has no target. Drop only stale assignments for cards already
            # seen leaving the pile, never the known card in the hand.
            tried["empty", row] += 1
            gone = [u for u in self.pile(self.him, DECK) if self.available([u], DECK)]
            if gone:
                for u in gone:
                    self.name(u, MONSTER)
                return max(0, top - 1)
        if (
            view in ("ChainEnd", "DeckShuffle")
            and got[0] == "CardMove"
            and raw
            and place(got[2])[:2] in ((self.him, DECK), (self.him, EXTRA))
            and (uid := self.about(raw))
        ):  # his effect found nothing in the real duel
            key = "nothing", row, uid, self.card(uid)
            if self.free(uid) and not tried[key]:
                tried[key] += 1
                self.stats["cards he does not have"] += 1
                self.name(uid, LARGE if place(got[2])[1] == EXTRA else MONSTER)
                return max(0, top - 1)
            if not self.free(uid) and place(got[2])[1] == DECK and (level := self.left(uid, tried, row)) is not None:
                return level
            if not self.free(uid) and place(got[2])[1] == DECK and self.available([uid], DECK, unseen=True):
                self.name(uid, MONSTER)
                return max(0, top - 1)
        if view == "ChainEnd" and got[0] == "CardMove" and raw and place(got[2])[1] in (GRAVE, OUT) and self.gone(raw[1] & 0xFFFF, tried):
            return -1
        if (
            view == got[0] == "CardMove"
            and raw
            and cid
            and got[4] != cid
            and place(b)[1] in (GRAVE, OUT)
            and place(got[2])[:2] == place(b)[:2]
            and self.aim(raw[1] & 0xFFFF, tried)
        ):
            return -1
        if (
            (got[:4] == want[:4] or view == got[0] == "CardMove" and got[2] == b) and cid and got[4] != cid and raw
        ):  # the same with another card, which may go elsewhere for that
            uid = self.about(raw) if raw[0] == view or view == "CardLockon" else 0
            if not uid and view == "CardFlipTurn":
                uid = self.uid(*place(a))
            if not uid and view == "CardLockon":
                uid = (
                    self.uid(raw[1] & 1, raw[2] & 255, raw[2] >> 8) if raw[0] == view else self.uid(a & 1, b & 255, b >> 8)
                )  # in a deck the log counts the cards shown
            if not uid:
                return None
            first = not tried[uid, cid, row]
            tried[uid, cid, row] += 1
            if self.free(uid) and first:
                self.name(uid, cid)
                return max(0, top - 1)
            came = {x[1] & 0xFFFF for x in self.trail[:-1] if x[0] == "CardMove"} if first else set()
            came |= {x[3] & 0xFFFF for x in self.trail[:-1] if x[0] == "RunDialog" and x[1] == 2} if first else set()
            for n in range(row - 1, -1, -1):  # those shown just before are the right ones
                if self.want[n][0] != "CardLockon":
                    break
                came.add(self.uids[n])
            # Only snapshots at which the current action could have
            # selected a different copy can change this movement.
            start = self.begin(row)
            level = top
            while level >= 0:
                point = stack[level]
                key = "copy", uid, cid, row, point.cursor, point.why, point.mark
                if not tried[key]:
                    break
                if point.cursor < start:
                    return None
                level -= 1
            if level < 0:
                return None
            tried[key] += 1
            self.back(stack[level])
            p = uid & 1
            for z in (DECK, EXTRA):
                pile = self.pile(p, z)
                if uid not in pile:
                    continue
                other = (
                    next((u for u in pile if self.card(u) == cid and u not in came and u != uid), None)
                    or p == self.him
                    and next((u for u in pile if self.free(u) and u not in came and u != uid), None)
                )
                if other:
                    self.name(other, cid) if self.card(other) != cid else None
                    self.exchange(p, z, pile.index(uid), pile.index(other), stack[level])
                    return level
            if (level := self.drawn(uid, cid, row, tried)) is not None:
                return level
            self.stats["not in the pile it comes from"] += 1
            return None
        if (
            view == got[0] == "CardMove"
            and raw
            and got[2] != b
            and got[3] == c
            and got[4] == cid
            and place(b)[:2] == place(got[2])[:2]
            and place(b)[1] in (GRAVE, OUT)
            and not tried["order", b, got[2], row, top]
        ):
            (p, z, x), y, uid = place(b), place(got[2])[2], raw[1] & 0xFFFF
            self.back(stack[top])
            pile = self.pile(p, z)
            i = pile.index(uid) if uid in pile else -1
            j = i + x - y  # the same card from another place: the pile lies in another order, as another copy went out of it before
            if i >= 0 and 0 <= j < len(pile) and self.card(pile[j]) == self.card(uid) == cid and (z != OUT or self.up(p, i) == self.up(p, j)):
                # The copy allowed to leave is at the other position.
                # Keep the order of every unrelated card in the pile.
                tried["order", b, got[2], row, top] += 1
                self.exchange(p, z, i, j, stack[top])
                self.stats["pile copies identified by a move"] += 1
                return top
            if i >= 0 and 0 <= j < len(pile) and min((abs(k - j), k) for k, u in enumerate(pile) if self.card(u) == cid)[1] == i:
                tried["order", b, got[2], row, top] += 1
                step = 1 if j > i else -1
                self.stats["a pile put in another order"] += 1
                for k in range(i, j, step):
                    self.exchange(p, z, k, k + step, stack[top])
                return top
        if (
            view == got[0]
            and view in ("CardLockon", "CardMove")
            and (stack[top].n >= len(stack[top].ways) or not stack[top].why.startswith(("WaitInput 8", "WaitInput 9", "RunList")))
            and (view == "CardMove" or c == got[3])
        ):
            x, y = ((a & 1, b & 255, b >> 8), (got[1] & 1, got[2] & 255, got[2] >> 8)) if view == "CardLockon" else (place(b), place(got[2]))
            one, two = self.whose(row), self.about(raw) if view == "CardMove" else self.uid(*y)
            if (
                x[:2] == y[:2] == (self.him, HAND)
                and x[2] != y[2]
                and not (view == "CardLockon" and self.uid(*x) == one and cid and self.card(two) != cid)
                and self.other(one, two, tried)
            ):
                return top  # but where the log's card lies where the log says, it only was not offered
        return None

    def left(self, uid, tried, row):
        """A card that went back into his deck is not there any more by the log: one of that name that has come out since was this one. From before
        that on they lie the other way round."""
        stack, card = self.stack, self.card(uid)
        came = next((r for r in range(self.cursor - 1, -1, -1) if self.uids[r] == uid and self.want[r][0] in ("CardMove", "CardLockon")), -1)
        for r in range(came + 1, self.cursor):
            h = self.uids[r]
            if (
                self.want[r][0] != "CardMove"
                or place(self.want[r][2])[:2] != (self.him, DECK)
                or not h
                or h == uid
                or self.card(h) != card
                or tried["left", h, uid]
            ):
                continue
            level = max((k for k, p in enumerate(stack) if p.cursor <= r), default=0)
            if r < self.begin(row):
                self.release(uid, r + 1)
                self.name(uid, MONSTER)
                return max(0, len(stack) - 2)
            self.back(stack[level])
            deck = self.pile(self.him, DECK)
            if h not in deck or uid not in deck:
                continue
            tried["left", h, uid] += 1
            self.exchange(self.him, DECK, deck.index(h), deck.index(uid), stack[level])
            self.stay[h] = row
            self.stats["cards that had come out again"] += 1
            return level
        return None

    def drawn(self, uid, cid, row, tried):
        """A card that is wanted from his deck is not in it here: he has drawn it unseen, and the one that came instead of it was not drawn. From
        before that draw on they lie the other way round."""
        book, stack = self.book, self.stack
        for named in (True, False) if uid & 1 == self.him else ():
            for r in range(row - 1, -1, -1):
                view, a, b, c, _ = self.want[r]
                # No earlier draw can still determine an order across a
                # shuffle, or precede the return of this copy to the pile.
                if (view == "DeckShuffle" and a & 1 == self.him or
                        view == "CardMove" and place(c)[:2] == (self.him, DECK) and self.uids[r] == uid):
                    break
                if view != "CardMove" or place(b)[:2] != (self.him, DECK) or not (s := book.about[r]):
                    continue
                h, w = self.uids[r], book.of[s]
                if not h or h == uid or book.label(w) or tried["drawn", h, cid, row] or not (self.card(h) == cid if named else self.free(h)):
                    continue
                if (kind := book.must(w)) and not self.suits(self.card(uid), kind):
                    continue
                level = max((k for k, p in enumerate(stack) if p.cursor <= r), default=0)
                self.back(stack[level])
                deck = self.pile(self.him, DECK)
                if h not in deck or uid not in deck:
                    continue
                tried["drawn", h, cid, row] += 1
                self.name(h, cid) if not named else None
                self.exchange(self.him, DECK, deck.index(h), deck.index(uid), stack[level])
                self.stay[h] = row
                self.stats["draws gone again with another card"] += 1
                return level
        return None

    def provide(self, m, tried):
        """What the server let him do he could do, whatever it took: where the engine does not let him use a card the log says he used, it is made to
        (force.py), once for each row. The level to go on from, or None."""
        stack, him = self.stack, self.him
        now = [(p, p.n) for p in stack]
        for fail in sorted(stack[m].fails.values(), key=lambda f: -f.row)[:3]:
            row = self.cursor = fail.row
            act = self.deed(True) if row < len(self.want) else None
            idle = row and self.want[row - 1][:3] == ["PhaseChange", him, 4] and fail.off and fail.off.got and fail.off.got[0] == "PhaseChange"
            if not idle and (not act or not {2, 3} & {*act[1]}):  # what he says as he uses a card: which effect, what he pays, what it is aimed at
                row = self.begun(row)
            wide = row is None or row in self.pushed
            if wide and ((row := fail.row) in self.widened or not self.unseen(row)):
                continue
            nodes = [*stack[: m + 1], *fail.path]
            for p, n in zip(fail.path, fail.ns):
                p.n = n
            end, second = [("DuelComMovePhase", 5)], [("DuelComMovePhase", 4)]
            went = [j for j, p in enumerate(nodes) if p.n and p.cursor < row and p.ways[p.n - 1][:1] and p.ways[p.n - 1][0][0] == "DuelComMovePhase"]
            if idle and went and (p := nodes[went[-1]]).ways[p.n - 1] == end and second in p.ways:
                p.n = p.ways.index(second) + 1
                self.stats["to Main Phase 2, not to the end"] += 1
                stack[m + 1 :] = fail.path
                return went[-1]  # he left the Battle Phase for the second Main Phase, as he does something there: nothing said so when he left
            start = self.begin(row)  # what an event sets off is told apart as it happens: before the first link of the chain it is used in
            start = start if any(r[0] == "ChainSet" for r in self.want[start:row]) else row
            k = next((k for k in range(len(nodes) - 1, -1, -1) if nodes[k].n and nodes[k].cursor < start), None)
            if k is None:
                k = next((k for k in range(len(nodes) - 1, -1, -1) if nodes[k].n and nodes[k].cursor < row), None)
            if k is None:
                continue
            if wide:
                self.widened.add(row)
                self.stats["found among cards nobody knows"] += 1
            else:
                self.pushed |= {
                    row,
                    *[n for n in range(row, min(len(self.want), row + 6)) if self.want[n][0] == "CardHappen" and self.want[n][1] & 1 == him][:1],
                }
                self.stats["used by force"] += 1
            stack[m + 1 :] = fail.path
            return k
        for p, n in now:
            p.n = n
        return None

    def wider(self, m, far):
        """My request is another one here: something he used in this chain may have been more than the engine made of it, which found nothing for it
        among cards nobody knows. The level to go on from, None if there is no such thing left."""
        start = self.begin(far)
        for row in range(min(far, len(self.want)) - 1, start - 1, -1):
            if self.want[row][0] == "CardHappen" and self.want[row][1] & 1 == self.him and row not in self.pushed and row not in self.widened:
                k = next((k for k in range(m, -1, -1) if self.stack[k].n and self.stack[k].cursor < start), None)
                if k is None:
                    return None
                self.widened.add(row)
                self.stats["used for more than the engine saw"] += 1
                del self.stack[m + 1 :]
                return k
        return None

    def unseen(self, row):
        """Whether a row, or one after it up to the end of its link, tells of his hand, his deck or his Extra Deck."""
        for view, a, b, _, _ in self.want[row : row + 16]:
            if view in ("ChainEnd", "ChainRun", "PhaseChange", "TurnChange"):
                break
            p, z = (
                place(b)[:2]
                if view == "CardMove"
                else (a & 1, DECK) if view == "DeckShuffle" else (a & 1, b & 255) if view == "CardLockon" else (-1, 0)
            )
            if p == self.him and z in (HAND, DECK, EXTRA):
                return True
        return False

    def jump(self, off):
        """The question whose answer may have made the difference, where the ways after it cannot: the level, or None."""
        want, got = off.want, off.got
        if not want:
            return None
        view = want[0]
        same = got and got[0] == view
        kinds = None
        if view == "RunDialog":
            kinds = {4: ("RunDialog 6",), 5: ("RunList 0 14", "RunList 1 14"), 6: ("RunDialog 8",), 7: ("RunDialog 9",), 8: ("RunDialog 13",)}.get(
                want[2]
            )
        elif view == "CardHappen" and same and got[1:3] == want[1:3]:
            kinds = ("RunDialog 6",)
        elif view in ("PhaseChange", "TurnChange"):
            kinds = ("WaitInput 2", "WaitInput 3", "RunDialog 7", "RunDialog 6 231")
        elif (
            got and "ChainEnd" in (view, got[0]) and view != got[0]
        ):  # an effect does something, or nothing: whether it was used is said when its card is activated
            uid = next((self.uids[n] for n in range(self.cursor - 1, -1, -1) if self.want[n][0] == "ChainRun"), 0)
            level = (
                next(
                    (
                        level
                        for level in range(len(self.stack) - 1, -1, -1)
                        if self.stack[level].why.startswith("RunDialog 3 1") and self.stack[level].waiting[3] & 0xFFFF == uid
                    ),
                    None,
                )
                if uid
                else None
            )
            return (
                level
                if level is not None and self.stack[level].cursor >= self.begin(self.cursor) and self.stack[level].n < len(self.stack[level].ways)
                else None
            )  # not one of an earlier time it was used
        elif view == "CardMove" and same and got[2] == want[2] and got[4] == want[4]:
            x, y = place(want[3]), place(got[3])
            kinds = ("RunDialog 10",) if x == y else ("WaitInput 7",) if x[1] < 13 and y[1] < 13 else None
        elif view == "CardMove" and same and got[3:] == want[3:] and place(got[2])[:2] == place(want[2])[:2]:
            kinds = ("a copy",)  # another one of the copies was taken
        if kinds:
            for level in range(len(self.stack) - 1, -1, -1):
                p = self.stack[level]
                if p.why.startswith(kinds) and p.n < len(p.ways):
                    return level
        return None
