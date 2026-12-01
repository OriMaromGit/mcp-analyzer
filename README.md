# mcp-analyzer

POC that measures how keyboard products surface for US shopper needs in Shop MCP (`search_catalog`) results.
For each need it scores top-10 presence, rank, share of top-10 slots, near-miss (ranks 11 to 20) and noise. It shows listing suggestions labelled "hypothesis, untested" and judges natural experiments as observational, counting a change as supported only when lift is more than 2x noise.

Design doc: https://claude.ai/artifact/Nxua5XucWazVRWJxm65VNi

## Guardrails

These are built into the client and runner. Don't remove them.

- Anonymous calls with one honest client name. No accounts, keys or agent profile. No IP rotation or disguise.
- At least `--interval` seconds between calls, and about 150 calls a day. The weekly noise block of 3 repeats runs on top of that.
- A 429 is retried once after its `Retry-After`. A second 429, a 429 without a usable `Retry-After`, or any 401 or 403 stops the run, and the run is marked `blocked`.
- Only product data is collected. Raw responses are deleted after 24 hours (`mcp-analyzer purge`). Only derived rows are kept: product id, rank, seller domain, a USD flag, and which query terms appear in the title or description.
- Never commit data, dumps or keys to this repo.

This setup uses anonymous Shop MCP for systematic queries. That conflicts with Shopify API Terms 2.3(14), and the owner has accepted that risk for the POC.

## Run

```bash
pip install -e '.[dev]'
export DATABASE_URL=postgresql:///mcp_analyzer
mcp-analyzer init-db
mcp-analyzer load-needs needs/example.json
mcp-analyzer daily --interval 60
uvicorn mcp_analyzer.web:app          # pages: /  /grid  /query/{id}  /experiments
```

Runs are started by hand for now: `scripts/run.sh daily` (or `repeat`, `purge`). `crontab.example` uses the same script, with the probe lines commented out and only the hourly purge active. A lock stops a manual run and a cron run from overlapping.

## Tests

```bash
pytest                                                        # unit tests
TEST_DATABASE_URL=postgresql:///scratch_db pytest             # + DB/UI tests (drops the public schema!)
```

## Layout

- `mcp_analyzer/client.py`: thin HTTP MCP client (stateless protocol 2026-07-28) with pacing and stop-on-block
- `mcp_analyzer/derive.py`: turns a raw response into derived rows, keeping no text
- `mcp_analyzer/score.py`: presence, rank, share, near-miss, noise, and the experiment verdict
- `mcp_analyzer/runner.py`: runs probes, enforces the daily cap, stores rows, loads needs
- `mcp_analyzer/web.py`: the 4 server-rendered pages
- `mcp_analyzer/schema.sql`: the Postgres schema
