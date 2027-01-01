"""Which string of a card's script names each printed effect, for reading Master Duel's effect numbers.

    python -m tools.mf_runtime_md_effects <project dir: cards.cdb and script/> <out.json> [--order order.json] [--seen seen.json]

The table the converter reads is duelframe/md/effects.json (md/view.py).

Master Duel numbers a card's effects as printed: 11 is the first numbered effect, 21 the first of its Pendulum text
(CardHappen; a command's text number is one less). YGOPro names an effect by the script's string, aux.Stringid(code, k).
A card's activatable effects are registered in the printed order, so they are matched in order twice: by their counts, and
by what their categories and events say against the printed text. An effect is listed when both give the same string, and by
the texts alone where they leave no doubt: every matching that has another place for it fits worse by CLEAR and more. Not so
a card's activation, and an effect with lines to choose from. null says that the script gives the effect no string, and a
string from 16 on is a text of another card, whose code times 16 and index it is (c39931513.lua). HAND has the effects settled
by reading the card, and its rows win. Where one printed effect has several strings (a choice made when it is activated) no
single one is right and it is left out.

"options" is for the lines of such a choice: Master Duel numbers them from 0 as printed, the script passes their strings to
SelectOption, or registers an activation for each. A card is listed when one effect has such lines, its script has one
choice or one set of activations with as many strings, and no other order of those strings fits the lines as well.
CHOICES has those settled by reading the card. "branches" lists the cards whose lines are activations of their own, each
registered with its string: Master Duel asks for the line once the card is activated, YGOPro offers each as a command.

"either" lists those of "branches" that ask yes or no instead, whether to activate the card in its second way: line 0 is no.

"unnamed" says where and when a card has several effects of its own that a player could activate. Where: 1 for the card
itself, set or from the hand, else the zone as the view numbers it (2 hand, 3 monster, 4 spell and trap, 5 graveyard, 6
banished, 7 extra deck). When, as the sum of: 1 among the commands of a main phase, 2 of a battle phase, 4 in a window of
the own turn to begin a chain, 8 to add to one, 16 and 32 in the other player's turn. Master Duel's command there does not
say which effect it is, however many of them can be activated now, and asks for the effect once the card is chosen; where
one alone could be, it names that one. YGOPro offers each as a command and says which. Read from the events and conditions
of the script, it is right for 96 of 100 commands in these places; where it is wrong the view says less than it could.
So is one of a branch card's lines that alone could be activated: the command has the number of the effect, not the line.
"granted" has the string of the effect a card gives another one, as an Xyz material or by a grant: Master Duel asks which
card's effect is meant (RunList 39) and names the giving card as the effect is activated (CardHappen), YGOPro names it by
that string. "alone" has the string of the card's own effect then:
of the one it has in the monster zone (3) or face-up in the spell and trap zone (4), for a card with other strings too.

"lined" has the string of the one effect that asks for a line as it is activated, of a card with several effects: Master Duel
asks before it says which effect it is.

"applied" has the system string YGOPro asks with whether to use an effect of the card that is not activated: 96 for one in
place of a destruction, 218 to 220 for one in place of a payment. For any other it is 95, which the table leaves out.

"applying" has the hints of the choices of cards such an effect makes once the player said to use it, in the script's
order and as "purposes" writes them: the script asks (SelectEffectYesNo, SelectYesNo) in a function of an effect that is
not activated, and the choices of that function and of the effect's functions after it are the effect's.

"ways" is for the choice between two things an effect does (to the hand or to the field) that YGOPro offers as two options
and Master Duel asks about one of, yes or no: for each such question (its text, WORDS) what yes and what no stands for, a
system string or, below 16, one of the card's. "procedures" has the string of the way a card gives to Normal Summon a
monster otherwise, as without a tribute, which YGOPro offers beside the ordinary one: Master Duel asks whether to use it.
"levels" has the card's texts for raising and for lowering a Level, where Master Duel has two general ones; "ends" those for the
top and for the bottom of a deck, where the player says to which a card goes.

"told" has the strings of a card's options that both clients tell the other player of: YGOPro's core tells every option that a
script has the player choose (ASKS), and Master Duel names the line, or the general text of "levels" and "ends", to both (that of
"ends" was met with 10807219 alone, and is taken to be so with the other cards of that list). Of its other
general texts the other player hears nothing (a card's kind, whether a card is shown or a cost paid) or not always (whose deck:
4928565's never, 35569555's only while neither of them is empty). Not here either is what the two would not tell the same: a
branch card's lines, which are effects of their own for YGOPro, a Level that a script changes the only possible way without
asking (QUIET), and an option that a script tells once more (TWICE).

"summoning" has the cards with an effect that ends in a summon by the rules, which YGOPro performs once the link has resolved
and Master Duel within the link: 1 for a Normal Summon or Set, 2 for a summon from the extra deck with its materials, 3 for both;
with 4, 8 or 16 more where the effect has the seat choose the materials of a Synchro, an Xyz or a Link Summon before that.
A summon an effect itself performs, as a Fusion Summon, is none of them.

"negating" lists the cards with an effect a player activates that negates an activation or the effect of a link
(Duel.NegateActivation, NegateEffect): YGOPro says at once that the link failed. Where a card's effects are negated, and where
a lasting effect negates the link as it resolves (a handler of EVENT_CHAIN_SOLVING, as of 10045474), it does as the link's turn
comes. Master Duel's log says of all of them the same.

"instead" is for a cost that another card lets the player pay from the deck, as 32353566 does for the Spell a Witchcrafter
monster discards: YGOPro asks for one card among all that pay it, Master Duel first whether to use that card's effect and
then for a card of the deck (yes) or of the hand and the field (no). For that card: "by", the cards with such a cost;
"deck", the cards that pay it from the deck; "hand", the types of those that pay it from the hand; "field", the cards that
may go from the Spell & Trap Zones in their place. The converter asks once, as YGOPro does (md/request.py).

"materials" has the Fusion Monsters whose procedure takes a varying number of materials by one condition, each with the
fewest it takes.
YGOPro lets the player finish their choice from that number on; Master Duel asks for them one by one, and the way out of
each request performs the summon from that number on and takes the player back before it (md/request.py pieces()).

"groups" lists the cards whose script chooses a group of cards under a condition on the whole of it (Group.SelectSubGroup:
three with different names, two Tuners and the monster they are tuned to). YGOPro asks such a group as one choice that shows
the cards picked so far; Master Duel asks for each card in a request of its own that shows nothing picked (md/request.py
pieces()). Two cards that a script chooses one after the other Master Duel asks the same way, and they are two choices of
YGOPro's (c25274141.lua): the request alone does not tell which it is.

"apart" has, for a card, the hints with which a function of its script asks for one card and at once for one card again,
and with which the script never asks for another number of cards: two targets chosen one after the other
(c29301450.lua) are two choices of YGOPro's. Master Duel asks them as it asks for two cards of one choice, the second
among the cards the first was among without it or as the next kind of a group's cards, and nothing in its request tells
them apart (md/view.py goes_on()).

"entire" has, for a card, the hints with which its script asks for so many cards to put on the field only where there
are more of them, each with that number: where there are just so many it puts them there all, unasked (c1259915.lua, two
of its copies). YGOPro then asks for their places alone. Master Duel asks which of them comes next, a question whose
answers all lead to the same field (md/view.py entirely()).

"plain" lists cards whose initial activation has no description and must not inherit a later effect's description. This
includes the standard equip activation registered by the utility library. Both clients ask with the activation of a Continuous
Trap whether to use the effect now, within the same link, and do not offer it in that chain again (processor.cpp add_chain).

With --order a second table is written, duelframe/md/order.json. "ordered" is for the effects of cards with two strings or more that "cards" does not
name, as the card's text here has no numbers or leaves a doubt: the numbers they would have as printed, by the order the script registers them in. The
order is as good as certain, a number is not: where a request offers several effects of such a card, and not each has a string of its own by the
numbers, the converter goes by the order alone (md/view.py rank()). "forced" has the numbers of a card's effects that have to be activated.
"single" records a sole unambiguous script description where no other activation can supply a different one. "system" holds
literal descriptions used by shared Lua procedures. These are raw YGOPro values and must never be packed as a card's string index.
"contextual" stores two raw descriptions for one printed number when the source's zone or a public Special Summon
identifies the actual registration.

"purposes" says what the player chooses cards for, as the scripts say it (HINT_SELECTMSG, HINTMSG_*), where Master Duel
often says no more than "target": for each string of the card's effects ("-" for one without) the hints of the choices in
its cost and target and of those in its operation, in the script's order, 0 for a choice without a hint; "S" has those of
its own Special Summon. Of several effects with one string, or with none, "#12" has those of the one that has that number
(34447918), and "0:2" or "#12:2" those of an effect once the player chose the option of string 2 (25311006's three things to do),
each where that leaves some out. Helper functions are followed, utility.lua's and procedure.lua's too, and the hints the core
gives itself (CORE) are filled in. A hint that is a text of a card is its code * 16 + the text's index, as the script has it.
Where a cost or target, or an operation, has another effect's done (c69964858.lua: the one of a Spell shown), the list ends
with -1 after the choices before that: those that follow are that effect's, and Master Duel's own text says what they are for.

seen.json, [[code, effect number, times], ...], only reports which effects met in real duels are missing.
"""
import argparse
import collections
import hashlib
import itertools
import json
import re
import sqlite3
from pathlib import Path

ACTIVATABLE = re.compile("IGNITION|TRIGGER|QUICK|ACTIVATE|FLIP")
FORCED = re.compile("TRIGGER_F|QUICK_F")  # an effect that has to be activated
PROCEDURE = re.compile("SUMMON_PROC|SPSUMMON_CONDITION|CANNOT_|REVIVE_LIMIT|LIMIT_SUMMON")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
# What the printed text must speak of when the script's effect has this category or event.
CATEGORY = dict(
    SEARCH="卡组", SPECIAL_SUMMON="特殊召唤|(?:融合|仪式|同调|超量|连接)召唤", DESTROY="破坏", DRAW="抽", REMOVE="除外", NEGATE="无效",
    DISABLE="无效", TOHAND="手卡", TODECK="卡组", ATKCHANGE="攻击力", DEFCHANGE="守备力", TOGRAVE="墓地|送去", DAMAGE="伤害|攻击力", RECOVER="基本分", EQUIP="装备",
    POSITION="守备表示|攻击表示|表示形式", CONTROL="控制权", TOEXTRA="额外卡组", COUNTER="指示物", HANDES="手卡",
    FUSION_SUMMON="融合召唤", SUMMON="召唤", MSET="守备表示", DECKDES="卡组|墓地", TOKEN="衍生物", DICE="骰子", COIN="硬币",
    SSET="盖放", LEAVE_GRAVE="墓地", GRAVE_SPSUMMON="墓地")
