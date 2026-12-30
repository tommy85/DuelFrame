"""Overlapping control effects can expire without a transfer event."""
from . import engine as d
from .ledger import place


def transfers(s,uid):
    """The last two changes of controller must describe this same
    continuous field stay and two already resolved effects this turn."""
    end,address,mid = s.cursor,None,s.card(uid)
    sources = []
    if not mid:
        return None
    for n in range(end-1,1,-1):
        row = s.want[n]
        if row[0]=="TurnChange":
            break
        if row[0]!="CardMove" or s.uids[n]!=uid:
            continue
        _,flags,old,new,card = row
        before,after = place(old),place(new)
        p = s.him if sources else s.me
        if (flags!=1<<16 or card!=mid or before[0]!=1-p or after[0]!=p
                or any(z>=7 or i for _,z,i in (before,after)) or old>>14 not in (1,3)
                or new>>14!=old>>14 or not s.same_monster(s.want[n+1:end],after[:2])
                or n<5 or n+1>=end or address is not None and new!=address):
            return None
        declare,lock,opened = s.want[n-5:n-2]
        run,step = s.want[n-2:n]
        source = s.uids[n-2]
        marker = p | run[2]<<1 | 1<<14
        if (run[0]!="ChainRun" or run[1]!=257*p or not 7<=run[2]<13 or run[3]!=1 or not run[4]
                or not source or source==uid or s.card(source)!=run[4]
                or s.uids[n-5:n-1]!=[source,uid,source,source]
                or declare!=["CardHappen",marker,run[4],declare[3],run[4]]
                or declare[3]<=0 or declare[3]&65535 or lock!=["CardLockon",*before[:2],0,0]
                or opened!=["ChainSet",*run[1:]]
                or step!=["ChainStep",run[1],run[2],0,run[4]] or s.want[n+1]!=["ChainEnd",*run[1:]]
                or s.uids[n-2]!=s.uids[n+1]):
            return None
        if not sources:
            current = after
            if (s.uid(*after)!=uid or not s.e("DuelGetCardFace",*after)&255
                    or bool(s.e("DuelGetCardTurn",*after)&255)!=bool(new>>15)):
                return None
        sources.append(run[4])
        end,address = n,old
        if len(sources)==2:
            return current,mid,sources


