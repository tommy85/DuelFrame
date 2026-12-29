"""Compare a local display inventory with the supported dialog policy.

From the source directory, using the .NET SDK and a local interop assembly:
    dotnet build tools/DialogInventory -c Release
    dotnet tools/DialogInventory/bin/Release/net6.0/DialogInventory.dll Assembly-CSharp.dll > dialogs.json
    python -m tools.audit_notices --inventory dialogs.json

Optionally append --logs FILE... to count past observations on this machine.
Never writes to the game, imports a plugin, or sends any data. A new controller
or changed enum requires review. Passing this audit does not exercise clicks.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from duelframe.windows.constants import DLG_TYPES
from duelframe.windows.notices import ACKNOWLEDGEMENTS, PANEL_TYPES, PROMPT_PANELS


def changes(current, expected):
    if not isinstance(current,dict):
        raise ValueError("expected a mapping")
    return sorted(k for k in current.keys() | expected.keys()
                  if k not in current or k not in expected or type(current[k]) is not type(expected[k])
                  or current[k] != expected[k])


def audit(inventory):
    if (not isinstance(inventory,dict) or set(inventory) != {"types","panels","unverified"}
            or not isinstance(inventory["unverified"],list)
            or not all(isinstance(s,str) for s in inventory["unverified"])):
        raise ValueError("invalid dialog inventory")
    errors = {
        "dialog_types": changes(inventory["types"], {name:i for i,name in enumerate(DLG_TYPES)}),
        "worker_panels": changes(inventory["panels"],PANEL_TYPES),
        "visibility": sorted(set(inventory["unverified"])),
        "unsupported_prompts": sorted(set(PROMPT_PANELS)-PANEL_TYPES.keys()),
        "acknowledgements": changes(ACKNOWLEDGEMENTS, {"Ok":"okDialog","Info":"infoDialog"}),
    }
    return dict(ok=not any(errors.values()), types=len(inventory["types"]),
                panels=len(inventory["panels"]), errors=errors)


def log_counts(paths):
    """Aggregate event tags only. Do not echo text, controls or file paths."""
    counts = Counter()
    for path in paths:
        with path.open(encoding="utf-8-sig", errors="replace") as stream:
            counts["files"] += 1
            for line in stream:
                body = line.partition(" ")[2]
                for tag in ("notice closed", "notice pending", "clicked away", "notice issued"):
                    if body.startswith(tag + " "):
                        counts[tag] += 1
                        break
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--logs", type=Path, nargs="+")
    args = parser.parse_args()
    result = audit(json.loads(args.inventory.read_text(encoding="utf-8-sig")))
    if args.logs:
        result["events"] = log_counts(args.logs)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