EVENT = [("SUMMON_SUCCESS", "召唤"), ("TO_GRAVE", "墓地"), ("EVENT_REMOVE", "除外"), ("EVENT_DESTROYED", "破坏"),
         ("LEAVE_FIELD", "离|破坏|解放|除外"), ("ATTACK_ANNOUNCE", "攻击宣言"), ("BATTLE_DESTROY|BATTLED|DAMAGE_STEP_END", "战斗|攻击破坏"),
         ("BATTLE_START|PRE_DAMAGE|BATTLE_CONFIRM", "战斗|伤害"), ("CHAINING", "发动"), ("PHASE_STANDBY", "准备阶段"),
         ("PHASE_END", "结束阶段"), ("BATTLE_DAMAGE", "战斗伤害"), ("EVENT_TO_HAND", "手卡|加入"), ("BE_MATERIAL|DETACH", "素材"),
         ("EVENT_DRAW", "抽"), ("DISCARD", "丢弃"), ("EVENT_RELEASE", "解放"), ("EVENT_FLIP", "反转"), ("BECOME_TARGET", "对象"),
         ("EVENT_POS", "表示"), ("EVENT_EQUIP", "装备"), ("EVENT_SSET", "盖放")]
CLEAR = 2  # by so much the matching of the texts has to be better than any that has another row for the effect
DRAGON_RULERS = dict.fromkeys((26400609, 53804307, 89399912, 90411554), {11: 2, 12: 0, 13: 1, 14: 3})
HAND = {
    # Explicitly unlabelled activations, including the shared Ritual
    # procedure, cloned activation windows and operations added on equip.
    6351147: {12: None}, 10805153: {11: None}, 14624296: {11: None, 12: None},
    19508728: {11: None}, 21082832: {11: None}, 25244515: {13: None},
    29401950: {11: None}, 38745520: {12: None}, 41410651: {11: None},
    52472775: {11: None}, 53582587: {11: None}, 56727340: {11: 0, 12: None},
    67972302: {11: None}, 73881652: {11: None}, 75361204: {11: None, 12: None},
    95500396: {11: None, 13: None},
    # A printed number is not a registration index. The two can differ
    # after an equip procedure, a delayed trigger or a cloned effect.
    8487449: {13: 0}, 11224103: {12: 0}, 18678554: {11: 0}, 18789533: {12: 0},
    22061412: {12: 0}, 27541563: {12: 1}, 28601770: {12: 1}, 33911264: {13: 0},
    35419032: {11: 0}, 40854197: {12: 0}, 58551308: {11: 0}, 67159705: {12: 2},
    76442347: {11: 0}, 76986005: {11: 0}, 80604091: {11: 0}, 80744121: {11: 0},
    92773018: {11: 0},
    # Descriptions installed by an operation after the initial registration.
    # The events are the attack announcement, the next End Phase, or the Summon trigger.
    77075360: {12: 1}, 71039903: {11: 1}, 41463181: {12: 1},
    65247798: {13: 2}, 28630501: {13: 2}, 92246806: {11: 0, 13: 1},
    **DRAGON_RULERS, 2061963: {11: 1, 12: 0}, 4993187: {11: 0, 12: 1}, 5088741: {11: 0, 12: 1, 13: 2}, 6195332: {12: 1},
    6560411: {12: 1, 13: 2}, 11317977: {12: None}, 13203964: {11: 0}, 18326736: {12: 2}, 22110647: {11: 0, 13: 1}, 22850702: {11: 2}, 27572350: {11: None, 12: 0, 13: 1}, 29280200: {11: 0},
    29302858: {11: 0}, 32909498: {12: 1, 13: 2}, 37474917: {11: 0}, 38007649: {11: None, 12: 1}, 41373230: {13: 0},
    40605147: {11: None}, 41420027: {11: None}, 42711820: {11: 0}, 44405066: {13: 0}, 47679935: {11: None}, 54020393: {11: 0, 12: 1}, 54919528: {13: 1}, 55273560: {12: 0, 13: 1},
    58083496: {11: 0, 13: 1}, 63288573: {11: 0}, 65326118: {11: 0, 13: 2}, 68304193: {12: 1, 13: 2}, 70405001: {11: 0, 13: 1}, 72444406: {11: 0, 12: 1},
    74997493: {1: 0, 2: 1, 3: 2},  # by its lines: what it gives those summoned to its links, its Special Summon, its draw (not met)
    78693036: {12: 0}, 80843006: {11: 0, 12: 1, 13: 2}, 84749824: {11: None}, 87451661: {12: 0}, 91025875: {11: 0, 12: 1}, 91073013: {11: 0},
    91810826: {11: 0, 12: 1, 13: 2}, 92812851: {11: 0, 12: 1}, 92895501: {11: 0}, 93156774: {11: 0}, 94392192: {12: 1, 13: 2},
    94997874: {11: 0, 12: 1}, 98127546: {11: 0}}


# Activated without or with the release of a monster, or with an effect of the card that is asked for with its activation.
EITHER = dict.fromkeys((9212051, 32557233, 68941332, 69164989), {0: 0, 1: 1})
# Of CHOICES, those whose lines are activations of their own, by reading.
BRANCHES = {
    **EITHER, 2106266: {0: 0, 1: 1}, 9091064: {0: 1, 1: 2}, 21984400: {0: 0, 1: 1, 2: 2}, 30338466: {0: 0, 1: 1}, 34989413: {0: 0, 1: 1}, 35906693: {0: 1, 1: 2},
    67835547: {0: 0, 1: 1}, 68250822: {0: 0, 1: 1, 2: 2}, 69003792: {0: 0, 1: 1}, 77765207: {0: 0, 1: 1}, 91073013: {0: 1, 1: 2},
    97769122: {0: 1, 1: 2}, 97946536: {0: 0, 1: 1}}
CHOICES = {
    **BRANCHES, 4891376: {0: 2, 1: 3}, 45171524: {0: 2, 1: 3}, 66730191: {0: 1, 1: 2}, 69964858: {0: 2, 1: 3}, 77456448: {0: 1, 1: 2},
    81560239: {0: 1, 1: 2}}
WHERE = {2: "HAND", 3: "MZONE|ONFIELD", 4: "SZONE|FZONE|PZONE|ONFIELD", 5: "GRAVE", 6: "REMOVED", 7: "EXTRA"}
# The hints the core gives with a choice of its own; DiscardHand's depends on its reason.
CORE = dict(SelectTribute=500, SelectReleaseGroup=500, SelectReleaseGroupEx=500, RemoveOverlayCard=519, SelectFusionMaterial=511,
            SelectSynchroMaterial=512, SelectTunerMaterial=512, SelectXyzMaterial=513, SelectLinkMaterial=533)
CHOICE = re.compile(
    r"Duel\.Hint\(HINT_SELECTMSG\s*,[^,]+,\s*((?:[^()\n]|\([^()]*\))*)\)"
    r"|[.:](Select(?:MatchingCard|Target|ReleaseGroup|ReleaseGroupEx|Tribute|FusionMaterial|SynchroMaterial|XyzMaterial|LinkMaterial"
    r"|SubGroup|SubGroupEach|Unselect|WithSumEqual|WithSumGreater|SameCount|)"
    r"|DiscardHand|RemoveOverlayCard|FilterSelect|CancelableSelect)\("
    r"|\b(?:s|c\d+|aux|Auxiliary)\.(\w+)\("
    r"|\b(if|elseif|else|do|function|repeat|until|end)\b")
SUMMONS = (("AddLinkProcedure", 533), ("AddSynchro", 512), ("AddXyz", 513), ("AddContactFusion", 511))  # the materials of a card's own Special Summon
# By reading. The choice of the first card's two cards comes only with more than two to choose from, seldom met. The second
# releases the tributes, or sends a monster of the Extra Deck to the graveyard after a question of its own; Master Duel offers
# the cards of both ways at once and has no text for either, so they have the tributes' hint.
PURPOSES = {1259915: {"0": [[], [526, 0]]}, 31002402: {"-": [[], [509, 500, 504]]}}
ALWAYS = 63  # the sum of all times
LENT = -1  # after an effect's own hints, where the choices that follow are another effect's (md/view.py purpose())
# What the core tells the other player of: an option chosen. Of a monster's Level some scripts leave out a question with one
# answer, and two scripts tell the option again.
ASKS = re.compile(r"\b(?:Duel\.SelectOption|aux\.SelectFromOptions)\(")
QUIET = re.compile(r"IsLevel(?:Below)?\(\d+\) then \w+=\d|IsLevelAbove\(\d+\) and Duel\.SelectOption")
TWICE = 5772618, 71791814
# The questions about one of two things to do, and the option of YGOPro's that yes stands for: set it on the field, Special
# Summon it, place it in the Pendulum Zone, banish it, add it to the hand.
WORDS = {52: 1153, 53: 1152, 72: 1160, 74: 1192, 305: 1190}
WAYS = {17621695: {72: [3, 4]}, 76794549: {53: [2, 1]}}  # the options are texts of the card
UNNAMED = {51669847: {1: ALWAYS, 2: ALWAYS}}  # Master Duel names no effect in the activation of this card, though its script does
OTHERS = re.compile(r"GetTurnPlayer\(\)\s*(?:~=\s*(?:tp|e:GetHandlerPlayer\(\))|==\s*1-tp)|IsTurnPlayer\(1-tp\)")  # only in the other player's turn
# The summons the core performs once the link has resolved (libduel.cpp: core.summoning_card), and the negations of a link.
SUMMONING = re.compile(r"Duel\.(?:Summon|MSet|SummonOrSet)\("), re.compile(r"Duel\.(?:SynchroSummon|XyzSummon|LinkSummon|SpecialSummonRule)\(")
# Those that are given their materials: which argument they are, and the bit of "summoning" for materials the script has the seat choose.
GIVEN = {"SynchroSummon": (3, 4), "XyzSummon": (2, 8), "LinkSummon": (2, 16)}
NEGATING = re.compile(r"Duel\.Negate(?:Activation|Effect)\(")
# The fusion procedures that take a varying number of materials all by one condition (procedure.lua): where the fewest and
# the most are among the arguments. For these the number picked says whether the group may be finished. A procedure with
# several parts (AddFusionProcCodeFunRep, AddFusionProcFunFunRep, AddFusionProcCode2FunRep, AddFusionProcMixRep) has no
# finish at that number while a part is not filled, and no recording shows what Master Duel's way out does then: their
# monsters are not in the table, and their materials have no row that finishes them.
VARYING = {"AddFusionProcFunRep2": 2, "AddFusionProcCodeRep2": 2}
# By a procedure of the script's own: SelectSubGroup(tp,s.FSFilter1,true,2,99,...). 12381100's (two or four materials) is no
# fewest and more.
FEWEST = {33166263: 2}
GROUPED = re.compile(r":SelectSubGroup(?:Each)?\(")  # a group of cards chosen under a condition on the whole of it
# Where a call that asks for cards has the fewest and the most of them among its arguments.
BOUNDS = dict(SelectMatchingCard=5, SelectTarget=5, Select=1, FilterSelect=2, CancelableSelect=1, SelectReleaseGroup=2, SelectReleaseGroupEx=2,
              SelectTribute=2, DiscardHand=2, SelectTargetFromFieldFirst=5, SelectCardFromFieldFirst=5)
