# DuelFrame for Agent Ladder SDK 1.9.2

DuelFrame lets a single Python policy use the YGOPro interface in a Master Duel test environment. A local Windows client reads one seat's observations and validates its actions. The service can run on another trusted host. Keep the first game under manual control until the app reports that it is listening.

Use a test environment you control and obtain both players' consent for a private Room. **Ranked testing requires prior authorization from Konami.** The software cannot grant or verify that authorization. Stay present and keep the game available for takeover.

## Run the model service

From the repository root in a Python 3.10+ environment, install the project. This fetches NumPy and the exact [Agent Ladder SDK 1.9.2 release](https://github.com/tommy85/ygoagent-ladder/releases/tag/sdk-v1.9.2) specified in [pyproject.toml](../pyproject.toml).

```sh
python -m pip install .
python -m unittest discover -s duelframe/tests
python -m duelframe.room --cards cards.cdb --agent examples/first_action.py --record records
```

For an offline installation, prepare a Python 3.10+ environment with `setuptools>=61`, `wheel` and `numpy>=1.23`. Older versions of setuptools may identify both packages as `UNKNOWN 0.0.0`. Verify the [SDK checksum](https://github.com/tommy85/ygoagent-ladder/releases/download/sdk-v1.9.2/Agent-Ladder-SDK-1.9.2.zip.sha256), place the SDK ZIP in the DuelFrame source directory and run these commands there.

```sh
python -m pip install --no-index --no-build-isolation --no-deps Agent-Ladder-SDK-1.9.2.zip
python -m pip install --no-index --no-build-isolation --no-deps .
```

Use your own YGOPro database. The example always returns the first available action. To use your model, replace the path with its module or Python file. Keep your usual [SDK callback](https://github.com/tommy85/ygoagent-ladder/blob/sdk-v1.9.2/ladder_sdk/README.en.md), either `choose(state)` returning an index into `state.actions`, or `open_seat(info)` returning a seat with `answer(messages)` that produces YGOPro response bytes. The default local service accepts the deck selected by the Windows client. You can omit `--deck` entirely.

The default endpoint is `http://127.0.0.1:19441`. Leave **Room key** blank for a default loopback service. A non-loopback listener requires a private key. Generate a random single-line token and store it outside the repository. Start Room with `--key-file /path/to/room.key` and enter the same value under **Settings → Room key**. A change of endpoint clears the key. A keyed server keeps the SDK worker and game endpoints separate. Use an encrypted tunnel or an HTTPS reverse proxy that forwards only the three game endpoints. Set a private key even for a reverse proxy that connects over loopback.

Check the [SDK input and output reference](https://github.com/tommy85/ygoagent-ladder/blob/sdk-v1.9.2/ladder_sdk/API.en.md) for message layouts and response examples. Run `python -m ladder_sdk check --offline --agent examples/sdk_policy.py` to verify the recorded seats.

The [inference example](../examples/sdk_policy.py) builds a list of candidate features and validates a score for each action. The [separate worker](../examples/sdk_worker.py) runs in your model environment and connects to the loopback lobby printed by the Room process.

Desktop software, SDK and MD data have independent versions. The app checks the MD version file at startup. A running duel keeps the data it started with. Restart a service after updating its tables. Use `python -m duelframe.table_update status` to check the active version without a network request.

Install the same SDK in the service, model, verification and export environments. SDK 1.9.1 can verify trace projections 3 and 4. SDK 1.9.2 also supports projection 5. A 1.9 service can omit SDK trace diagnostics from newer workers. The sample exporter applies the installed version. The Windows app connects to the Room service. If it runs on a different host, use a protected private connection or local forwarding. The test service accepts game actions and deck information and should remain inaccessible from the public internet.

## On Windows

Download `DuelFrame-x64.msi` from the [latest release](https://github.com/tommy85/DuelFrame/releases/latest). Double-click to install for your Windows account and open DuelFrame from the desktop or Start menu. For portable use, extract the Windows ZIP and run `DuelFrame.exe`. Both packages include an isolated Python runtime, deck import, mouse controls and a read-only game reader. Keep the full folder together. The application starts the reader automatically. It needs no separate Python installation, Extra Hand checkout or MCP service.

1. Select English in the app. Configure the local rule engine and the inference endpoint. Supply a compatible engine and matching card data locally. See the [build notes](windows.md).
2. Select your deck in the game. Set the mode, preferred turn order and output method in the app. Check the connection before enabling input. The app transmits your main and extra deck for the game, without requiring an equivalent server-side YDK.
3. Start listening before entering the first duel. In mouse mode, keep the game in the foreground. Returning it to the foreground resumes the same session. Press F8 to stop and take over manually. Starting to listen halfway through a duel is unsupported.
4. For a private Room, use a separate client for each seat. Engine output requires permission to use the desktop plugin and a compatible MelonLoader .NET 6 installation. A replay that contains one seat's hand and deck should be treated as private.

When using Windows Remote Desktop, stay connected until both players see the result screen. Disconnecting can suspend input, even with engine output enabled, and the game may count this as a loss for inactivity.

### Manage engine output

Selecting **Engine** checks your current installation. Open **Settings → Engine plugin** at any time. Choose the existing `masterduel.exe`, check the folder and close MD manually. Choose **Install / repair** only if authorized. **Back** leaves the game unchanged. No Steam launch options are needed. Third-party mods can affect stability and account access.

If the loader is missing, use the [official MelonLoader installer](https://github.com/LavaGang/MelonLoader.Installer/releases/latest) for that game and recheck the files. Start MD manually, then use **Test connection** to verify a real plugin reply. Check again after game updates. Unsupported versions require a compatible release. Exit MD and use **Uninstall** before removing the desktop app. See the [Windows notes](windows.md) for recovery and source builds.

## Match training and inference

When training from YGOPro recordings, start with messages already routed to one seat. On 1.9 use `public_message` for each packet. With 1.9.2, run one ordered stream per seat through `public_messages`, or retain one `SeatHistory` per seat, then construct label indices. Do this only for raw inputs. This clears the mandatory MOVE reason field and removes QUERY_REASON and QUERY_REASON_CARD while preserving card passcodes and effect identifiers. The filter assumes privacy was enforced before recording.

```sh
python -m duelframe.room.record records/GAME.jsonl.gz
python -m duelframe.room.verify client/GAME.jsonl.gz records/GAME.jsonl.gz
python -m duelframe.room.samples records/GAME.jsonl.gz --out input.json.gz --labels labels.json.gz
```

Match a client journal and a service record from the same seat. Export creates independent files for the recorded messages and action labels. Each label points to the zero-based message index of its question. Use only the prefix ending at that question for the corresponding training example. A game can include an entire final turn without an input prompt. For current recordings the final public interval and WIN must both be verified. Check `sdk_through_end` when auditing earlier recordings.

For a two-player duel recorded in Room format, you can check a detailed Windows trace alongside the two logs from the same seat.

```sh
python -m duelframe.room.verify client/GAME.jsonl.gz records/GAME.jsonl.gz --steps client/GAME.steps.jsonl
```

Check `through_end` for the shadow and `sdk_through_end` for the SDK. The `steps` totals cover frame inputs, outputs, SDK messages and replies. A `matched` receipt confirms that the client observed the expected input. An `advanced` entry means the game progressed before the client captured a receipt. One model reply can take several UI actions. Older logs may omit receipt arguments, so `payloads_checked` can be zero even when commands matched.

The local shadow follows public events while representing unseen cards by uncertain identities. Later evidence can resolve an earlier ambiguity. Client controls, prompts and animations may differ in number. A successful recording verifies that particular path and provides no guarantee for different decks, engine builds or undisclosed choices.

Game files, card databases, accounts, model weights and match recordings are excluded. See the [MIT license](../LICENSE) and [third-party notices](../THIRD_PARTY_NOTICES.md).
