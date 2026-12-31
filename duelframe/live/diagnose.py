"""Read-only desktop preflight. No input is sent to the game."""

import argparse
import hashlib
from http.client import HTTPConnection, HTTPSConnection
import json
from pathlib import Path
import struct
import sys
from contextlib import closing

from .session import Service, active_deck, load_deck, local_deck
from .. import catalog
from .events import ONLINE
from .link import Link
from ..room import SDK_VERSIONS, access
from ..shadow.engine import DLL_SHA256


def engine(root):
    if not root:
        raise ValueError("请配置规则引擎目录")
    path = root / "masterduel_Data/Plugins/x86_64/duel.dll"
    if hashlib.sha256(path.read_bytes()).hexdigest() != DLL_SHA256:
        raise ValueError("duel.dll 版本未验证")
    for name in ("#/CARD_IntID", "#/CARD_Prop", "MD/CARD_Same", "#/CARD_Genre", "#/CARD_Named", "MD/CARD_Link"):
        data = root / "sim/Data/CardData" / (name + ".bytes")
        if not data.is_file() or not data.stat().st_size:
            raise FileNotFoundError(data)


def server(url, deck_key=None, *, allow_game_deck=False, key=None):
    service = Service(url, key=key)
    address = service.address
    transport = HTTPSConnection if address.scheme == "https" else HTTPConnection
    with closing(transport(address.hostname, address.port, timeout=5)) as client:
        headers = access.headers(service._key)
        if deck_key:
            headers["X-DuelFrame-Deck"] = deck_key
        client.request("GET", "/v1/ready", headers=headers)
        response = client.getresponse()
        if response.status in (401, 403):
            raise access.AccessError("Room key rejected")
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        message = json.loads(response.read(1024))
        versions = message.get("sdks", [message.get("sdk")])
        if (message.get("service") != "duelframe.room" or versions != list(SDK_VERSIONS)
                or message.get("sdk", SDK_VERSIONS[0]) != SDK_VERSIONS[0]):
            raise ValueError("服务版本不匹配，请使用仅接入 SDK 1.9 的 DuelFrame 服务")
        if not catalog.compatible(message.get("table_id")):
            raise catalog.CatalogError("DuelFrame table versions differ")
        if not message.get("ready") and not (allow_game_deck and deck_key and message.get("game_decks") is True):
            raise ValueError("服务可达，等待 SDK 程序登记所选卡组" if deck_key else "服务可达，等待 SDK 程序登记卡组")
        return message


def game(deck=None, mode=None):
    from ..windows.reader import MasterDuelReader

    with closing(MasterDuelReader()) as reader:
        ok, why = reader.ensure_connected()
        if not ok:
            raise ConnectionError(why)
        if deck and mode in ONLINE:
            from ..windows.actuator import MasterDuelActuator

            local_deck(deck, reader, MasterDuelActuator(reader), mode, print)


def probe(stop):
    """A distinct, non-playing lease. It cannot open a game or send input."""
    from ..windows.reader import MasterDuelReader

    def check():
        if stop and stop.exists():
            raise InterruptedError()

    with closing(MasterDuelReader()) as reader:
        ok, why = reader.ensure_connected()
        if not ok:
            raise ConnectionError(why)
        with Link(reader._pid, "check", "none") as link:
            link.connect(check)


def stage(key, status):
    print(json.dumps(dict(event="check", item=key, status=status)), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--deck", type=Path)
    parser.add_argument("--selected", action="store_true", help="verify this mode's own game deck")
    parser.add_argument("--plugin-only", action="store_true")
    parser.add_argument("--server", default="http://127.0.0.1:19441")
    parser.add_argument("--room-key-file", type=Path)
    parser.add_argument("--mode", choices=(*ONLINE, "solo"), default="room")
    parser.add_argument("--output", choices=("engine", "mouse"), default="mouse")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--stop", type=Path)
    args = parser.parse_args(argv)
    key = access.read_key(args.room_key_file)
    failures = []
    if struct.calcsize("P") != 8 or sys.version_info < (3, 10):
        failures.append("请使用 64 位 Python 3.10 或更新版本")
    deck = None
    def selected():
        nonlocal deck
        names = []
        deck = active_deck(args.mode, on_name=names.append) if args.selected else load_deck(args.deck)
        if args.selected:
            from .history import History, default_path
            from ..cards import Cards
            History(default_path(), args.mode, Cards.load().md_key(deck), names[0] if names else None).report()
        else:
            game(deck, args.mode)

    checks = []
    if not args.plugin_only:
        checks.append(("game", game))
        if args.selected or args.deck:
            checks.append(("deck", selected))
        checks.append(("service", lambda: Service(args.server, deck=deck, key=key).prepare(args.server, deck)
                       if deck else server(args.server, key=key)))
        if args.mode in ONLINE or args.game:
            checks.append(("rules", lambda: engine(args.game)))
    if args.plugin_only or args.mode == "solo" or args.output == "engine":
        checks.append(("plugin", lambda: probe(args.stop)))
    for name, test in checks:
        if args.stop and args.stop.exists():
            return
        stage(name, "start")
        try:
            test()
        except Exception as e:
            failures.append(name + "  " + str(e))
            stage("tables" if isinstance(e,catalog.CatalogError) else
                  "access" if isinstance(e, access.AccessError) else name, "failed")
        else:
            stage(name, "ok")
            print("通过  " + name)
    for message in failures:
        print("待处理  " + message)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