OWN = re.compile(r"GetTurnPlayer\(\)\s*==\s*tp|IsTurnPlayer\(tp\)")
# A cost's filter that takes a card of the deck where another card's effect says so (res), one of the hand, or a face-up one
# of the Spell & Trap Zones with an effect that lets it go in their place.
FROM_DECK = re.compile(r"not c:IsCode\((\d+)\) and c:IsSetCard\((0x[0-9a-fA-F]+|\d+)\)\s*and c:IsType\(([\w+]+)\) and c:IsAbleToGraveAsCost\(\)"
                       r"\s*and c:IsLocation\(LOCATION_DECK\) and res\b")
FROM_HAND = re.compile(r"if c:IsLocation\(LOCATION_HAND\) then return c:IsType\(([\w+]+)\) and c:IsDiscardable\(\) end")
FROM_FIELD = re.compile(r"c:IsFaceup\(\) and c:IsAbleToGraveAsCost\(\) and c:IsHasEffect\((\d+),tp\)")


def fusion_scope(prefix, name, after):
    """Limit analysis to the registered local. Accept a completed setup
    guard and a second trigger that only changes the event on a clone.
    """
    control = r"\b(?:if|while|for|repeat|return|function|do|goto)\b"
    guard = re.compile(r"(?m)^[ \t]*if not \w+\.\w+ then[ \t]*\n(.*?)^[ \t]*end[ \t]*$", re.S)
    prefix = guard.sub(lambda m: m[0] if re.search(control, m[1]) else "", prefix)
    if re.search(control, prefix):
        return None
    if not name:
        return after
    # A new local shadows the registered object for the rest of this body.
    full_suffix = after
    redeclare = re.search(rf"^[ \t]*local\s+{name}\s*=\s*Effect\.CreateEffect\(c\)\s*$",after,re.M)
    if redeclare and not re.search(control, after[:redeclare.start()]):
        after = after[:redeclare.start()]
    clone = re.search(rf"^[ \t]*local\s+(\w+)\s*=\s*{name}:Clone\(\)\s*\n"
                      r"\s*\1:SetCode\(EVENT_\w+\)\s*\n\s*c:RegisterEffect\(\1\)[ \t]*$",after,re.M)
    if (clone and clone[1] != name and len(re.findall(rf"\b{clone[1]}\b", full_suffix)) == 3
            and not re.search(control, after[:clone.start()])
            and re.search(rf"^[ \t]*c:RegisterEffect\({name}\)[ \t]*$", after[:clone.start()], re.M)):
        # Only the registration check elides the copy. created() still
        # records both triggers, including their common description.
        after = after[:clone.start()] + after[clone.end():]
    return after


def fusion_registrations(body):
    """Recognize registered helper calls, including multiline option tables.
    Reject ambiguous rewrites and chained calls rather than guessing the label.
    """
    if "FusionSpell." not in body or re.search(r"""["']|\[=*\[|\blocal\s+FusionSpell\b|\bFusionSpell\s*=""", body):
        return {}
    clean = re.sub(r"--[^\n]*", "", body)
    registrations = {}
    pattern = (r"^[ \t]*(?:local[ \t]+(\w+)[ \t]*=[ \t]*)?"
               r"FusionSpell\.(Create|Register)SummonEffect\((?=c\s*[,\)])")
    for call in re.finditer(pattern, clean, re.M):
        name, kind = call.groups()
        if not name and kind == "Create":
            continue
        depth = 1
        for stop in range(call.end(), len(clean)):
            depth += (clean[stop] == "(") - (clean[stop] == ")")
            if not depth:
                break
        if depth:
            continue
        after = fusion_scope(clean[:call.start()],name,clean[stop+1:])
        if (after is None or after.partition("\n")[0].strip() or re.match(r"\s*[:.\[(]", after)
                or not name and clean[:call.start()].rstrip().endswith("=")):
            continue
        if name:
            setters = re.findall(rf"\b{name}\s*:\s*SetDescription\b", after)
            if (len(re.findall(rf"\b{name}\s*=(?!=)", clean[:stop+1]+after)) != 1
                    or re.search(rf"\bEffect\s*\.\s*SetDescription\s*\(\s*{name}\b", after)
                    or len(setters) > 1
                    or setters and not re.search(rf"\b{name}:SetDescription\(aux\.Stringid\(\w+,[ \t]*\d+\)\)", after)):
                continue
            uses = [line.strip() for line in after.splitlines() if re.search(rf"\b{name}\b", line)]
            if any(not re.fullmatch(rf"(?:c:RegisterEffect\(\s*{name}\s*\)|"
                                     rf"{name}:Set\w+\(.*\)|\w+:SetLabelObject\(\s*{name}\s*\))", line)
                   or len(re.findall(rf"\b{name}\b", line)) != 1 for line in uses):
                continue
            register = re.findall(rf"^[ \t]*c:RegisterEffect\(\s*{name}\s*\)[ \t\r]*$", after, re.M)
            if len(register) != int(kind == "Create"):
                continue
            if kind == "Create" and re.search(r"\b(?:if|while|repeat|for|return)\b",after[:after.index(register[0])]):
                continue
        registrations[clean.count("\n", 0, call.start())] = name
    return registrations


def effects(script):
    """The effects initial_effect creates, in order; clones name the effect they copy."""
    if "FusionSpell." in script:
        script = re.sub(r"--\[(=*)\[.*?\]\1\]", "", script, flags=re.S)
        if re.search(r"\blocal\s+FusionSpell\b|\bFusionSpell\s*=", script):
            script = script.replace("FusionSpell.", "unresolved.")
    body = re.search(r"function \w+\.initial_effect\(c\)(.*?)\n(?:end|function )", script, re.S)
    return created(body[1] if body else "")


def created(body):
    """The effects a function's body creates. A text of a card named in figures is another card's, and has its code."""
    out, by = [], {}
    blank = dict.fromkeys(("Description", "Type", "Range", "Code", "Category", "Property", "LabelObject", "Condition", "Cost", "Target", "Operation"), "")
    registrations = fusion_registrations(body)
    for lineno, line in enumerate(body.split("\n")):
        line = line.split("--")[0]
        if lineno in registrations:
            effect = dict(clone=False, root=len(out), fusion_helper=True, **blank)
            effect.update(Type="EFFECT_TYPE_ACTIVATE", Code="EVENT_FREE_CHAIN",
                          Category="CATEGORY_SPECIAL_SUMMON+CATEGORY_FUSION_SUMMON")
            out.append(effect)
            if variable := registrations[lineno]:
                by[variable] = effect
        elif m := re.search(r"(\w+)\s*=\s*Effect\.CreateEffect\(", line):
            by[m[1]] = dict(clone=False, root=len(out), **blank)
            out.append(by[m[1]])
        elif m := re.search(r"(\w+)\s*=\s*aux\.AddRitualProc", line):
            by[m[1]] = dict(clone=False, root=len(out), **{**blank, "Type": "TYPE_ACTIVATE", "Category": "CATEGORY_SPECIAL_SUMMON"})
            out.append(by[m[1]])
        elif (m := re.search(r"(\w+)\s*=\s*(\w+):Clone\(\)", line)) and m[2] in by:
            by[m[1]] = dict(by[m[2]], clone=True)
            out.append(by[m[1]])
        for name, field, value in re.findall(r"(\w+):Set(\w+)\(((?:[^()]|\([^()]*\))*)\)", line):
            if name in by and field in by[name]:
                by[name][field] = value
    for x in out:
        x["gives"] = by.get(x["LabelObject"].strip()) if "TYPE_GRANT" in x["Type"] else None
    for x in out:
        m = re.search(r"Stringid\(\s*(\w+)\s*,\s*(\d+)\)", x["Description"])
        x["string"] = int(m[2]) + (16 * int(m[1]) if m[1].isdigit() else 0) if m else None
        x["pendulum"] = "PZONE" in x["Range"] and "MZONE" not in x["Range"]
    return out


def printed(text):
    """The numbered effects of each half of the card: [(number, its text), ...]."""
    halves = {10: text, 20: ""}
    if "【灵摆】" in text:
        upper, *lower = re.split("【怪兽效果】|【怪兽描述】", text, maxsplit=1)
        halves = {10: "".join(lower), 20: upper}
    for base, t in halves.items():
        at = [(m.start(), CIRCLED.index(m[1]) + 1) for m in re.finditer(f"([{CIRCLED}])：", t)] + [(len(t), 0)]
        rows = []
        for (start, n), (end, _) in zip(at, at[1:]):
            if n == len(rows) + 1:
                rows.append((base + n, t[start:end]))
        yield base, rows


def activates(text):
    """Whether it says that the effect is activated, and not only speaks of effects that were."""
    return bool(re.search("发动", re.sub("不能把?[^。]*发动|发动的?回合|发动[过了]?的|发动[过了后]", "", text)))


