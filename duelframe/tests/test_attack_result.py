"""A response chain can close before the outcome of an attack is known."""

from types import SimpleNamespace
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from duelframe.shadow import battle
from duelframe.shadow.rules import Rules


class AttackResult(TestCase):
    def scene(self, me=0):
        s = Rules()
        p = 1-me
        s.me, s.him, s.next = me, p, 0
        s.e = Mock(side_effect=lambda op,*args: {"DuelGetCurrentPhase":3,"DuelGetCurrentStep":2,
                                "DuelWhichTurnNow":me,"DuelGetTurnNum":2,"DuelGetCardFace":1}[op])
        s.uid = lambda p,z,i: 20+p
        s.card = lambda uid: uid+80
        s.waiting = s.e.waiting = ("RunDialog",3,battle.NEGATE_ATTACK,0,p)
        s.public = SimpleNamespace(resolving=1,chain=[dict(number=1,player=p,zone=12,card=100,state=1)])
        source = p*257
        s.want = [["PhaseChange",me,3,0,0],["BattleAttack",512+me,p,-1,0],["BattleAttack",512+me,p,2,0],
                  ["CardHappen",16384+24+p,100,11<<16,100],["ChainSet",source,12,1,100],
                  ["ChainRun",source,12,1,100],["ChainStep",source,12,0,100],
                  ["CardFlipTurn",49156+p,1,0,101],["ChainEnd",source,12,1,100]]
        s.cursor, s.asked = 8, []
        return s

    def resume(self,s):
        ask = ["WaitInput",3,0,2]
        cards = [dict(player=p,locate=2,index=0,face_up=True,card_id=100+p) for p in (0,1)]
        board = dict(my_player=s.me,turn_player=s.me,turn=2,phase=3,
                     counts=[[0,0,1] for _ in cards],cards=cards)
        packet = dict(frame=dict(board=board,window="WaitInput",subtype=3,
                                 choices=[dict(api="phase",args=[4])]),
                      facts=dict(ask=ask,chain=[],locked=[],activating=None,resolving=None))
        s.asked.append(dict(end=len(s.want),ask=ask,said=[packet]))
        return packet

    def test_defer_until_regular_battle_commands_without_using_a_reply(self):
        for me in (0,1):
            s = self.scene(me)
            self.assertEqual(battle.boundary(s,9),3)
            self.assertIsNone(battle.negation(s))
            s.asked.append(dict(end=9,ask=["RunDialog",4,1,3],said=[]))
            s.want.extend([["ChainSet",s.him*257,2,1,101],["ChainEnd",s.him*257,2,1,101]])
            self.assertEqual(battle.boundary(s,11),3)
            self.assertIsNone(battle.negation(s))
            self.resume(s)
            self.assertEqual(battle.boundary(s,11),11)
            s.want.append(["BattleAttack",1024+me,s.him,-1,0])
            self.assertEqual(battle.negation(s),1)
            self.assertEqual(battle.boundary(s,11),11)

    def test_calculation_before_the_next_command_is_a_decline_even_for_zero_damage(self):
        s = self.scene()
        s.want.append(["BattleRun",0,0,256,0])
        self.resume(s)
        self.assertEqual(battle.negation(s),0)
        self.assertEqual(battle.boundary(s,9),9)

    def hidden(self,me):
        s = self.scene(me)
        p = s.him
        s.want[7] = ["CardFlipTurn",49152+p,1,0,110]
        packet = self.resume(s)
        packet["frame"]["board"]["cards"][p].update(face_up=False,card_id=0)
        packet["facts"].update(log_at=2,log=s.want[2:])
        pick = deepcopy(packet)
        ask = ["WaitInput",8,47,2]
        pick["facts"].update(ask=ask,log_at=1,log=s.want[1:2])
        pick["frame"].update(window="WaitInput",subtype=8,choices=[
            dict(api="target",args=[p,2,0,12],card_id=0),dict(api="pass",args=[])])
        s.asked.insert(0,dict(ask=ask,end=2,said=[pick]))
        basic = s.e.side_effect
        def read(op,*args):
            if op=="DuelGetCardFace":
                return int(args[0]==me)
            return 1 if op=="DuelGetCardNum" else basic(op,*args)
        s.e.side_effect = read
        def visible(u):
            self.assertEqual(u,20+me)
            return u+80
        def local(player,z,i):
            self.assertEqual(player,me)
            return 20+player
        s.uid = local
        s.card = visible
        return s,pick,packet

    def test_face_down_target_never_needs_the_opposing_name(self):
        for me in (0,1):
            s,pick,packet = self.hidden(me)
            self.assertEqual(battle.negation(s),1)
            packet["frame"]["board"]["cards"][s.him]["card_id"] = 111
            self.assertIsNone(battle.negation(s))

    def test_a_stable_back_requires_the_full_public_interval_and_target_offer(self):
        for issue in ("missing","changed","source","offer","different","gap","turned","hidden","moved",
                      "other attacker","empty source","material count","resolving","lock","middle"):
            s,pick,packet = self.hidden(0)
            if issue=="missing": s.asked.pop(0)
            if issue=="changed": pick["frame"]["board"]["cards"][1]["face_up"] = True
            if issue=="source": pick["facts"]["ask"][2] = 0
            if issue=="offer": pick["frame"]["choices"][0]["args"][1] = 1
            if issue=="different": pick["frame"]["board"]["counts"][1][2] = 2
            if issue=="gap": packet["facts"].update(log_at=3,log=s.want[3:])
            if issue=="turned": s.want[7][1] = 49157
            if issue=="hidden": pick["frame"]["choices"][0]["card_id"] = 110
            if issue=="other attacker": pick["frame"]["board"]["cards"][0]["card_id"] = 110
            if issue=="empty source": pick["frame"]["board"]["counts"][0][2] = 0
            if issue=="material count": pick["frame"]["board"]["counts"][0][2] = 2
            if issue=="resolving": pick["facts"]["resolving"] = 1
            if issue=="lock": pick["facts"]["locked"] = [[1,2,0]]
            if issue=="middle":
                middle = deepcopy(pick)
                ask = ["RunDialog",4,1,3]
                middle["frame"].update(window="RunDialog",subtype=4)
                middle["facts"].update(log_at=2,log=s.want[2:5],ask=ask)
                s.asked.insert(1,dict(ask=ask,end=5,said=[middle]))
                packet["facts"].update(log_at=5,log=s.want[5:])
                self.assertEqual(battle.negation(s),1)
                middle["frame"]["board"]["cards"][0]["card_id"] += 1
            if issue=="moved": s.want[7] = ["CardMove",0,32773,16417,0]
            self.assertIsNone(battle.negation(s),issue)

    def test_no_proof_on_replay_changed_combatant_or_different_link(self):
        for event in (["BattleAttack",512,1,3,0],["PhaseChange",0,4,0,0],
                      ["CardMove",0,4,32,1],["CardSwap",0,5,2,2],
                      ["CardFlipTurn",4,0,1,102],["MonstShuffle",1,4,0,0]):
            s = self.scene()
            s.want.append(event)
            self.resume(s)
            self.assertIsNone(battle.negation(s),event)
        for issue in ("link","dialog","source","earlier","phase","turn","state","declaration"):
            s = self.scene()
            pkt = self.resume(s)
            if issue == "link": s.public.resolving = 2
            if issue == "dialog": s.e.waiting = None
            if issue == "source": s.want[8][4] += 1
            if issue == "earlier": s.asked[-1]["end"] = 8
            if issue == "phase": pkt["frame"]["board"]["phase"] = 4
            if issue == "turn": pkt["frame"]["board"]["turn"] = 3
            if issue == "state": s.public.chain[0]["state"] = 0
            if issue == "declaration": s.want[1][1] = 256
            self.assertIsNone(battle.negation(s),issue)

    def test_an_earlier_command_cannot_be_used_by_a_later_prompt(self):
        s = self.scene()
        self.resume(s)
        s.asked[0]["end"] = 3
        self.resume(s)
        self.assertIsNone(battle.negation(s))
        s.want.append(["BattleRun",0,0,256,0])
        self.assertIsNone(battle.negation(s))

    def test_unverified_return_and_remaining_links(self):
        for issue in ("empty","hidden","missing","changed","locked","phase","turn","earlier link","ambiguous"):
            s = self.scene()
            packet = self.resume(s)
            frame, facts = packet["frame"], packet["facts"]
            board = frame["board"]
            if issue == "empty": board["counts"][0][2] = 0
            if issue == "hidden": board["cards"][0]["face_up"] = False
            if issue == "changed": board["cards"][1]["card_id"] += 1
            if issue == "missing": board["cards"].clear()
            if issue == "ambiguous": board["cards"].append(dict(board["cards"][0]))
            if issue == "locked": facts["locked"].append(1)
            if issue == "earlier link": s.public.chain.append(dict(number=2))
            if issue == "phase": frame["choices"] = [dict(api="phase",args=[3])]
            if issue == "turn": board["turn"] = 3
            self.resume(s)
            self.assertIsNone(battle.negation(s),issue)
            if issue in ("locked","turn","phase"):
                self.assertEqual(battle.boundary(s,9),3,issue)
