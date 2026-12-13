"""Fixed Kernel CLI: ``python -m orchestra.kernel {health|upgrade|downgrade}``.

Exactly one positional command and no options: no arbitrary SQL, revision, path, DSN or shell
argument is accepted. Configuration is validated (``load_config``) BEFORE any socket or database
work. Output is one JSON object on stdout; the exit code is non-zero on every failure
(orchestra.kernel.errors.EXIT_*). Messages never contain secrets or connection strings.
"""
from __future__ import annotations

import json
import os
import sys

COMMANDS = ("health", "upgrade", "downgrade")


def main(argv: list[str] | None = None, environ=None) -> int:
    from orchestra.kernel import errors
    from orchestra.kernel.bootstrap.config import load_config

    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) != 1 or args[0] not in COMMANDS:
        print(json.dumps({"status": "usage", "error": {"code": "USAGE", "message": f"exactly one of {', '.join(COMMANDS)}"}}))
        return errors.EXIT_USAGE
    cmd = args[0]
    try:
        config = load_config(os.environ if environ is None else environ)
        from orchestra.kernel.bootstrap.container import build_container
        build_container(config)  # fakes only; proves composition before any database work
        from orchestra.kernel.infrastructure import db
        if cmd == "health":
            rep = db.health(config)
            print(json.dumps({"command": cmd, **rep}, sort_keys=True))
            return errors.EXIT_OK if rep["status"] == "healthy" else errors.EXIT_DEGRADED
        rep = db.migrate(config, cmd)
        print(json.dumps({"command": cmd, "status": "ok", **rep}, sort_keys=True))
        return errors.EXIT_OK
    except errors.KernelError as exc:
        print(json.dumps({"command": cmd, "status": "error", "error": exc.as_dict()}, sort_keys=True))
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - fail closed, typed, without internals
        print(json.dumps({"command": cmd, "status": "error", "error": {"code": "INTERNAL", "message": type(exc).__name__}}))
        return errors.EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())
