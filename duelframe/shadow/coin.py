"""Public status of a face-up monster after a replacement coin choice.

Only the two matching public fields from a completed resolution can
identify a choice. They do not specify the outcome of a future toss.
"""

FIELD = 12


def continued(seat,before,facts):
    """An automatic receipt is not a seat decision. Retain just the
    two possible preceding rows of this still unpublished interval.
    No handle is added to the observation sent to another process."""
    if facts["log_at"]+len(facts["log"])!=seat.told or seat.log:
        raise ValueError("non-contiguous automatic acknowledgement")
    seat.coin_prefix = facts["log"][-2:]
    if facts.get("throws"):
        seat.coin_throw = facts["throws"][-1][0]
    source,pending = before
    if source and source[0]==seat.told and present(seat,source):
        seat.coin_source = source
    if (pending and pending[0]==seat.told-1 and present(seat,pending)
            and not any(mark[0]==pending[0] for mark in facts.get("coin_marks",()))):
        seat.awaiting_coin = pending


def recent(seat,count):
    if len(seat.log)>=count:
        return seat.log[-count:]
    return (seat.coin_prefix+seat.log)[-count:]


def resolution(rows, i, player):
    if not 2 <= i < len(rows):
        return None
    step,mark,finish = rows[i-2:i+1]
    view,owner,z,number,mid = finish
    if (view != "ChainEnd" or owner != player*257 or not 0 <= z < 7
            or not 0 < number < 65536 or not 0 < mid < 65536
            or step != ["ChainStep",owner,z,0,mid]
            or not mark[4] or mark != ["CardHappen",player | FIELD<<1,mark[4],0,mark[4]]):
        return None
    return player,z,number,mid


def on_table(e,p,z,uid,mid):
    count = e("DuelGetCardNum",p,z)
    return (uid and count > 0 and (z != FIELD or count == 1)
            and e("DuelGetCardUniqueID",p,z,0) == uid and e("DuelGetCardFace",p,z,0) & 255
            and e.card(uid) == mid)


def present(seat,marker):
    _,uid,p,z,_,mid,field_uid,field_mid = marker
    return (p==1-seat.me and on_table(seat.e,p,z,uid,mid)
            and on_table(seat.e,p,FIELD,field_uid,field_mid))


def begin(seat,field_uid):
    """Require an unmarked, visible monster in the resolving link
    and the visible field card that replaces the ordinary toss."""
    seat.coin_source = None
    p = 1-seat.me
    pair = recent(seat,2)
    if len(pair) < 2:
        return
    step,mark = pair
    if (step[0] != "ChainStep" or step[1] != p*257 or not 0 <= step[2] < 7
            or not step[4] or not mark[4] or mark != ["CardHappen",p | FIELD<<1,mark[4],0,mark[4]]):
        return
    number = seat.public.resolving
    if not number or not 1 <= number <= len(seat.public.chain):
        return
    link = seat.public.chain[number-1]
    z,mid,uid = step[2],step[4],link.get("uid")
    if (uid == field_uid or any(link.get(k) != v for k,v in dict(player=p,zone=z,number=number,card=mid,state=1).items())
            or not on_table(seat.e,p,z,uid,mid) or not on_table(seat.e,p,FIELD,field_uid,mark[4])
            or seat.e("DuelGetThisCardEffectFlags",p,z) & 255 or seat.e("DuelGetThisCardParameter",p,z)):
        return
    seat.coin_source = (seat.told+len(seat.log),uid,p,z,number,mid,field_uid,mark[4])


def observe(seat):
    """The room can send the changed status just after the chain end.
    Stop at the next public event or question. Never serialize a UID."""
    pending = seat.awaiting_coin
    if pending is None:
        return
    at,uid,p,z,number,mid,field_uid,field_mid = pending
    if (at != seat.told + len(seat.log)-1 or not (seat.log or seat.coin_prefix) or not present(seat,pending)):
        seat.awaiting_coin = None
        return
    flags = seat.e("DuelGetThisCardEffectFlags",p,z) & 255
    param = seat.e("DuelGetThisCardParameter",p,z)
    if (flags,param) in ((1,2),(2,1)):
        seat.coin_marks.append([at,p,z,number,mid,flags,param])
        seat.awaiting_coin = None


def ended(seat,uid):
    source,seat.coin_source = seat.coin_source,None
    info = resolution(recent(seat,3),2,1-seat.me)
    at = seat.told+len(seat.log)-1
    # Actual tosses and rolls live between consecutive log rows.
    if seat.throws and seat.throws[-1][0] >= at-1 or seat.coin_throw is not None and seat.coin_throw>=at-1:
        return
    if uid and info and source and source[:6] == (at,uid,*info):
        seat.awaiting_coin = source
        observe(seat)


def read(rows, start, marks, player):
    result = {}
    previous = start-1
    if not isinstance(marks,(list,tuple)):
        raise ValueError("invalid public coin marks")
    for mark in marks:
        if (not isinstance(mark,(list,tuple)) or len(mark) != 7 or any(type(x) is not int for x in mark)):
            raise ValueError("invalid public coin mark")
        at,p,z,number,mid,flags,param = mark
        if (not previous < at < start+len(rows) or (flags,param) not in ((1,2),(2,1))
                or resolution(rows,at-start,player) != (p,z,number,mid)):
            raise ValueError("inconsistent public coin mark")
        result[at] = p,z,number,mid,param-1
        previous = at
    return result


def choice(s):
    """Bind the status to the exact link, face-up source and field
    callback. A real toss, a different question or a stale copy cannot
    supply a response to this menu."""
    if s.next >= len(s.asked) or s.waiting != ("RunDialog",11,56,0,s.him):
        return None
    q = s.asked[s.next]
    at = s.cursor
    seen = q.get("coin_marks",{}).get(at)
    if not seen or not 2 <= at < q["end"] or s.next and at-2 < s.asked[s.next-1]["end"]:
        return None
    p,z,number,mid,value = seen
    if (p != s.him or resolution(s.want,at,p) != (p,z,number,mid)
            or s.public.resolving != number or not 1 <= number <= len(s.public.chain)
            or s.throws.get(at) or s.throws.get(at-1)):
        return None
    link = s.public.chain[number-1]
    if (s.uids[at-1] == link.get("uid")
            or any(link.get(k) != v for k,v in dict(player=p,zone=z,number=number,card=mid,state=1).items())
            or not on_table(s.e,p,z,link.get("uid"),mid)
            or not on_table(s.e,p,FIELD,s.uids[at-1],s.want[at-1][4])
            or s.e("DuelGetThisCardEffectFlags",p,z) & 255 or s.e("DuelGetThisCardParameter",p,z)):
        return None
    return value
