"""Small, display-only descriptions of the local client's actions."""

from __future__ import annotations

from functools import lru_cache
import json
import os
from pathlib import Path
import unicodedata


def reference(frame, index):
    """A pass identifies an effect only if exactly one named source was offered."""
    choices = frame["choices"]
    row = choices[index]
    if row["api"] == "blind" or frame.get("window") == "RunList" and frame.get("subtype") == 138:
        return 0
    if row["api"] == "pass" and frame.get("window") == "WaitInput" and frame.get("subtype") in (4, 5):
        offered = {r.get("card_id", 0) for r in choices if r["api"] != "pass"}
        return next(iter(offered)) if len(offered) == 1 else 0
    return row.get("card_id", 0)


@lru_cache(maxsize=2)
def labels(lang):
    if lang not in ("en", "zh"):
        return {}
    try:
        data = json.loads(Path(__file__).with_name("names." + lang + ".json").read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return data
    except (OSError, ValueError, RecursionError):
        return {}


def clean_label(name, lang):
    """Keep punctuation used in English titles, including the middle dot."""
    if not isinstance(name, str):
        return ""
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C")).strip()[:100]
    # Normalize the language check only. Half-width kana are still
    # kana, and an isolated combining mark cannot label a log entry.
    check = unicodedata.normalize("NFKC", name)
    if not any(unicodedata.category(c)[0] in "LNPS" for c in check):
        return ""
    excluded = ("HIRAGANA", "KATAKANA", "HANGUL")
    if lang == "en":
        excluded += ("CJK ", "BOPOMOFO ", "IDEOGRAPHIC ")
    if lang in ("zh", "en") and any(c.isalpha() and unicodedata.name(c, "").startswith(excluded) for c in check):
        return ""
    return name


def display_title(mid, lang):
    data = labels(lang)
    if "schema" not in data:
        return clean_label(data.get(str(mid)), lang)  # Legacy files used MD numbers.
    names = data.get("names")
    if data["schema"] != "duelframe.display-names/1" or not isinstance(names, dict):
        return ""
    from ..cards import name_catalogue

    try:
        cards = name_catalogue()
    except (OSError, ValueError):
        return ""
    # Bind through this duel's active mapping, never through a previous MD number.
    code = cards.md.get(mid)
    if not code:
        return ""
    title = clean_label(names.get(str(code)), lang)
    if not title and code in cards.art:
        title = clean_label(names.get(str(cards.art[code])), lang)
    return title


def card_name(database, mid, lang):
    """Resolve a public identifier for display only. Chinese logs can fall back to English."""
    if type(mid) is not int or mid <= 0:
        return ""
    for language in (("zh", "en") if lang == "zh" else (lang,)):
        try:
            name = database.name_in(language, mid) if database else ""
        except Exception:
            name = ""
        title = clean_label(name, language) or display_title(mid, language)
        if title:
            return title
    return ""


def prompt(said):
    frame = said["frame"]
    return dict(seq=said["seq"], window=frame.get("window", ""), kind=frame.get("subtype", 0),
                count=len(frame["choices"]))


def decision(said, index, duration, report=None, database=None):
    """Keep only the selected row, with no candidate list or hidden identities."""
    frame = said["frame"]
    row = frame["choices"][index]
    api, args = row["api"], row.get("args", [])
    info = report if isinstance(report, dict) else {}
    details = dict(prompt(said), api=api, row=index + 1, ms=duration)
    for key in ("answers", "wait_ms"):
        if type(info.get(key)) is int and info[key] >= 0:
            details[key] = info[key]
    if api in ("command", "target") and len(args) == 4:
        details.update(mine=args[0] == frame["board"]["my_player"], zone=args[1], slot=args[2], op=args[3])
    elif api in ("phase", "dialog") and args:
        details["value"] = args[0]
    elif api == "multi":
        details["picked"] = len(args)
    if mid := reference(frame, index):
        details.update(card=mid, name=card_name(database, mid, os.getenv("DUELFRAME_LANG", "zh")))
    return details


def public_event(row, me):
    """Only actions already present in this seat's public log."""
    view, a, b, c, mid = row
    if view in ("RunSummon", "RunSpSummon", "ChainSet", "ChainRun"):
        return dict(action=view, mine=a & 1 == me, link=c, card=mid)
    if view == "BattleAttack" and c >= 0:
        return dict(action=view, mine=a & 1 == me, zone=a >> 8, target=c)
    return None


def failure_code(error):
    """One localizable reason. Exception strings stay in the local diagnostic log."""
    text = str(error)
    if type(error).__name__ == "CatalogError":
        return "tables"
    if type(error).__name__ == "AccessError":
        return "access"
    if type(error).__name__ == "DeckUnavailable":
        return "deck"
    if type(error).__name__ == "EditorChanged":
        return "editor"
    if type(error).__name__ == "ConfirmationMismatch":
        return "input"
    if "牌表与" in text or "内容不一致" in text or "a visible" in text:
        return "mismatch"
    if "开局" in text or "对局中" in text:
        return "late"
    if "opening timing" in text:
        return "timing"
    if "mouse down" in text or "mouse capture" in text:
        return "capture"
    if "event reader" in text or "client reader" in text:
        return "reader"
    if "incomplete room event" in text or "client event length" in text:
        return "event"
    if "without reporting a result" in text or "before the duel was complete" in text:
        return "result"
    if "弹窗" in text:
        return "popup"
    if "连打" in text or "匹配请求" in text:
        return "rematch"
    if "plugin" in text or "DuelFrame.Desktop.dll" in text or "engine command" in text:
        return "plugin"
    if "服务" in text or "room server" in text or "SDK" in text or isinstance(error, ConnectionRefusedError):
        return "service"
    if "engine" in text and "shadow" not in text or "duel.dll" in text:
        return "rules"
    if "shadow" in text or type(error).__name__ == "OutOfSync":
        return "shadow"
    if "missing copies" in text:
        return "missing"
    if "YDK" in text or "passcode" in text:
        return "ydk"
    if isinstance(error, TimeoutError):
        return "input"
    if isinstance(error, ConnectionError) or "game" in text:
        return "game"
    return "other"


def stop_cause(path):
    """Read only a recognized control flag. Never forward file contents."""
    try:
        with path.open("rb") as stream:
            return {b"hotkey": "hotkey", b"button": "button", b"close": "close"}.get(stream.read(8), "stopped")
    except OSError:
        return "stopped"