def fit(x, text):
    score = 0 if "TYPE_ACTIVATE" in x["Type"] or activates(text) else -3  # a Spell does not say that it is activated
    for word in re.findall(r"CATEGORY_(\w+)", x["Category"]):
        if word in CATEGORY:
            score += 1 if re.search(CATEGORY[word], text) else -2
    for event, words in EVENT:
        if re.search(event, x["Code"]):
            score += 1 if re.search(words, text) else -2
            break
    for zone, word in (("GRAVE", "墓地"), ("HAND", "手卡")):
        if re.fullmatch("LOCATION_" + zone, x["Range"].strip()):
            score += 1.5 if word in text else -2
    if "QUICK" in x["Type"]:
        score += 1 if re.search("对方|回合|战斗|伤害", text) else -1
    if "FLIP" in x["Type"]:
        score += 1 if "反转" in text else -2
    return score


def by_text(acts, rows, but=None):
    """The best monotone matching by fit(), several effects of the script allowed on one printed, and its score; but: an
    effect and the row it may not have."""
    best = {}

    def go(i, last):
        if i == len(acts):
            return 0, ()
        if (i, last) not in best:
            options = [(s - 2.5, (None,) + at) for s, at in [go(i + 1, last)]]
            for k in range(max(last, 0), len(rows)):
                if (i, k) != but:
                    s, at = go(i + 1, k)
                    options.append((s + fit(acts[i], rows[k][1]) - 2 * (k == last) - .4 * max(0, k - last - 1), (k,) + at))
            best[i, last] = max(options, key=lambda x: x[0])
        return best[i, last]

    return go(0, -1)


def by_count(roots, acts, rows):
    """The matching the counts leave no choice in: of the effects activated, else of all, where an effect of the script
    may only help another."""
    card = any("TYPE_ACTIVATE" in x["Type"] for x in acts)
    said = [n for k, (n, text) in enumerate(rows) if activates(text) or card and k == 0]
    if len(said) == len(acts):
        return said
    if len(roots) == len(rows):
        return [n for (n, _), x in zip(rows, roots) if x in acts]
    return [n for n, _ in rows] if len(acts) == len(rows) else [None] * len(acts)


def strings(script, text):
    """{effect number: string or None} where both matchings agree, or the texts alone leave no doubt; the numbers left open;
    for each number all strings of the effects that stand for it, without and with those of their copies; and for the numbers
    that one effect alone stands for, its place in effects()."""
    found, loose, all_, every, copied, stands = {}, set(), effects(script), {}, {}, collections.defaultdict(set)
    place = {id(x): k for k, x in enumerate(all_)}
    for base, rows in printed(text):
        roots = [x for x in all_ if x["pendulum"] == (base == 20) and not PROCEDURE.search(x["Code"])]
        copies = [x for x in roots if x["clone"] and ACTIVATABLE.search(x["Type"]) and x["string"] != all_[x["root"]]["string"]]
        roots = [x for x in roots if not x["clone"] or any(x is c for c in copies)]
        acts = [x for x in roots if ACTIVATABLE.search(x["Type"])]
        if sum(not x["clone"] for x in acts) > 1:  # the bare activation of a lasting card is not a printed effect
            bare = [x for x in acts if "TYPE_ACTIVATE" in x["Type"] and "FREE_CHAIN" in x["Code"] and not x["Category"]]
            roots, acts = ([x for x in xs if x not in bare] for xs in (roots, acts))
        # A copy with a string of its own is an effect the text has as one of its own (c50720316.lua), also where the texts do
        # not tell the two apart but their number does (c94997874.lua), else a line of the one that is copied (c62265044.lua).
        more, spots = [], dict(zip(map(id, acts), by_text(acts, rows)[1]))
        whole = len(acts) == sum(activates(t) for _, t in rows)
        for x in copies:
            one, two = spots.get(id(all_[x["root"]])), spots.get(id(x))
            if None in (one, two) or one == two and not (whole and "●" not in rows[one][1]):
                more.append(x)
                roots, acts = ([y for y in xs if y is not x] for xs in (roots, acts))
        score, at = by_text(acts, rows)
        one, two = by_count(roots, acts, rows), [None if k is None else rows[k][0] for k in at]
        named = collections.defaultdict(set)
        for a, b, x in zip(one, two, acts):
            if a == b is not None:
                named[a].add(x["string"])
                stands[a].add(place[id(x)])
            every.setdefault(b, set()).add(x["string"])
            loose |= {a, b} - {None} if a != b else set()
        for x in more:
            for root, k in zip(acts, at):
                if root is all_[x["root"]] and k is not None:
                    copied.setdefault(rows[k][0], set(every[rows[k][0]])).add(x["string"])
        found.update({n: min(s) for n, s in named.items() if len(s) == 1})
        for k, (n, text) in enumerate(rows):
            mine = [i for i, x in enumerate(at) if x == k]
            if n in loose and mine and len({acts[i]["string"] for i in mine}) == 1 and not re.search("●|以下", text) \
                    and not any("TYPE_ACTIVATE" in acts[i]["Type"] for i in mine) \
                    and all(score - by_text(acts, rows, (i, k))[0] >= CLEAR for i in mine):
                found[n] = acts[mine[0]]["string"]
                stands[n] = {place[id(acts[i])] for i in mine}
                loose.discard(n)
    found = {n: k for n, k in found.items() if n not in loose}
    return found, loose, [*every.values(), *copied.values()], {n: min(stands[n]) for n in found if len(stands[n]) == 1}


def numbered(script):
    """{number: effect} of a card whose text has no numbers, or leaves a doubt: Master Duel numbers its effects as they are printed all the same, and a
    script registers them in that order, those that are not activated among them, but for how the card is summoned. (Of the cards with numbers 4093
    have their strings in that order, and 8 have not; the numbers themselves are 95 of 100 times these.)"""
    out, number, bare = {}, {False: 10, True: 20}, []
    all_ = [x for x in effects(script) if not x["clone"] and "GRANT" not in x["Type"] and not PROCEDURE.search(x["Code"] + x["Type"])]
    acts = [x for x in all_ if ACTIVATABLE.search(x["Type"])]
    if len(acts) > 1:  # the bare activation of a lasting card is not a printed effect
        bare = [x for x in acts if "TYPE_ACTIVATE" in x["Type"] and "FREE_CHAIN" in x["Code"] and not x["Category"]]
    for x in all_:
        if not any(x is y for y in bare):
            number[x["pendulum"]] += 1
            if any(x is y for y in acts):
                out[number[x["pendulum"]]] = x
    return out


def ordered(found, code):
    """{number: string} of numbered(), where there are two strings or more."""
    out = {n: x["string"] & 15 if x["string"] is not None and x["string"] >> 4 == code else x["string"] for n, x in found.items()}
    return out if len({k for k in out.values() if k is not None}) > 1 else {}


def registration_source(script):
    """Ignore a saved callback prototype only when it is never registered.

    The guarded assignment ends initial_effect, copies the just-registered
    effect and has no other use in this script. Leave all other clones for
    the conservative single-description check.
    """
    if "STATUS_COPYING_EFFECT" not in script or ":Clone(" not in script or re.search(r"\[=*\[", script):
        return script
    found = re.search(
        r"^\tc:RegisterEffect\((e[0-9]+)\)\n"
        r"\tif not (s|c[0-9]+)\.(\w+) and not c:IsStatus\(STATUS_COPYING_EFFECT\) then\n"
        r"(\t\t\2\.\3=\1:Clone\(\)\n)\tend\nend\s*$", script, re.M)
    if not found:
        return script
    effect, owner, field, _ = found.groups()
    marker = f"function {owner}.initial_effect(c)\n"
    prefix, sep, body = script[:found.start()].partition(marker)
    if (not sep or script.count(field) != 2 or script.count(".initial_effect(") != 1
            or any(not line.startswith("--") for line in prefix.splitlines() if line.strip())
            or any(len(re.findall(rf"\b{name}\s*\(", script)) != 1
                   for name in ("RegisterEffect", "CreateEffect", "SetDescription", "Clone"))):
        return script
    lines = [line for line in body.splitlines() if not line.startswith("\t--")]
    if not lines or lines[0] != f"\tlocal {effect}=Effect.CreateEffect(c)":
        return script
    setter = re.compile(rf"\t{effect}:Set(?:Description\(aux\.Stringid\(id,\d+\)\)"
                        rf"|(?:Category|Type|Code|Property|Range|CountLimit|Condition|Cost|Target|Operation)"
                        rf"\([\w.+,|]+\))")
    if not all(setter.fullmatch(line) for line in lines[1:]):
        return script
    return script[:found.start(4)] + script[found.end(4):]


def single_description(script, found):
    """Only use a single registration when the whole script agrees.
    A clone can change its description. A later operation or a shared
    procedure can register a second activation with a different name."""
    if len(found) != 1:
        return {}
    number, effect = next(iter(found.items()))
    if effect["Description"] and effect["string"] is None:
        return {}
    if re.search(r"\b(?:aux|Auxiliary)\.Enable\w+\(|:Clone\(", registration_source(script)):
        return {}
    declarations = re.findall(r":SetDescription\(([^\n]+)\)", script)
    if any(x != effect["Description"] for x in declarations):
        return {}
    if len(re.findall(r":SetType\([^\n)]*(?:IGNITION|QUICK|TRIGGER|ACTIVATE|FLIP)", script)) != 1:
        return {}
    return {number: effect["string"]}


def fusion_default(procedure):
    """Read the shared Lua description only from the returned effect."""
    clean = re.sub(r"--\[(=*)\[.*?\]\1\]|--[^\n]*", "", procedure, flags=re.S)
    create = re.findall(r"^function FusionSpell\.CreateSummonEffect\(c,opts\)\s*\n(.*?)^end\b", clean, re.M | re.S)
    if len(create) != 1:
        return None
    body, = create
    match = re.search(r"(\w+):SetDescription\(\s*(\d+)\s*\)\s+return\s+\1\s*$", body)
    if (not match or body.count("SetDescription") != 1
            or not re.search(rf"\blocal\s+{match[1]}\s*=\s*Effect\.CreateEffect\(c\)", body)
            or not re.search(rf"\b{match[1]}:SetType\(EFFECT_TYPE_ACTIVATE\)", body)):
        return None
    register = re.findall(r"^function FusionSpell\.RegisterSummonEffect\(c,opts\)\s*\n(.*?)^end\b", clean, re.M | re.S)
    if len(register) != 1 or not re.fullmatch(
            r"\s*local\s+(\w+)\s*=\s*FusionSpell\.CreateSummonEffect\(c,opts\)\s+"
            r"Card\.RegisterEffect\(c,\s*\1\)\s+return\s+\1\s*", register[0]):
        return None
    return int(match[2])