def receipt(s,slot,mid,source):
    """Read only this seat's already received menu and turn boundary.
    No opponent action is inferred until our phase item has disappeared
    and the monster is still here at the next Draw Phase."""
    p,at = s.me,s.cursor
    if s.next+3>len(s.asked):
        return False
    turn = s.e("DuelGetTurnNum")
    advanced = [["TurnChange",p,0,0,0],["PhaseChange",p,0,0,0]]
    if s.want[at:at+2]!=advanced:
        return False
    consumed,regular,initial = False,None,None
    for j,q in enumerate(s.asked[s.next:]):
        if len(q.get("said",()))!=1:
            return False
        packet = q["said"][0]
        frame,f = packet["frame"],packet["facts"]
        ask,b = q["ask"],frame["board"]
        if (b.get("my_player")!=p or f.get("ask")!=ask or [frame["window"],frame["subtype"]]!=ask[:2]
                or f.get("log_at")!=at or f.get("chain")!=[] or f.get("locked")!=[]
                or f.get("activating") is not None or f.get("resolving") is not None):
            return False
        occupants = [x for x in b["cards"] if (x["player"],x["locate"])==slot[:2]]
        if (len(occupants)!=1 or occupants[0]["index"]!=0 or occupants[0]["face_up"] is not True
                or occupants[0]["card_id"]!=mid or b["counts"][p][slot[1]]!=1+occupants[0].get("overlay",0)
                or b["counts"][p][slot[1]]!=s.e("DuelGetCardNum",p,slot[1])
                or occupants[0].get("turned") is not bool(s.e("DuelGetCardTurn",*slot)&255)):
            return False
        choices = frame["choices"]
        if q["end"]!=at:
            return (consumed and j%2==0 and q["end"]==at+2 and f.get("log")==advanced and ask==["WaitInput",1,0,-1]
                    and len(choices)==1 and choices[0].get("api")=="draw" and choices[0].get("args")==[p,15,0,13]
                    and not choices[0].get("card_id")
                    and (b["turn"],b["turn_player"],b["phase"])==(turn+1,p,0))
        if f.get("log")!=[] or (b["turn"],b["turn_player"],b["phase"])!=(turn,s.him,5):
            return False
        picked = packet.get("row")
        if (j==0 and ask!=["RunDialog",4,1,3] or type(picked) is not int or not 0<=picked<len(choices)):
            return False
        if initial is None:
            initial = b
        if b!=initial:
            return False
        if j%2==0:
            if (ask!=["RunDialog",4,1,3] or choices[picked]["args"]!=[1]
                    or [x.get("args") for x in choices]!=[[1],[0]]
                    or any(x.get("api")!="dialog" or x.get("card_id") for x in choices)):
                return False
            continue
        if ask!=["WaitInput",4,0,2]:
            return False
        if j==1:
            items = [x for x in choices if "phase_item" in x]
            if (len(items)!=1 or items[0]["api"]!="command" or items[0]["card_id"]!=source
                    or items[0]["phase_item"]!=4 or choices[picked] is not items[0]
                    or items[0]["args"]!=[p,d.NOWHERE,0,3] or items[0].get("text_id")
                    or items[0].get("candidate_slot") is not None):
                return False
            regular = [x for x in choices if x is not items[0]]
            if sum(x.get("api")=="pass" and x.get("args")==[] for x in regular)!=1:
                return False
            for option in regular:
                args = option.get("args",[])
                if option.get("api")=="pass" and not args:
                    continue
                if (option.get("api")!="command" or args!=[p,slot[1],0,3]
                        or option.get("card_id")!=mid):
                    return False
        else:
            if choices!=regular or choices[picked]["api"]!="pass":
                return False
            consumed = True
    return False


def expires_first(s):
    """Verify one silent expiration, ending at the public prompt.
    An ambiguous phase list or any resulting move provides no proof."""
    p,e = s.him,s.e
    if (s.waiting!=("RunDialog",4,1,1,p) or getattr(e,"waiting",None)!=s.waiting
            or s.next+3>len(s.asked) or s.asked[s.next]["end"]!=s.cursor
            or s.asked[s.next]["ask"]!=["RunDialog",4,1,3] or e("DuelGetCurrentPhase")!=5
            or e("DuelWhichTurnNow")!=p or s.public.chain or s.public.locked
            or s.public.resolving or s.public.activating):
        return False
    with d.aside(e):
        def answer(call,want):
            seen = []
            result = d.after(e,[call],seen)
            return (result==want[:4] and e.waiting==want
                    and [x for x in seen if x[0]!="CardUpdate" and x!=("RunDialog",0,275,3)]==[result])
        if not answer(("DuelDlgSetResult",1),("WaitInput",4,0,2,p)):
            return False
        items = e.list()["items"]
        if len(items)!=1 or len(items[0])!=6:
            return False
        first,instance,zone,text,flags,uid = items[0]
        if (not first or (instance,zone,text,flags)!=(0,d.NOWHERE,0,4<<16)
                or not uid or not (history:=transfers(s,uid))):
            return False
        slot,mid,(second,prior) = history
        if first!=prior or not receipt(s,slot,mid,second):
            return False
        if (not answer(("DuelComDoCommand",p,d.NOWHERE,0,3),("RunDialog",4,1,0,p))
                or not answer(("DuelDlgSetResult",0),("RunDialog",4,1,3,s.me))
                or not answer(("DuelDlgSetResult",1),("WaitInput",4,0,2,s.me))):
            return False
        return (e.list()["items"]==[[second,0,d.NOWHERE,0,4<<16,uid]]
                and s.uid(*slot)==uid and s.card(uid)==mid and bool(e("DuelGetCardFace",*slot)&255))
