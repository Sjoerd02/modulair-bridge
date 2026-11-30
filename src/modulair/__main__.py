"""Command line entry point.

python -m modulair [--env-file PATH] run         # the daemon (default)
python -m modulair [--env-file PATH] dump-all    # read all groups once as JSON
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .bridge import Bridge, dump_all
from .config import from_env, load_env_file
from .link import PumpLink


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="modulair")
    parser.add_argument("--env-file", type=Path, help="KEY=VALUE settings file")
    parser.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    parser.add_argument(
        "command", nargs="?", default="run", choices=["run", "dump-all"]
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(levelname)s %(name)s: %(message)s",  # journald adds timestamps
        stream=sys.stderr,  # stdout is reserved for dump-all JSON
    )
    env = dict(os.environ)
    if args.env_file:
        load_env_file(args.env_file, env)

    if args.command == "dump-all":
        port = env.get("SERIAL_PORT")
        if not port:
            raise SystemExit("missing required setting SERIAL_PORT")
        link = PumpLink(port)
        link.open()
        try:
            data = dump_all(link)
        finally:
            link.close()
        out = {"read_at": datetime.now(UTC).isoformat(), "groups": data}
        json.dump(out, sys.stdout, indent=1)
        print()
        return 0

    cfg = from_env(env)
    logging.getLogger(__name__).info("modulair-bridge %s, %r", __version__, cfg)

    from .mqtt import MqttPublisher

    publisher = MqttPublisher(cfg)
    link = PumpLink(cfg.serial_port, timeout=cfg.serial_timeout)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    publisher.start()
    try:
        Bridge(cfg, link, publisher).run(stop)
    finally:
        publisher.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