def system_descriptions(script, desc, helpers, fusion=None):
    """The helper, the printed trigger and the Lua number must all agree."""
    out = {}
    if fusion and "FusionSpell." in script and not re.search(r"\[=*\[|\blocal\s+FusionSpell\b|\bFusionSpell\s*=",script):
        # A card-specific description set after construction takes priority.
        # Require one unambiguous printed summon and one active registration.
        created_here = effects(script)
        choices = sorted({x["root"] for x in created_here if x.get("fusion_helper") and ACTIVATABLE.search(x["Type"])})
        lines = [n for _, group in printed(desc) for n, text in group if "融合召唤" in text]
        if (len(choices) == len(lines) == 1 and not created_here[choices[0]]["Description"]
                and strings(script,desc)[3].get(lines[0]) == choices[0]):
            out[lines[0]] = fusion
    for call, procedure, meaning in (
        ("EnableBESRemove", "EnableBESRemove", r"伤害步骤(?:结束|终了).*指示物"),
        ("EnableSpiritReturn", "SpiritReturnReg", r"结束阶段.*回到(?:持有者)?手卡"),
    ):
        if not re.search(rf"\b(?:aux|Auxiliary)\.{call}\(", script):
            continue
        candidates = [n for _, rows in printed(desc) for n, text in rows if re.search(meaning, text)]
        values = set(re.findall(r":SetDescription\(\s*(\d+)\s*\)", helpers[procedure]))
        if len(candidates) == len(values) == 1:
            out[candidates[0]] = int(values.pop())
    return out


def contextual_descriptions(code, script, desc, helpers):
    """Two registrations can share a single printed number. Keep both
    wire descriptions and the public event that tells them apart."""
    out = {}
    if re.search(r"\b(?:aux|Auxiliary)\.EnableUnionAttribute\(", script):
        literal = {e["Range"]: int(e["Description"]) for e in created(helpers["EnableUnionAttribute"])
                   if "TYPE_IGNITION" in e["Type"] and e["Description"].isdigit()}
        choices = [n for _, group in printed(desc) for n, text in group
                   if text.count("●") == 2 and "装备" in text and "特殊召唤" in text]
        if len(choices) == 1 and set(literal) == {"LOCATION_MZONE", "LOCATION_SZONE"}:
            out[choices[0]] = {"zone": [literal["LOCATION_MZONE"], literal["LOCATION_SZONE"]]}
    # A mandatory summon trigger and its clone use distinct descriptions.
    # The custom event excludes the source and checks the opposing player.
    if "EVENT_CUSTOM" in script and "EVENT_SPSUMMON_SUCCESS" in script:
        acts = [e for e in effects(script) if ACTIVATABLE.search(e["Type"])]
        use = re.search(r"eg:IsExists\(\w+\.(\w+),1,nil,1-tp\)", script)
        condition = functions(script).get(use[1], "") if use else ""
        check = re.search(r"return c:IsFaceup\(\) and c:IsLevelAbove\((\d+)\) and c:IsControler\(tp\)", condition)
        if (len(acts) == 2 and "TRIGGER_F" in acts[0]["Type"] and acts[1]["clone"]
                and acts[0]["Code"] == "EVENT_SPSUMMON_SUCCESS"
                and acts[1]["Code"] == "EVENT_CUSTOM+" + str(code)
                and all(e["string"] is not None and 0 <= e["string"] < 16 for e in acts)
                and "not eg:IsContains(e:GetHandler())" in script
                and check
                and f"Duel.RaiseSingleEvent(e:GetHandler(),EVENT_CUSTOM+{code}," in script):
            out[11] = {"summon": [code * 16 + e["string"] for e in acts], "opposing_face_up_level": int(check[1])}
    return out


def choices(script, text, names):
    """{line of the choice: string} of a card with one such choice."""
    blocks = [b for b in (re.findall("●([^●\n]*)", t) for _, rows in printed(text) for _, t in rows) if b]
    if not blocks and not any(rows for _, rows in printed(text)):
        blocks = [re.findall("●([^●\n]*)", text)]
    if len(blocks) != 1 or not 1 < len(blocks[0]) <= 4:
        return {}
    (lines,) = blocks
    groups = {tuple(sorted(s)) for s in strings(script, text)[2] if len(s) > 1 and None not in s}
    for body in re.split(r"\nfunction ", script)[1:]:
        said = {k for call in asked_for(body) for k in call}
        if re.search(r"Select(?:From)?Options?\(", body):
            said.update(map(int, re.findall(r"\w+\[\w+\]\s*=\s*aux\.Stringid\(\s*\w+\s*,\s*(\d+)\)", body)))
        if len(said) > 1:
            groups.add(tuple(sorted(said)))
    groups = {g for g in groups if len(g) == len(lines)}
    if len(groups) != 1:
        return {}
    (group,) = groups
    like = [[len(set(line) & set(names[k])) / max(1, len(set(names[k]))) for k in group] for line in lines]
    score = {at: sum(like[i][j] for i, j in enumerate(at)) for at in itertools.permutations(range(len(lines)))}
    order = tuple(range(len(lines)))
    return dict(enumerate(group)) if all(score[order] > s for at, s in score.items() if at != order) else {}


def branched(script, text, lines):
    """Whether the lines of a choice are the card's activations, each registered with its own string."""
    acts = {tuple(sorted(s)) for s in strings(script, text)[2] if len(s) > 1 and None not in s}
    return tuple(sorted(lines.values())) in acts


def times(x, known):
    """When the effect could be activated, by its event and its condition (the times of "unnamed")."""
    if "IGNITION" in x["Type"]:
        return 1
    at = ALWAYS if "FREE_CHAIN" in x["Code"] else 8 | 32 if "CHAINING" in x["Code"] else 0 if "DAMAGE" in x["Code"] else 4 | 8 | 16 | 32
    condition = known.get(x["Condition"].strip().split(".")[-1], x["Condition"])
    return at & (16 | 32) if OTHERS.search(condition) else at & (1 | 2 | 4 | 8) if OWN.search(condition) else at


def places(script, lines=False):
    """The card's own effects that a player activates, by place: the string of each, or its number in the script, with its
    times. Its activations are one, but for a branch card's (lines)."""
    found, known = collections.defaultdict(lambda: collections.defaultdict(int)), functions(script)
    free, answers = set(), []
    for x in effects(script):
        if x["Description"].strip() == "1160":
            continue  # its placement in the Pendulum Zone, a command of its own
        name = x["root"] if x["string"] is None else f"string {x['string']}"
        if "TYPE_ACTIVATE" in x["Type"]:
            for zone in (1, 2):
                found[zone][name if lines else "the card"] = ALWAYS
        elif re.search("IGNITION|QUICK", x["Type"]) and "XMATERIAL" not in x["Type"]:
            for zone, words in WHERE.items():
                if re.search(words, x["Range"]):
                    found[zone][name] |= times(x, known)
                    if "FREE_CHAIN" in x["Code"] and "DAMAGE_STEP" in x["Property"]:
                        free.add(zone)
                    elif "CHAINING" in x["Code"]:
                        answers.append((zone, name))
    # Beside a quick effect for the Damage Step too, Master Duel counts one that answers a link at every time: so in all of
    # the 116 commands of two such cards that were met.
    for zone, name in answers:
        if zone in free:
            found[zone][name] = ALWAYS
    return found


def unnamed(script, lines=()):
    """{place: times} where the card has several of them; or one of the lines (their strings) of a branch card's effect, of
    which Master Duel's command gives the effect's number alone."""
    own, out = {f"string {k}" for k in lines}, {}
    for zone, names in sorted(places(script, bool(lines)).items()):
        met = [[name for name, at in names.items() if at >> t & 1] for t in range(6)]
        if at := sum(1 << t for t, found in enumerate(met) if len(found) > 1 or own & {*found}):
            out[zone] = at
    return out


def alone(script):
    """{zone: string} of the one effect it has on the field, face-up."""
    found = {zone: names for zone, names in places(script).items() if zone in (3, 4) and len(names) == 1}
    return {zone: int(x.split()[1]) for zone, (x,) in sorted(found.items()) if isinstance(x, str)}


def granted(script):
    """The string of the one effect the card gives another card to activate, or without such a one of the one that it gives
    as a trigger. None where there is none or several."""
    for kinds in ("IGNITION|QUICK", "TRIGGER"):
        found = [x for x in effects(script) if "XMATERIAL" in x["Type"] and re.search(kinds, x["Type"])]
        found += [x["gives"] for x in effects(script) if x["gives"] and re.search(kinds, x["gives"]["Type"])]
        if names := {x["string"] for x in found}:
            return names.pop() if len(names) == 1 else None
    return None


def unlabelled_equip(utility):
    """Verify the activation registered by the utility library, not a namesake."""
    if re.search(r"\[=*\[", utility) or utility.count("AddEquipSpellEffect") != 1:
        return False
    start = re.search(r"^function Auxiliary\.AddEquipSpellEffect\(c,", utility, re.M)
    if not start:
        return False
    source = functions(utility[start.start():]).get("AddEquipSpellEffect", "")
    activation = [x for x in created(source) if "TYPE_ACTIVATE" in x["Type"]]
    names = re.findall(r"\b(\w+):SetType\(\s*EFFECT_TYPE_ACTIVATE\s*\)", source)
    return bool(len(activation) == len(names) == 1 and "CATEGORY_EQUIP" in activation[0]["Category"]
                and not activation[0]["Description"] and ":SetDescription" not in source
                and re.search(rf"\blocal\s+{names[0]}\s*=\s*Effect\.CreateEffect\(c\)", source)
                and re.search(rf"\bc:RegisterEffect\(\s*{names[0]}\s*\)", source))


