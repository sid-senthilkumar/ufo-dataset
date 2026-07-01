# uap-spine

A UAP (anomaly) sighting dataset spine: a canonical schema that every source
adapter maps into, with provenance and uncertainty tracked as first-class
fields. This is Checkpoint 001 — schema, one source adapter, a local SQLite
store, and a static HTML visualization. Design rationale lives in
[`HANDOFF_CHECKPOINT_001.md`](./HANDOFF_CHECKPOINT_001.md); this README is
the state of the repo, not the design doc.

## Architecture

Every source adapter maps into one fixed spine record shape, with anything
that doesn't fit going into a JSON `extra` blob — the spine schema itself
never bends to accommodate a new source. Ingestion is append-only: identity
and provenance fields (`id`, `source`, `source_record_id`, `original_text`,
`fetched_at`) are locked at write time, records are never updated or
deduplicated at ingest, and the same real-world event reported by two
sources lands as two rows. Every fuzzy field (time, location) carries a
companion field naming how it was derived and how much to trust it, and
environmental context (weather, RF, flight, seismic) is deliberately never
written into spine records — it's an on-demand join against
`event_time + lat/lon`, out of scope for this checkpoint.

## Quickstart

```bash
make all       # schema -> fetch -> ingest -> viz -> test
```

Individual targets: `make schema`, `make fetch`, `make ingest`, `make viz`,
`make test`. Everything runs through `uv run`, so no venv activation is
needed.

To view the visualization:

```bash
python -m http.server 8000 --directory viz/out
# open http://localhost:8000
```

## Current state (Checkpoint 001)

- `spine/schema.py` — pydantic `SpineRecord` model + SQL DDL for the
  `uap_spine` table (indexes on `event_time`, `source`, `(latitude, longitude)`).
- `spine/store.py` — SQLite writer (`SpineStore`), append-only by construction.
- `adapters/hf_mirror.py` — adapter for HF dataset `cjc0013/Ufo_data_clustered`.
  `fetch_raw()` pulls the dataset via `datasets.load_dataset` and writes
  `data/raw/hf_mirror_cjc0013.jsonl`; `ingest_hf_mirror()` reads only from
  that file and writes spine records. The two are separate functions so
  ingestion is reproducible without re-hitting the network.
- `viz/build.py` + `viz/templates/index.html.j2` — static HTML with a
  Leaflet map, a source-breakdown table, a Chart.js sightings-per-year
  histogram, and one worked example showing the full provenance chain.
  Leaflet/Chart.js load from CDN; no build step.
- `tests/test_end_to_end.py` — schema-shape assertions, provenance
  non-null checks, `fetched_at` ISO8601 parsing, `id` uniqueness, and a viz
  smoke test. Runs against a temp DB seeded from
  `tests/fixtures/sample_hf_rows.jsonl` (10 hand-written rows shaped like
  the real HF mirror rows) rather than `data/spine.db`, so `make test`
  doesn't depend on `make fetch` having succeeded — see `## Encountered`
  below for why that matters in this environment.

## Open forks (deferred, not resolved here)

1. **Repo name.** Placeholder `uap-spine`; real name deferred.
2. **Source #2 — NUFORC raw.** Will stress geocoding and timezone inference.
3. **Source #3 — Blue Book.** Forces the question of whether `disposition`
   is promoted to the spine or stays in `extra`. Current lean: `extra`.
4. **AARO / DoD PDFs.** Document-centric, needs a different pipeline shape.
5. **Cross-source identity resolution.** Lives as a downstream
   `event_identity` table, never as a spine mutation.
6. **Storage engine evolution.** SQLite until it hurts.

## Encountered

- **Execution environment is x86_64, not the aarch64 DGX Spark the handoff
  doc assumed.** No impact in practice — `uv add datasets` (which pulls in
  `pyarrow`) resolved and installed cleanly, so none of the doc's aarch64
  wheel-gap fallbacks were needed.

- **`huggingface.co` is unreachable from this sandbox — network egress is
  blocked by organization policy, not a transient failure.** Confirmed via
  the environment's egress proxy status endpoint, which logs
  `connect_rejected` / `403` for `huggingface.co:443` on every attempt
  (both `huggingface_hub`'s API and a bare `curl` to `huggingface.co` and
  `datasets-server.huggingface.co` fail identically). Per the proxy's own
  guidance this is a policy denial to report, not something to route
  around, so `make fetch` was **not** forced to succeed here — it fails
  loudly with the real HTTP error, which is the correct behavior for an
  environment that genuinely cannot reach the source.
  - `adapters/hf_mirror.py` is written to the full spec (`fetch_raw()` uses
    `datasets.load_dataset("cjc0013/Ufo_data_clustered")` and writes
    `data/raw/hf_mirror_cjc0013.jsonl`; `ingest_hf_mirror()` reads only
    from that file) and should work as-is on a machine with HF access
    (e.g. the actual DGX Spark).
  - Because real fetch couldn't be executed, the **HF field names in the
    mapping table (`uid`, `t_utc`, `lat`, `lon`, `text`, `src`) are as
    specified in the handoff doc and have not been independently
    reverified against the live dataset.** Whoever picks this up on a
    machine with HF access should run `make fetch` once and diff the
    first raw row's keys against `_MAPPED_FIELDS` in `adapters/hf_mirror.py`
    before trusting `make ingest` output.
  - To still validate the schema, adapter logic, store, viz, and test
    suite end-to-end, `tests/fixtures/sample_hf_rows.jsonl` — 10
    hand-written rows shaped like the documented mirror schema — stands in
    for the real fetch in `make test`. **This is synthetic data for
    pipeline verification only, not a sample of the real dataset.** The
    manual verification commands in the handoff doc's test plan (e.g.
    `SELECT COUNT(*) ... > 100000`) have not been run against real data
    and can't be until fetch succeeds somewhere with HF access.

- `sqlite3` CLI wasn't preinstalled in this container; installed via
  `apt-get install sqlite3` for manual DDL/data verification. It's a system
  tool used only for spot-checking, not a project dependency.
