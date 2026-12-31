"""Entry point for both regular and embedded Python on Windows."""

import sys
import json
import traceback
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root if (root / "duelframe").is_dir() else root.parents[1]))
if __name__ == "__main__":
    command = sys.argv.pop(1)
    if command == "play":
        from duelframe.live.__main__ import main
    elif command == "decks":
        from duelframe.live.decks import main
    elif command == "audit":
        from duelframe.catalog import pin_recording, CatalogError
        try:
            pin_recording(sys.argv[1])
        except CatalogError:
            print(json.dumps(dict(event="failure",code="tables")),flush=True)
            raise SystemExit(1)
        except (OSError,ValueError,IndexError,EOFError):
            # The audit itself will issue a detailed invalid-file report.
            pass
        from duelframe.shadow.audit import main
    elif command == "tables":
        from duelframe.table_update import main
    elif command == "check":
        from duelframe.live.diagnose import main
    elif command == "stats":
        from duelframe.live.history import main
    elif command == "plugin":
        from duelframe.windows.plugin import main
    else:
        raise ValueError("unknown desktop command")
    try:
        main()
    except Exception as exc:
        # The GUI saves the original diagnostics separately. Its activity
        # feed translates a single short error identifier in either language.
        traceback.print_exc()
        from duelframe.live.activity import failure_code
        print(json.dumps(dict(event="failure", code=failure_code(exc))), flush=True)
        raise SystemExit(1)
