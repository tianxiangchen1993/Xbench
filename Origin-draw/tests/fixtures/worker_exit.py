from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Final

PROTOCOL_VERSION: Final = 1


def main() -> None:
    request_path = _request_path(sys.argv)
    print(
        json.dumps(
            {
                "version": PROTOCOL_VERSION,
                "job_id": request_path.parent.name,
                "event": "phase",
                "phase": "fixture-exit37",
                "message": "about to hard-exit",
                "artifacts": {},
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        flush=True,
    )
    os._exit(37)


def _request_path(argv: list[str]) -> Path:
    try:
        request_arg = argv[argv.index("--request") + 1]
    except (ValueError, IndexError) as error:
        raise SystemExit("--request is required") from error
    return Path(request_arg)


if __name__ == "__main__":
    main()