def plain(script, equip=False):
    """Do not borrow the only numbered description for an unlabelled activation."""
    acts = [x for x in effects(script) if ACTIVATABLE.search(x["Type"])]
    own = [x for x in acts if "TYPE_ACTIVATE" in x["Type"]]
    if own:
        return (not any(x[k] for x in own for k in ("Description", "Category", "Cost", "Target", "Operation"))
                and any(re.search("LOCATION_[SFP]ZONE", x["Range"]) for x in acts))
    if (not equip or script.count("AddEquipSpellEffect") != 1 or re.search(r"\[=*\[", script)
            or not any(x["Description"] for x in acts)):
        return False
    # Match from the start so that an assignment split across lines, a
    # local alias or a later modification cannot masquerade as a bare call.
    code = re.sub(r"--[^\n]*", "", script).lstrip("\ufeff \t\r\n")
    return bool(re.match(
        r"(?:local s,id,o=GetID\(\)\s+)?function (?:s|c\d+)\.initial_effect\(c\)\s+"
        r"(?:aux\.AddCodeList\(c(?:,\d+)+\)\s+)?"
        r"(?:aux|Auxiliary)\.AddEquipSpellEffect\(c(?:,\s*[\w.]+){4}\)[ \t]*\r?\n"
        r"(?!\s*[:.\[(])", code))


def lined(script):
    """The string of the one effect that asks for a line of it as it is activated, None where there is none or several."""
    known, asks = functions(script), re.compile(r"Select(?:From)?Options?\(")

    def asked(name, path=()):
        calls = re.findall(r"\b(?:s|c\d+)\.(\w+)", known.get(name, ""))
        return bool(asks.search(known.get(name, ""))) or any(asked(x, (*path, name)) for x in calls if x in known and x not in (*path, name))

    found = {x["string"] for x in effects(script) if ACTIVATABLE.search(x["Type"])
             and any(asked(m[1]) for k in ("Cost", "Target") if (m := re.match(r"\s*(?:s|c\d+)\.(\w+)", x[k])))}
    return found.pop() if len(found) == 1 else None


def applied(script):
    signs = (96, r"SelectEffectYesNo\((?:[^()\n]|\([^()\n]*\))*,\s*96\s*\)"), (218, "EFFECT_LPCOST_REPLACE"), (219, "EFFECT_OVERLAY_REMOVE_REPLACE"), (220, "EFFECT_RCOUNTER_REPLACE")
    return next((text for text, sign in signs if re.search(sign, script)), None)


def applying(script, helpers, hints):
    """The hints of the choices of cards of the card's effects that are not activated and ask whether to be used, in the
    script's order: those of the function that asks and of the effect's functions after it. [] for a card without such a
    choice."""
    own = functions(script)
    known, out = {**helpers, **own}, []
    made = effects(script) + [x for name, body in own.items() if name != "initial_effect" for x in created(body)]
    for x in made:
        if ACTIVATABLE.search(x["Type"]) or "SPSUMMON_PROC" in x["Code"]:
            continue
        names = [m[1] for field in ("Condition", "Cost", "Target", "Operation")
                 if (m := re.match(r"\s*(?:s|c\d+|aux|Auxiliary)\.(\w+)", x[field])) and m[1] in own]
        asks = next((i for i, name in enumerate(names) if re.search(r"Select(?:Effect)?YesNo\(", own[name])), None)
        if asks is None:
            continue
        found = [hint for name in names[asks:] for hint in asked(own[name], known, hints)[0]]
        if found and found != out[-len(found):]:  # a clone has the same functions
            out += found
    return out


def ways(script):
    """{question: [what yes stands for, what no does]} of its choices between two options with a system string each."""
    found = collections.defaultdict(set)
    for listed, call in re.findall(r"Select(From)?Options?\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)", script):
        said = re.findall(r",\s*(1\d{3})\s*(?:,[^{},]*)?\}", call) if listed else re.findall(r",\s*(1\d{3})\b", call)
        if len(said) == 2 == (call.count("{") if listed else call.count(",")):
            for yes, no in (said, said[::-1]):
                for text, option in WORDS.items():
                    if option == int(yes):
                        found[text].add((int(yes), int(no)))
    return {text: list(pair) for text, (pair, *more) in sorted(found.items()) if not more}


def asked_for(script):
    """The card's own strings of each call that has the player choose an option."""
    for call in re.findall(r"Select(?:From)?Options?\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)", script):
        yield [int(k) for k in re.findall(r"Stringid\(\s*\w+\s*,\s*(\d+)\)", call)]


def two(said, names, words, but=None):
    """[the string that says the one, the string that says the other], where a choice is between these two alone, else None."""
    pair = [[k for k in said if k < len(names) and re.search(word, names[k]) and not (but and re.search(but, names[k]))] for word in words]
    return [k for (k,) in pair] if len(said) == 2 and all(len(x) == 1 for x in pair) else None


def levels(script, names):
    """[the string to raise a Level, the one to lower it] of the script's only choice, None for any other."""
    return two({k for said in asked_for(script) for k in said}, names, ("上升", "下降"), "攻击|守备|刻度")


def ends(script, names):
    """[the string for the top of a deck, the one for its bottom] of a choice between the two, None without one."""
    found = {tuple(pair) for said in asked_for(script) if (pair := two({*said}, names, ("卡组.*上", "卡组.*下")))}
    return [*found.pop()] if len(found) == 1 else None


def told(code, script, lines):
    """Those of a card's options that the other player is told of by both clients."""
    return sorted(set(lines)) if ASKS.search(script) and not QUIET.search(script) and code not in TWICE else []


def procedure(script):
    """The string of the one way it gives to Normal Summon a monster otherwise, None where there is none or several."""
    names = {x["string"] for x in effects(script) if re.search(r"EFFECT_(?:LIMIT_)?SUMMON_PROC", x["Code"])}
    return names.pop() if len(names) == 1 else None


def reached(script, call):
    """Whether the operation of an effect a player activates comes to such a call, by itself or by the functions it calls.
    A function it only names, as the operation of an effect it creates, is not called by it; the effect it creates is one
    of the card's as well, where a player activates that (38643567's, once it is equipped)."""
    known = functions(script)

    def calls(name, path=()):
        body = known.get(name, "")
        return bool(call.search(body)) or any(
            calls(x, (*path, name)) for x in set(re.findall(r"\b(?:s|c\d+)\.(\w+)\(", body)) - {name, *path})

    later = (x for name, body in known.items() if name != "initial_effect" for x in created(body))
    found = ((re.match(r"\s*(?:s|c\d+)\.(\w+)", x["Operation"]), x["Type"]) for x in (*effects(script), *later))
    return any(m and ACTIVATABLE.search(kind) and calls(m[1]) for m, kind in found)


def summoning(script):
    """How the operation of one of its effects ends in a summon by the rules: 1 a Normal Summon or Set, 2 one from the extra
    deck with its materials, 3 both, 0 none. The core performs those once the operation is over, and by then the link has
    resolved. 4, 8 and 16 more where the operation has the seat choose the materials of a Synchro, an Xyz or a Link Summon
    (c30581601.lua, c91025875.lua): the link still resolves then."""
    kinds = sum(bit for bit, call in zip((1, 2), SUMMONING) if reached(script, call))
    for body in functions(script).values() if kinds & 2 else ():
        for call in re.finditer(r"Duel\.(SynchroSummon|XyzSummon|LinkSummon)\(", body):
            (place, bit), before = GIVEN[call[1]], body[:call.start()]
            given = [re.match(r"\w*", x)[0] for x in (*arguments(body, call.end() - 1), *[""] * place)]
            monster, cards = (max((m.end() for m in re.finditer(r"\b%s=" % given[k], before)), default=0) for k in (1, place))
            if monster < cards and re.match(r".*:Select(?:SubGroup)?\(", before[cards:]):  # not cards chosen before the monster is
                kinds |= bit
    return kinds


def arguments(text, at):
    """The arguments of the call whose opening bracket is at that place."""
    depth, start, found = 0, at + 1, []
    for k in range(at, len(text)):
        if text[k] in "({":
            depth += 1
        elif text[k] in ")}":
            depth -= 1
            if not depth:
                return [*found, text[start:k].strip()]
        elif text[k] == "," and depth == 1:
            found.append(text[start:k].strip())
            start = k + 1
    return found


def materials(script):
    """The fewest materials of a Fusion Monster whose procedure takes a varying number of them by one condition, None for
    any other card and where the script does not give the two numbers outright."""
    for m in re.finditer(r"\b(?:aux|Auxiliary)\.(AddFusionProc\w+)\(", script):
        if m[1] in VARYING:
            at = VARYING[m[1]]
            given = arguments(script, m.end() - 1)
            if len(given) > at + 1 and given[at].isdigit() and given[at + 1].isdigit() and int(given[at]) < int(given[at + 1]):
                return int(given[at])
    return None


def negating(script):
    """Whether one of its effects negates an activation or the effect of a link as it resolves itself."""
    return reached(script, NEGATING)


def instead(script, types):
    """What a cost of the card takes where another card lets it be paid from the deck: that card, the set and the types of
    the deck's cards that pay it, the types of the hand's cards that do, and the code of the effect by which a face-up card
    of the Spell & Trap Zones may go in their place. None for a card without such a cost."""
    deck, hand, field = FROM_DECK.search(script), FROM_HAND.search(script), FROM_FIELD.search(script)
    if not (deck and hand and field) or f"Duel.IsPlayerAffectedByEffect(tp,{deck[1]})" not in script:
        return None
    kinds = lambda names: sum(types[name] for name in names.split("+"))
    return int(deck[1]), int(deck[2], 0), kinds(deck[3]), kinds(hand[1]), int(field[1])


def member(value, group):
    """Whether a card with these set codes (cards.cdb: four of 16 bits) is of the set, as Card.IsSetCard has it."""
    return any(s & 0xfff == group & 0xfff and s & group == group for s in (value >> k & 0xffff for k in (0, 16, 32, 48)))


def functions(script):
    """{name: body} of a script's functions, the table they belong to left out."""
    at = sorted((m.start(), m[1] or m[2]) for m in re.finditer(r"^(?:(?:local )?function ([\w.]+)\(|([\w.]+)\s*=\s*function\()", script, re.M))
    out = {}
    for (start, name), (stop, _) in zip(at, at[1:] + [(len(script), "")]):
        body = script[start:stop].partition("\n")[2]
        end = re.search("^end", body, re.M)
        out[name.split(".")[-1]] = re.sub("--[^\n]*", "", body[: end.start()] if end else body)
    return out


