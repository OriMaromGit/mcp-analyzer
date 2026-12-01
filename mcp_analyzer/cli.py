from __future__ import annotations

import argparse
import logging

from . import db, runner
from .client import ShopMcpClient


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mcp-analyzer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    ln = sub.add_parser("load-needs"); ln.add_argument("path")
    d = sub.add_parser("daily", help="one probe per active phrasing, capped at ~150/day")
    d.add_argument("--interval", type=float, default=60.0, help="seconds between calls")
    r = sub.add_parser("repeat", help="weekly noise block: each phrasing N times")
    r.add_argument("--times", type=int, default=3)
    r.add_argument("--interval", type=float, default=60.0)
    r.add_argument("--sample", type=int, default=10, help="phrasings to repeat")
    sub.add_parser("purge", help="delete raw responses older than 24h")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    conn = db.connect()
    if a.cmd == "init-db":
        db.init_db(conn)
    elif a.cmd == "load-needs":
        print(runner.load_needs(conn, a.path), "phrasings loaded")
    elif a.cmd == "daily":
        print("run", runner.run(conn, ShopMcpClient(min_interval_s=a.interval), "daily"))
    elif a.cmd == "repeat":
        ph = runner.active_phrasings(conn)[: a.sample]
        print("run", runner.run(conn, ShopMcpClient(min_interval_s=a.interval), "repeat", a.times, ph, cap=None))
    elif a.cmd == "purge":
        print(db.purge_raw(conn), "raw responses deleted")


if __name__ == "__main__":
    main()
