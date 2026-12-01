"""Run a probe set against Shop MCP and store derived rows."""
from __future__ import annotations

import json
import logging
import random

from psycopg.types.json import Jsonb

from .db import purge_raw
from .client import Blocked, McpError, ShopMcpClient
from .derive import derive_rows

log = logging.getLogger(__name__)
DAILY_CAP = 150


def active_phrasings(conn, include_holdout: bool = True) -> list[dict]:
    sql = """SELECT p.id, p.query FROM phrasing p JOIN need n ON n.id = p.need_id
             WHERE p.active""" + ("" if include_holdout else " AND NOT n.holdout") + " ORDER BY p.id"
    return conn.execute(sql).fetchall()


def calls_today(conn) -> int:
    return conn.execute("SELECT count(*) AS c FROM probe WHERE called_at >= date_trunc('day', now())").fetchone()["c"]


def run(conn, client: ShopMcpClient, kind: str = "daily", repeats: int = 1,
        phrasings: list[dict] | None = None, cap: int | None = DAILY_CAP) -> int:
    purge_raw(conn)  # runs are started by hand for now, so purge on every run too
    phrasings = phrasings if phrasings is not None else active_phrasings(conn)
    run_id = conn.execute("INSERT INTO run(kind) VALUES (%s) RETURNING id", (kind,)).fetchone()["id"]
    order = [(p, k) for k in range(repeats) for p in phrasings]
    if kind == "daily":
        random.shuffle(order)  # spread position effects; repeats stay grouped by repeat number
    status, note = "ok", None
    try:
        for p, k in order:
            if cap is not None and calls_today(conn) >= cap:
                status, note = "ok", f"daily cap {cap} reached"
                break
            probe_one(conn, client, run_id, p, k)
    except Blocked as e:
        status, note = "blocked", str(e)
        log.error("stopped: %s", e)
    except Exception as e:  # noqa: BLE001
        status, note = "failed", repr(e)
        raise
    finally:
        conn.execute("UPDATE run SET finished_at = now(), status = %s, note = %s WHERE id = %s",
                     (status, note, run_id))
    return run_id


def probe_one(conn, client, run_id: int, phrasing: dict, repeat_no: int = 0) -> int:
    probe_id = conn.execute("INSERT INTO probe(run_id, phrasing_id, repeat_no) VALUES (%s,%s,%s) RETURNING id",
                            (run_id, phrasing["id"], repeat_no)).fetchone()["id"]
    try:
        body = client.search_catalog(phrasing["query"])
    except McpError as e:
        conn.execute("UPDATE probe SET error = %s WHERE id = %s", (str(e)[:500], probe_id))
        return probe_id
    rows = derive_rows(body, phrasing["query"])
    with conn.transaction():
        conn.execute("INSERT INTO raw_response(probe_id, body) VALUES (%s, %s)", (probe_id, Jsonb(body)))
        conn.execute("UPDATE probe SET total_count = %s, n_results = %s WHERE id = %s",
                     ((body.get("pagination") or {}).get("total_count"), len(rows), probe_id))
        for r in rows:
            conn.execute(
                """INSERT INTO result(probe_id, rank, product_id, seller_domain, usd, title_terms, desc_terms)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (probe_id, r["rank"], r["product_id"], r["seller_domain"], r["usd"], r["title_terms"], r["desc_terms"]))
            conn.execute("""INSERT INTO model_group(product_id, group_key, method) VALUES (%s, %s, 'product-id')
                            ON CONFLICT DO NOTHING""", (r["product_id"], r["product_id"]))
    return probe_id


def load_needs(conn, path: str) -> int:
    """Load needs + frozen phrasings from a JSON file: [{code,text,source,source_ref?,holdout?,phrasings:[{agent,query}]}]"""
    data = json.load(open(path))
    n = 0
    for item in data:
        nid = conn.execute(
            """INSERT INTO need(code, text, source, source_ref, holdout) VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (code) DO UPDATE SET text = EXCLUDED.text RETURNING id""",
            (item["code"], item["text"], item["source"], item.get("source_ref"), item.get("holdout", False))).fetchone()["id"]
        for ph in item.get("phrasings", []):
            conn.execute("""INSERT INTO phrasing(need_id, agent, query) VALUES (%s,%s,%s)
                            ON CONFLICT DO NOTHING""", (nid, ph["agent"], ph["query"]))
            n += 1
    return n
