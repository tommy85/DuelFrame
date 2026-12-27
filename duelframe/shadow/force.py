"""One change to the engine in this process: whether an effect can be used. Nothing on disk is changed, and no other process."""

import ctypes as C

from .base import DECK, HAND


class Force:
    """The engine's own answer to whether an effect can be used, made yes for some cards: the server let him use them, so what they need is met, seen
    or not. The engine asks whether an effect can be used now; of what an event has set off, whether it still can be once it is that effect's turn;
    and in both the effect itself, whether there is anything it could be used on, which his deck here cannot say."""

    made = None
    ASKS = (
        (0x22BC00, bytes.fromhex("48895c2418" "4889542410" "48894c2408")),
        (0x175E10, bytes.fromhex("48895c2408" "4889542410" "555657" "4154")),
        (0x587BC0, bytes.fromhex("48895c2410" "48896c2418" "5657" "4156" "4883ec20")),
        (0x1F6F40, bytes.fromhex("48895c2408" "48896c2410" "4889742418")),
        (0x1F7120, bytes.fromhex("48895c2408" "48896c2410" "4889742418")),
        (0x1FE860, bytes.fromhex("48895c2408" "48896c2410" "4889742418")),
    )  # where the function begins, and its first commands; the last three do the same as the one before for effects of which one is chosen

    def __init__(self, dll):
        k = C.windll.kernel32
        k.VirtualAlloc.restype = C.c_void_p
        k.VirtualAlloc.argtypes = [C.c_void_p, C.c_size_t, C.c_uint, C.c_uint]
        k.VirtualProtect.argtypes = [C.c_void_p, C.c_size_t, C.c_uint, C.c_void_p]
        page = k.VirtualAlloc(None, 65536, 0x3000, 0x40)
        self.some, self.hits = (C.c_ubyte * 64).from_address(page + 32), C.c_uint.from_address(page + 4)  # a bit for each unique id
        self.hits.value = 0
        self.ring = page + 1024
        self.places, self.page, self.dll, self.k = (
            C.c_uint.from_address(page + 8),
            page,
            dll,
            k,
        )  # by bits what he aims at on the field: 16 * player + zone
        self.aiming = C.c_uint.from_address(page + 12)  # the card that aims
        self.places.value, self.aiming.value, self.turned, self.cards = 0, 0xFFFF, {}, set()
        C.memmove(page + 16384, self.AIM[0] + page.to_bytes(8, "little") + self.AIM[1], len(self.AIM[0]) + 8 + len(self.AIM[1]))
        for n, (at, head) in enumerate(self.ASKS):
            assert C.string_at(dll._handle + at, len(head)) == head, "another duel.dll: find the function again"
            self.turn(k, page, dll._handle + at, head, page + 8192 + 1024 * n, page + 8704 + 1024 * n)
        Force.made = self

    # whether an effect can be aimed at a place: as it is, else yes for that card's effect and one of those places
    AIM = (
        bytes.fromhex(
            "4883ec38" "48894c2420" "89542428" "448944242c" "ffd0" "85c0" "7544" "837c242c0c" "773d" "488b4c2420" "440fb75116" "4181e2ff010000" "49bb"
        ),
        bytes.fromhex("453b530c" "751c" "8b4c2428" "83e101" "c1e104" "034c242c" "458b5308" "41d3ea" "4183e201" "4489d0" "4883c438" "c3"),
    )
    TABLES = 0xEFE000, 0x1251D00  # where the library keeps the effects of each card: its number, what kind, four functions; the second one of these

    def aim(self, uid, card, places):
        """The card he uses now can be aimed at those places: the log says that he does."""
        self.places.value, self.aiming.value = places, uid or 0xFFFF
        if not places or card in self.cards:
            return
        self.cards.add(card)
        lo, base = self.dll._handle + self.TABLES[0], self.dll._handle
        if not self.turned:
            self.table = C.string_at(lo, self.TABLES[1] - self.TABLES[0])
        word, p, old = card.to_bytes(2, "little"), -1, C.c_uint()
        code = lambda x: 0x1000 <= x - base < self.TABLES[0]
        while (p := self.table.find(word, p + 1)) >= 0:
            if p % 8 or p + 40 > len(self.table) or self.table[p + 4 : p + 8] != bytes(4):
                continue
            some = [int.from_bytes(self.table[p + 8 * k : p + 8 * k + 8], "little") for k in (1, 2, 3, 4)]
            if not code(some[0]) or not code(some[1]) or not all(x == 0 or code(x) for x in some[2:]):
                continue
            if some[1] not in self.turned:
                at = self.page + 17408 + 32 * len(self.turned)
                assert at < self.page + 65536 - 32
                C.memmove(
                    at, b"\x48\xb8" + some[1].to_bytes(8, "little") + bytes.fromhex("ff2500000000") + (self.page + 16384).to_bytes(8, "little"), 24
                )
                self.turned[some[1]] = at
            assert self.k.VirtualProtect(lo + p + 16, 8, 0x04, C.byref(old))
            C.c_uint64.from_address(lo + p + 16).value = self.turned[some[1]]
            self.k.VirtualProtect(lo + p + 16, 8, old.value, C.byref(old))

    # A card nobody knows may be any card: whatever an effect looks for in a pile of his, those are among what is found. The engine goes through a
    # pile
    # in one place for each kind of pile, whichever effect it is for: where the function begins, its first commands, the pile.
    SCANS = (
        (0x4C6440, bytes.fromhex("4c894c2420" "4489442418" "89542410" "894c2408"), DECK),
        (0x4C7580, bytes.fromhex("44894c2420" "4489442418" "89542410" "53"), HAND),
    )
    FOUND = (
        0x1253C30  # where the library keeps what it found: how many at 10, how many it still wants at 14, the cards from 24 on, where from at 1224
    )

    def open(self, work):
        """work: where the engine's memory is, in which the piles lie."""
        self.work, self.wild, self.unknown = work, C.c_uint.from_address(self.page + 96), frozenset()
        self.wild.value, self.kept = 0, []
        for n, (at, head, z) in enumerate(self.SCANS if not self.opened else ()):
            at += self.dll._handle
            assert C.string_at(at, len(head)) == head, "another duel.dll: find the function again"
            body, tail, old = self.page + 61440 + 256 * n, self.page + 61440 + 256 * n + 64, C.c_uint()
            C.memmove(tail, head + bytes.fromhex("ff2500000000") + (at + len(head)).to_bytes(8, "little"), len(head) + 14)
            kind = C.CFUNCTYPE(
                C.c_int, *[C.c_int] * (3 + (z == HAND)), C.c_void_p, C.c_void_p, C.c_uint, C.c_uint
            )  # of a hand one card is asked about
            one = kind(lambda *a, z=z, plain=kind(tail): self.scan(plain, z, a))
            Force.scans.append(one)
            code = b"\x83\x3d" + (self.page + 96 - body - 7).to_bytes(4, "little", signed=True) + b"\x00"  # whether that is wanted now
            code += b"\x75\x0e" + bytes.fromhex("ff2500000000") + tail.to_bytes(8, "little")
            code += bytes.fromhex("ff2500000000") + C.cast(one, C.c_void_p).value.to_bytes(8, "little")
            C.memmove(body, code, len(code))
            assert self.k.VirtualProtect(at, 32, 0x40, C.byref(old))
            C.memmove(at, bytes.fromhex("ff2500000000") + body.to_bytes(8, "little") + b"\x90" * (len(head) - 14), len(head))
        Force.opened = True

    def scan(self, plain, z, a):
        """What the engine finds in a pile, the cards there that nobody knows, and those he takes by the log."""
        p, k = a[0] & 1, a[2]
        found = C.c_uint64.from_address(self.dll._handle + self.FOUND).value
        many, wants = C.c_int16.from_address(found + 10), C.c_int16.from_address(found + 14).value
        if p != self.him or C.c_uint64.from_address(found + 16).value or not wants:
            return plain(*a)
        before, n = many.value, plain(*a)
        base, size = self.work + 3548 * p, C.c_uint.from_address(self.work + 3548 * p + (16 if z == DECK else 12)).value
        spots = range(size) if z == DECK else (k,) if not n and 0 <= k < size else ()
        there = {C.c_uint.from_address(found + 24 + 4 * j).value for j in range(before, many.value)}
        for i in spots:
            if 0 < wants <= n:
                break
            v = C.c_uint.from_address(base + (964 if z == DECK else 484) + 4 * i).value
            if (v >> 24 << 1 | v >> 16 & 1) not in self.unknown or v in there:
                continue
            n += 1
            if not a[-2] & 1 and many.value < 299:  # else they are only counted
                C.c_uint.from_address(found + 24 + 4 * many.value).value = v
                C.c_uint.from_address(found + 1224 + 4 * many.value).value = 2 * z | p
                many.value += 1
        return n

    opened, scans, him = False, [], -1

    def rest(self):
        """The engine is as it is."""
        self.let()
        self.wild.value, self.aiming.value = 0, 0xFFFF

    def let(self, *uids):
        """These cards can be used whatever the engine says, and no others."""
        C.memset(self.some, 0, 64)
        for uid in uids:
            self.some[uid >> 3 & 63] |= 1 << (uid & 7)

    @staticmethod
    def turn(k, page, at, head, body, tail):
        """The function at that place is asked by way of one at body, which goes on to it by its first commands, copied to tail."""
        code = bytearray()
        rel = lambda n, target: (target - (body + len(code) + n)).to_bytes(4, "little", signed=True)
        C.memmove(tail, head + bytes.fromhex("ff2500000000") + (at + len(head)).to_bytes(8, "little"), len(head) + 14)
        code += bytes.fromhex("4883ec38" "440fb75116" "4181e2ff010000" "4489542420" "48894c2428")
        code += b"\xe8" + rel(5, tail)  # as it is; the card asked about has its number in the low 9 bits at 0x16
        more = bytes.fromhex("4c8b5c2428" "410f1003" "410f104b10" "410f105320")
        jmp = 5 + 8 + 2
        rest = bytearray()
        base_ = len(code) + 4 + jmp  # what is done where a no is made a yes: the effect asked about is noted down

        def put(b):
            rest.extend(b)

        relr = lambda n, target: (target - (body + base_ + len(rest) + n)).to_bytes(4, "little", signed=True)
        put(more)
        put(b"\x44\x8b\x15" + relr(7, page + 4))
        put(bytes.fromhex("4183e23f" "49c1e206"))
        put(b"\x48\x8d\x05" + relr(7, page + 1024))
        put(bytes.fromhex("4901c2" "410f1102" "410f114a10" "410f115220" "498b4330" "49894230"))
        put(b"\xff\x05" + relr(6, page + 4))
        put(bytes.fromhex("b801000000"))
        code += bytes.fromhex("85c0") + b"\x75" + bytes([jmp + len(rest)]) + bytes.fromhex("448b542420")
        code += b"\x44\x0f\xa3\x15" + rel(8, page + 32)  # whether that card is one of those let
        code += b"\x73" + bytes([len(rest)])
        assert len(code) == base_
        code += rest
        code += bytes.fromhex("4883c438" "c3")
        C.memmove(body, bytes(code), len(code))
        old = C.c_uint()
        assert k.VirtualProtect(at, 16, 0x40, C.byref(old))
        C.memmove(at, bytes.fromhex("ff2500000000") + body.to_bytes(8, "little") + b"\x90" * (len(head) - 14), len(head))