def asked(body, known, hints, path=(), holds=lambda place, condition: None):
    """The hints of the choices in a function's body and of the functions it calls, and the one given for a choice to come.
    Branches with the same choices count once: one of them is taken. One that is not taken by what holds() says does not count."""
    found, hint, blocks = [], 0, []
    for m in CHOICE.finditer(body):
        said, choice, call, word = m.groups()
        condition = holds(m.start(), re.split(r"\bthen\b", body[m.end():], maxsplit=1)[0]) if word in ("if", "elseif") else None
        if word in ("do", "function", "repeat"):
            blocks.append(None)
        elif word == "if":
            blocks.append((found, hint, [], [condition]))
            found = []
        elif word and blocks:
            block = blocks[-1]
            if block and (block[3][-1] is False or True in block[3][:-1]):  # the branch that ends here is not taken
                found = []
            if word in ("end", "until"):
                blocks.pop()
                if block:
                    ways = [x for x in (*block[2], found) if x]
                    found = block[0] + [x for i, way in enumerate(ways) if way not in ways[:i] for x in way]
            elif block:
                block[2].append(found)
                block[3].append(condition)
                found, hint = [], block[1]
        elif said:
            text = re.fullmatch(r"\s*aux\.Stringid\(\s*(\w+)\s*,\s*(\d+)\s*\)\s*", said)
            if text:
                hint = 16 * (int(text[1]) if text[1].isdigit() else hints.get(text[1], 0)) + int(text[2])
            else:
                hint = hints.get(said.strip(), int(said) if said.strip().isdigit() else 0)
        elif choice == "DiscardHand":
            found.append(501 if "REASON_DISCARD" in body[m.end():].partition("\n")[0] else 504)
        elif choice:
            found.append(CORE.get(choice, hint))
        elif call in ("SelectTargetFromFieldFirst", "SelectCardFromFieldFirst"):  # asked on the field first: the same choice
            found.append(hint)
            hint = 0
        elif call in known and call not in path and len(path) < 5:
            inner, left = asked(known[call], known, hints, (*path, call))
            if inner and hint and not inner[0]:
                inner[0] = hint
            found += inner
            hint = left or (0 if inner else hint)
        if choice:
            hint = 0
    for block in reversed(blocks):
        found = block[0] + found if block else found
    return found, hint


def apart(script, hints):
    """The hints with which a function of the script asks for one card and, as its next choice of cards, for one card again
    (with that hint or another), and with which the script asks for no other number of cards anywhere."""
    twice, more, known = set(), set(), functions(script)
    for body in known.values():
        hint, before = 0, None
        for m in CHOICE.finditer(body):
            said, choice, call, word = m.groups()
            if word or call in known:  # another way through the function, or a function of the script's that may ask too
                before = None
                continue
            if said:
                text = re.fullmatch(r"\s*aux\.Stringid\(\s*(\w+)\s*,\s*(\d+)\s*\)\s*", said)
                if text:
                    hint = 16 * (int(text[1]) if text[1].isdigit() else hints.get(text[1], 0)) + int(text[2])
                else:
                    hint = hints.get(said.strip(), int(said) if said.strip().isdigit() else 0)
                continue
            name = choice or (call if call in BOUNDS else None)
            if name is None:
                continue
            given = hint
            if name == "DiscardHand":
                given = 501 if "REASON_DISCARD" in body[m.end():].partition("\n")[0] else 504
            elif name in CORE:
                given = CORE[name]
            at = BOUNDS.get(name)
            one = at is not None and arguments(body, m.end() - 1)[at:at + 2] == ["1", "1"]
            if not one:
                more.add(given)
            elif before is not None:
                twice.add(before)
            before, hint = given if one else None, 0
    return sorted(twice - more)


# "if g:GetCount()>2 then Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOFIELD) g=g:Select(tp,2,2,nil) end"
ENTIRE = re.compile(r"if\s+(?:\w+:GetCount\(\)|#\w+)\s*>\s*(\d+)\s+then\s*\n\s*Duel\.Hint\(HINT_SELECTMSG\s*,[^,]+,\s*(\w+)\s*\)\s*\n"
                    r"\s*(?:local\s+)?\w+\s*=\s*\w+:Select\(\s*\w+\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*nil\s*\)\s*\n\s*end\b")


def entire(script, hints):
    """{hint: number}: the hints with which a function asks for that number of a group's cards only where the group has
    more, as its first choice of cards, and then puts cards on the field. Not a hint the script gives anywhere else: a
    choice of one card with it would read as the question which of the group's cards comes next."""
    out, known = {}, functions(script)
    for body in known.values():
        for m in ENTIRE.finditer(body):
            more, name, low, high = m.groups()
            first = not any(choice or call in known or call in BOUNDS for _, choice, call, _ in CHOICE.findall(body[:m.start()]))
            once = len(re.findall(r"HINT_SELECTMSG\s*,[^,]+,\s*%s\s*\)" % name, script)) == 1
            if more == low == high and int(more) > 1 and hints.get(name) and first and once and re.search(r"Duel\.(MoveToField|SpecialSummon)\w*\(", body[m.end():]):
                out[hints[name]] = int(more)
    return out


def runs(body):
    """Where a function has the target or the operation of another effect done in place of its own, None for one that has not:
    "local op=te:GetOperation() if op then op(e,tp,...) end", but for a target that is only asked whether it can be (0 for chk). A
    Fusion Summon's own handler of it (EFFECT_CHAIN_MATERIAL) is called with other arguments."""
    calls = (re.search(rf"\b{name}\(e,tp,(?!(?:\w+,){{6}}0\b)", body) for name in re.findall(r"(\w+)\s*=\s*\w+:Get(?:Target|Operation)\(\)", body))
    return min((m.start() for m in calls if m), default=None)


# A function that has the player choose between options, and those of a list of what is possible, with a list of numbers beside it.
QUESTION = re.compile(r"(\w+)\s*=\s*(Duel\.SelectOption|aux\.SelectFromOptions)\(")
OFFERED = re.compile(r"ops\[\w+\]\s*=\s*aux\.Stringid\(\s*\w+\s*,\s*(\d+)\s*\)\s*opval\[[\w-]+\]\s*=\s*(\d+)")
OPTION = re.compile(r"aux\.Stringid\(\s*\w+\s*,\s*(\d+)\s*\)\s*(?:,\s*(\d+)\s*)?\}?$")


def values(body):
    """{string: number}: what a function goes on with for each option of the card's own texts it has the player choose between.
    aux.SelectFromOptions gives an option's third field or its place from 1 on, Duel.SelectOption its place from 0 on, to which
    the script may add. {} for no such question, and where an option has two numbers or two options have one."""
    out = [(int(k), int(v)) for k, v in OFFERED.findall(body)] if ASKS.search(body) else []
    for m in QUESTION.finditer(body) if not out else ():
        added = re.search(r"\)\s*\+\s*(\d+)\s*$", body[m.start():].partition("\n")[0])
        for place, option in enumerate(arguments(body, m.end() - 1)[1:]):
            if text := OPTION.search(option):
                out.append((int(text[1]), place + int(added[1] if added else 0) if m[2] == "Duel.SelectOption" else int(text[2] or place + 1)))
    pairs = {*out}
    return dict(pairs) if len(pairs) == len({k for k, _ in pairs}) == len({v for _, v in pairs}) else {}


def chosen(body, asking, value):
    """Whether a condition in a function of an effect holds once the player chose the option for which its function asking goes on
    with that number: holds(place, condition), None for one that is about something else."""
    offered = OFFERED.search(asking)
    names = [r"opval\[[^\]]+\]", *re.findall(r"(\w+)\s*=\s*opval\[", asking)] if offered else [QUESTION.search(asking)[1]]
    kept = re.search(r"SetLabel\(\s*(?:%s)\s*\)" % "|".join(names), asking)
    if body is not asking:
        names = [r"e:GetLabel\(\)", *re.findall(r"(\w+)\s*=\s*e:GetLabel\(\)", body)] if kept else []
    number = re.compile(r"\s*(?:%s)\s*([=~]=)\s*(\d+)\s*" % "|".join(names))

    def holds(place, condition):
        if not names or body is asking and place < ASKS.search(asking).start():
            return None
        said = [(m := number.fullmatch(x)) and (int(m[2]) == value) == (m[1] == "==") for x in condition.split(" or ")]
        return True if True in said else None if None in said else False
    return holds


