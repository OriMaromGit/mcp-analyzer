-- mcp-analyzer POC schema. Raw responses are purged after 24h; everything else is derived.

CREATE TABLE IF NOT EXISTS need (
    id          serial PRIMARY KEY,
    code        text UNIQUE NOT NULL,          -- e.g. "quiet-office-typing"
    text        text NOT NULL,                 -- the shopper need in plain words
    source      text NOT NULL CHECK (source IN ('human-public', 'llm-persona')),
    source_ref  text,                          -- where a human-public need came from
    holdout     boolean NOT NULL DEFAULT false,
    set_version text NOT NULL DEFAULT 'v1'
);

-- Search phrasings produced by real LLM agents for a need, then frozen.
CREATE TABLE IF NOT EXISTS phrasing (
    id        serial PRIMARY KEY,
    need_id   int NOT NULL REFERENCES need(id),
    agent     text NOT NULL,                   -- which agent rendered it
    query     text NOT NULL,
    frozen_at timestamptz NOT NULL DEFAULT now(),
    active    boolean NOT NULL DEFAULT true,
    UNIQUE (need_id, query)
);

CREATE TABLE IF NOT EXISTS run (
    id          serial PRIMARY KEY,
    kind        text NOT NULL CHECK (kind IN ('daily', 'repeat')),
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status      text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'blocked', 'failed')),
    note        text
);

CREATE TABLE IF NOT EXISTS probe (
    id           serial PRIMARY KEY,
    run_id       int NOT NULL REFERENCES run(id),
    phrasing_id  int NOT NULL REFERENCES phrasing(id),
    repeat_no    int NOT NULL DEFAULT 0,
    called_at    timestamptz NOT NULL DEFAULT now(),
    total_count  int,
    n_results    int,
    error        text
);
CREATE INDEX IF NOT EXISTS probe_run_idx ON probe(run_id);

CREATE TABLE IF NOT EXISTS raw_response (
    probe_id   int PRIMARY KEY REFERENCES probe(id) ON DELETE CASCADE,
    body       jsonb NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now()
);

-- One row per returned product position. No titles, descriptions, images or prices.
CREATE TABLE IF NOT EXISTS result (
    probe_id      int NOT NULL REFERENCES probe(id) ON DELETE CASCADE,
    rank          int NOT NULL,                -- 1-based
    product_id    text NOT NULL,               -- gid://shopify/p/...
    seller_domain text,
    usd           boolean,                     -- false when the price came back in another currency
    title_terms   text[] NOT NULL DEFAULT '{}',-- query terms present in the title
    desc_terms    text[] NOT NULL DEFAULT '{}',-- query terms present in description/features
    PRIMARY KEY (probe_id, rank)
);
CREATE INDEX IF NOT EXISTS result_product_idx ON result(product_id);

-- Count each model once: Shop product id first, then LLM brand+model, with review.
CREATE TABLE IF NOT EXISTS model_group (
    product_id text PRIMARY KEY,
    group_key  text NOT NULL,                  -- e.g. "mechlands/halo98"
    method     text NOT NULL CHECK (method IN ('product-id', 'llm', 'manual')),
    reviewed   boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS tracked (
    group_key text PRIMARY KEY,
    label     text NOT NULL                    -- "mine" or a competitor note
);

CREATE TABLE IF NOT EXISTS suggestion (
    id         serial PRIMARY KEY,
    group_key  text NOT NULL,
    need_id    int REFERENCES need(id),
    text       text NOT NULL,
    status     text NOT NULL DEFAULT 'hypothesis, untested',
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Natural experiments: a listing changed on its own; compare before/after vs. noise.
CREATE TABLE IF NOT EXISTS experiment (
    id            serial PRIMARY KEY,
    suggestion_id int REFERENCES suggestion(id),
    group_key     text NOT NULL,
    change_desc   text NOT NULL,
    changed_at    timestamptz NOT NULL,
    lift          double precision,
    noise         double precision,
    verdict       text,                        -- 'supported' | 'not supported' | 'inconclusive'
    label         text NOT NULL DEFAULT 'observational'
);