def purposes(script, helpers, hints, numbers={}):
    """{string or "-": [its cost's and target's hints, its operation's], "S": those of the card's own Special Summon}, {} for
    a card with none. Of several effects with one string, or with none, "#12" has those of the one with that number (numbers:
    its place in effects()), and "string:option" or "#12:option" those of an effect once the player chose that option (a string),
    each where that is not all. hints has the script's names of them, and the card's code as "id"."""
    own_functions, out, own, made = functions(script), {}, [], effects(script)
    known = {**helpers, **own_functions}

    def bodies(x, *fields):
        names = (re.match(r"\s*(?:s|c\d+|aux|Auxiliary)\.(\w+)", x[k]) for k in fields)
        return [known[m[1]] for m in names if m and m[1] in known]

    def of(x, *fields, option=None):
        found = []
        if x.get("fusion_helper") and "Operation" in fields and not x["Operation"]:
            operation = helpers.get("GetSummonOperation", "")
            select = re.search(r"Duel\.Hint\(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON\)\s+"
                               r"\w+\s*=\s*\w+:Select\(tp,1,1,nil\)", operation)
            if (select and "HINTMSG_SPSUMMON" in hints
                    and "Duel.SelectFusionMaterial(" in operation[select.end():]):
                return [hints["HINTMSG_SPSUMMON"], CORE["SelectFusionMaterial"]]
        for body in bodies(x, *fields):
            at = runs(body)
            found += asked(body[:at], known, hints, **(dict(holds=chosen(body, *option)) if option else {}))[0]
            if at is not None:
                return found and [*found, LENT]
        return found

    def put(key, x, stages):
        for old, new in zip(out.setdefault(key, [[], []]), stages):
            if new != old[-len(new):]:
                old += new
        for asking in bodies(x, "Cost", "Target", "Operation"):
            for k, number in sorted(values(asking).items()):
                taken = [of(x, "Cost", "Target", option=(asking, number)), of(x, "Operation", option=(asking, number))]
                if taken != stages:
                    out.setdefault(f"{key}:{k}", taken)

    named = lambda x: "-" if x["string"] is None else str(x["string"] & 15)
    lists = lambda x: [of(x, "Cost", "Target"), of(x, "Operation")]
    for x in made:
        if "SPSUMMON_PROC" in x["Code"]:
            own += of(x, "Target", "Operation")
        elif ACTIVATABLE.search(x["Type"]):
            put(named(x), x, lists(x))
    for n, x in sorted((n, made[k]) for n, k in numbers.items()):
        if lists(x) != out[named(x)]:
            put(f"#{n}", x, lists(x))
    for name, body in own_functions.items():  # an effect the card gets while it is in play, as one with enough materials
        for x in created(body) if name != "initial_effect" else ():
            if x["string"] is not None and ACTIVATABLE.search(x["Type"]):
                out.setdefault(str(x["string"] & 15), [of(x, "Cost", "Target"), of(x, "Operation")])
    if m := re.search(r"aux\.AddRitualProc.*?(?=CreateEffect|\nend)", script, re.S):  # the monster, then its tributes
        string = re.search(r"SetDescription\(aux\.Stringid\(\s*\w+\s*,\s*(\d+)", m[0])
        out.setdefault(string[1] if string else "-", [[], []])[1][:0] = 509, 500
    own += [hint for name, hint in SUMMONS if re.search(rf"aux\.{name}", script)]
    return {**out, **({"S": own} if own else {})} if own or any(map(any, out.values())) else {}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--seen", type=Path)
    p.add_argument("--order", type=Path)
    a = p.parse_args()

    def read(code):
        """A card's script, "" without one. Its own texts go by id there: any other number is another card's (created())."""
        path = a.project / "script" / f"c{code}.lua"
        return re.sub(rf"\bStringid\(\s*{code}\s*,", "Stringid(id,", path.read_text("utf8", "replace")) if path.exists() else ""

    with sqlite3.connect(f"file:{a.project / 'cards.cdb'}?mode=ro&immutable=1", uri=True) as db:
        constants = (a.project / "script/constant.lua").read_text("utf8")
        hints = {k: int(v) for k, v in re.findall(r"^(HINTMSG_\w+)\s*=\s*(\d+)", constants, re.M)}
        types = {k: int(v, 0) for k, v in re.findall(r"^(TYPE_\w+)\s*=\s*(0x[0-9a-fA-F]+|\d+)", constants, re.M)}
        sets = {c: (kind, value) for c, kind, value in db.execute("select id, type, setcode from datas")}
        equip = unlabelled_equip((a.project / "script/utility.lua").read_text("utf8"))
        fusion = fusion_default((a.project / "script/procedure.lua").read_text("utf8"))
        helpers = {k: v for name in ("utility", "procedure") for k, v in functions((a.project / f"script/{name}.lua").read_text("utf8")).items()}
        texts = {c: (name, desc) for c, name, desc in db.execute("select id, name, desc from texts order by id")}
        named = {c: words for c, *words in db.execute("select id, " + ", ".join(f"str{k}" for k in range(1, 17)) + " from texts")}
    order, forced, single, system, contextual = {}, {}, {}, {}, {}
    table, open_, options, branches, several, gives, own, aims, uses, applies = {}, {}, {}, [], {}, {}, {}, {}, {}, {}
    pairs, raises, stars, tops, closing, asks, negates, fewest, grouped, twice, wholes, bare, tells = {}, {}, {}, {}, {}, {}, [], {}, [], {}, {}, [], {}
    costs, holders = {}, collections.defaultdict(list)  # the costs another card lets pay from the deck; the cards with an effect of a numbered code
    for code, (name, desc) in texts.items():
        text = read(code)
        if text:
            if (string := granted(text)) is not None:
                gives[code] = string
            own[code] = alone(text)
            if string := applied(text):
                uses[code] = string
            if found := applying(text, helpers, {**hints, "id": code}):
                applies[code] = found
            if found := WAYS.get(code) or ways(text):
                pairs[code] = found
            if found := levels(text, named[code]):
                stars[code] = found
            if found := ends(text, named[code]):
                tops[code] = found
            if (string := procedure(text)) is not None:
                raises[code] = string
            if kind := summoning(text):
                closing[code] = kind
            if negating(text):
                negates.append(code)
            if plain(text, equip):
                bare.append(code)
            if GROUPED.search(text):
                grouped.append(code)
            if found := apart(text, {**hints, "id": code}):
                twice[code] = found
            if found := entire(text, hints):
                wholes[code] = found
            if found := FEWEST.get(code) or materials(text):
                fewest[code] = found
            if found := instead(text, types):
                costs[code] = found
            for number in sorted(set(re.findall(r":SetCode\((\d+)\)", text))):
                holders[int(number)].append(code)
        if text and ("●" in desc or code in BRANCHES):
            found = CHOICES.get(code) or choices(text, desc, named[code])
            if found:
                options[code] = found
                if code in BRANCHES or branched(text, desc, found):
                    branches.append(code)
        if text and (found := {**unnamed(text, options[code].values() if code in branches else ()), **UNNAMED.get(code, {})}):
            several[code] = found
        lines = () if code in branches else options.get(code, {}).values()
        if text and (found := told(code, text, [*lines, *stars.get(code, ()), *tops.get(code, ())])):
            tells[code] = found
        numbers = {}
        if text and (code in HAND or CIRCLED[0] + "：" in desc):
            found, loose, _, places = strings(text, desc)
            numbers = {n: k for n, k in places.items() if n not in HAND.get(code, {})}
            found.update(HAND.get(code, {}))
            open_[code] = loose - found.keys()
            if found:
                table[code] = dict(sorted(found.items()))
        found = numbered(text) if text else {}
        if text and (raw := system_descriptions(text, desc, helpers, fusion)):
            system[code] = raw
        if text and (raw := contextual_descriptions(code, text, desc, helpers)):
            contextual[code] = raw
        if text and code not in table and code not in options and code not in system:
            if only := single_description(text, found):
                single[code] = only
        if code not in table or open_.get(code):
            if rest := {n: k for n, k in ordered(found, code).items() if n not in table.get(code, ())}:
                order[code] = rest
        if due := sorted(n for n, x in {**found, **{n: effects(text)[k] for n, k in numbers.items()}}.items() if FORCED.search(x["Type"])):
            forced[code] = due
        if text and (found := purposes(text, helpers, {**hints, "id": code}, numbers)):
            aims[code] = {**found, **PURPOSES.get(code, {})}
    for code in options.keys() - {*branches}:
        string = lined(read(code)) if len(table.get(code, ())) > 1 else None
        if string is not None:
            asks[code] = string
    own = {code: x for code, x in own.items() if x and set(table.get(code, {}).values()) != set(x.values())}
    swaps = {}
    for code, (card, *wanted) in sorted(costs.items()):
        entry = swaps.setdefault(card, dict(by=[], wanted=wanted))
        if entry["wanted"] != wanted:
            raise ValueError(f"{card}: the costs it lets pay from the deck differ, {code}")
        entry["by"].append(code)
    for card, entry in swaps.items():
        group, kinds, held, effect = entry.pop("wanted")
        entry.update(deck=sorted(c for c, (kind, value) in sets.items() if c != card and kind & kinds and member(value, group)),
                     hand=held, field=sorted(holders[effect]))
    lines = [",\n".join(f'  "{code}": {json.dumps(x)}' for code, x in rows.items()) for rows in (table, options, aims)]
    scripts = hashlib.sha256()
    for path in sorted((a.project / "script").glob("c*.lua")):
        scripts.update(path.name.encode() + hashlib.sha256(path.read_bytes()).digest())
    source = dict(cards=hashlib.sha256((a.project / "cards.cdb").read_bytes()).hexdigest(), scripts=scripts.hexdigest())
    head = f'{{\n "schema": "mirrorforce.md.effects/21",\n "source": {json.dumps(source)},\n'
    last = (json.dumps(x) for x in (branches, sorted(EITHER), several, gives, own, dict(sorted(asks.items())), uses, applies, pairs, raises, stars, tops, closing, negates, swaps, fewest, grouped, twice, wholes, bare, tells))
    a.out.write_text(head + ' "cards": {\n%s\n },\n "options": {\n%s\n },\n "branches": %s,\n "either": %s,\n "unnamed": %s,\n "granted": %s,\n "alone": %s,\n "lined": %s,\n "applied": %s,\n "applying": %s,\n "ways": %s,\n "procedures": %s,\n "levels": %s,\n "ends": %s,\n "summoning": %s,\n "negating": %s,\n "instead": %s,\n "materials": %s,\n "groups": %s,\n "apart": %s,\n "entire": %s,\n "plain": %s,\n "told": %s,\n "purposes": {\n%s\n }\n}\n'
                     % (*lines[:2], *last, lines[2]))
    if a.order:
        a.order.write_text(json.dumps(dict(schema="duelframe.md.order/1", source=source, ordered=order, forced=forced,
                                           single=single, system=system, contextual=contextual), separators=(",", ":")) + "\n")
    print(len(table), "cards", sum(map(len, table.values())), "effects,", sum(map(bool, open_.values())), "cards with an open one,",
          len(options), "with a choice,", len(branches), "of them by activations,", len(several), "with several effects in one place,",
          len(gives), "that give one,", len(aims), "with choices of cards,", len(pairs), "between two things to do,", len(raises), "with a way to summon,", len(tops), "for the top or the bottom of a deck,",
          len(closing), "with an effect that ends in a summon,", len(asks), "with one of several effects that has lines,", len(negates), "that negate a link,",
          len(applies), "with an effect that is used and chooses cards,", len(swaps), "that let a cost be paid from the deck,", len(fewest), "Fusion Monsters of a varying number of materials,", len(grouped), "that choose a group under a condition,",
          len(twice), "that ask for one card twice in a row,", len(bare), "with a separate unlabelled activation,",
          len(tells), "with options both players hear of")
    for code, number, times in sorted(json.loads(a.seen.read_text()), key=lambda x: -x[2]) if a.seen else ():
        if number > 10 and number not in table.get(code, ()):
            acts = [(x["string"], x["Type"], x["Range"], x["Code"], x["Category"]) for x in effects(read(code)) if ACTIVATABLE.search(x["Type"])]
            print(code, texts.get(code, ("",))[0], number, times, acts, dict(x for _, r in printed(texts.get(code, ("", ""))[1]) for x in r).get(number))


if __name__ == "__main__":
    main()
