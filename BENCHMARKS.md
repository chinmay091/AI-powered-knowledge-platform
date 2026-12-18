# Benchmarks

Every number below comes from a committed script in [`bench/`](bench/) and its JSON record in
[`bench/results/`](bench/results/) (commit, run time and machine are stored in each file).
Numbers are reported as measured; nothing was tuned to reach a target.

## Environment

| | |
|---|---|
| Commit | `6c927ae` (corpus load: `d68816f`; the loader is unchanged between the two) |
| Machine | AMD Ryzen 9 270, Windows 11 host, Docker Desktop 28.4.0 (WSL2 VM: 16 vCPUs, 7.4 GB RAM) |
| Software | Python 3.12.16, PostgreSQL 17.9, Qdrant 1.17.1, k6 v2.4.0, torch 2.10.0 (CPU), embedding model `all-MiniLM-L6-v2` |
| API server | gunicorn, 4 sync workers, in a container (`docker compose --profile bench`) |
| Answer cache | Not used: the retrieval path has no answer cache, and no Gemini call is made |

## Dataset

[BEIR FiQA-2018](https://github.com/beir-cellar/beir) (financial Q&A posts, public, with human relevance labels),
loaded by [`bench/load_beir.py`](bench/load_beir.py) through the app's own chunker and embedder.

| | |
|---|---|
| Documents | 57,638 |
| Chunks (= vectors in Qdrant) | 57,600 (38 documents are empty). The target was 100k; FiQA has 57,600, reported as is |
| Load time | 826 s, about 70 chunks/s (one process, batches of 1,000 documents) |
| Distinct queries | 6,648 |
| Labelled test queries | 648, with 2.63 relevant documents on average (`qrels/test.tsv`) |

## 1. Retrieval latency per stage, in-process

`python ../bench/retrieval_latency.py`: 50 warm-up queries (discarded), then 1,000 distinct queries.
Each query runs both variants, alternating which goes first. Concurrency 1, `top_k=5`. Milliseconds.

| Stage | Parallel legs (current) p50 / p95 / p99 | Sequential legs p50 / p95 / p99 |
|---|---|---|
| Query embedding | 10.8 / 13.3 / 14.8 | 8.7 / 10.7 / 12.2 |
| Qdrant vector search | 8.0 / 9.3 / 10.2 | 8.0 / 9.2 / 10.1 |
| Postgres full-text search | 5.1 / 35.7 / 190.3 | 4.8 / 32.5 / 191.1 |
| RRF fusion | 0.03 / 0.04 / 0.06 | 0.02 / 0.04 / 0.05 |
| **End to end** | **19.5 / 37.3 / 191.5** | **21.9 / 49.2 / 205.7** |

- Running the two legs in parallel cuts end-to-end p50 by 11% and p95 by 24%.
- Embedding is about 2 ms slower when it runs alongside the keyword leg (CPU contention).
- p99 is set by Postgres full-text search in both variants: queries with common terms match many rows, and all of them are ranked.

## 2. HTTP load on the retrieval endpoint (k6)

`docker compose --profile k6 run --rm -e VUS=<n> k6` runs [`bench/k6/retrieve.js`](bench/k6/retrieve.js) against
`POST /api/query/retrieve/`. Each run: 50 warm-up requests (excluded), then 1,000 distinct queries shared by
the virtual users. Latency is k6's own client-side measurement. Throughput is over the whole run (1,052 requests:
login, warm-up and measured).

| Virtual users | p50 | p95 | p99 | max | Failed | Throughput |
|---|---|---|---|---|---|---|
| 1 | 54.6 ms | 85.1 ms | 262.8 ms | 5,853.7 ms | 0% | 13.3 req/s |
| 10 | 219.1 ms | 324.4 ms | 669.8 ms | 2,841.6 ms | 0% | 40.7 req/s |
| 50 | 1,146.0 ms | 1,562.7 ms | 1,632.7 ms | 1,776.7 ms | 0% | 40.4 req/s |

- Throughput reaches its limit at about 40 req/s by 10 virtual users. During the 50-user run, Prometheus showed
  server-side retrieval at about 33 ms p50 (estimated from histogram buckets), while clients waited 1.1 s.
  The extra time is spent waiting for one of the 4 gunicorn sync workers.
- At 1 user, a request takes 54.6 ms over HTTP against 19.5 ms in-process. The roughly 35 ms difference is HTTP,
  JWT auth, the membership query, and building a new `Retriever` and Qdrant client on every request. These
  were not measured separately.
- The single 5.85 s request in the 1-user run was not investigated.

## 3. Retrieval quality

`python ../bench/retrieval_quality.py` uses FiQA's 648 labelled test queries. Each mode retrieves 30 chunks.
Chunks are mapped to documents (first occurrence kept) and the top 10 documents are scored against BEIR's labels.

| Mode | recall@5 | recall@10 | MRR@10 | Queries with no results |
|---|---|---|---|---|
| Hybrid (RRF, current) | 0.349 | 0.430 | 0.420 | 0 |
| Vector only | 0.359 | 0.429 | 0.438 | 0 |
| Keyword only (Postgres FTS) | 0.041 | 0.050 | 0.058 | 393 of 648 |

- Hybrid search is not better than vector-only search on this dataset.
- The keyword leg uses `websearch_to_tsquery`, which ANDs every non-stopword term. Natural-language questions
  rarely match every term, so 61% of queries get no keyword results. When it does return results, RRF mixes
  them in with the vector results.
- Qdrant's HNSW index is approximate and is rebuilt on every load. An earlier load (same code, same data) gave
  recall@5 0.356 / recall@10 0.437 / MRR 0.427 for hybrid, so differences under about 0.01 are noise.

## 4. Ingestion throughput

`python ../bench/ingestion.py` takes a fixed set of 30 files built from FiQA posts (10 DOCX, 10 PDF, 10 CSV,
25 posts each, 891 KB total). Upload is not timed. Timing runs from enqueueing every `process_document` task to
the last document finishing. One warm-up file per worker process is run first and not timed.

| Worker concurrency | Files | Chunks | Seconds | Files/s | Chunks/s |
|---|---|---|---|---|---|
| 1 (prefork) | 30 | 443 | 22.46 | 1.34 | 19.7 |
| 4 (prefork) | 30 | 443 | 13.29 | 2.26 | 33.3 |

Chunks by type: DOCX 278, PDF 155, CSV 10. Four processes give a 1.7× speed-up: embedding is CPU-bound and the
processes share the same cores.

## 5. Response validator

Not run yet. [`bench/validator_eval.py`](bench/validator_eval.py) and the drafted labelled set
[`bench/validator_set.jsonl`](bench/validator_set.jsonl) are committed. The set has 120 items: 60 grounded,
30 off-topic and 30 with an invented claim. Every label needs review before running, and running needs a
Gemini API key that has not been exposed.

## Findings these measurements surfaced

1. The structure-aware chunker does not enforce its 1,500-character limit. It splits only between paragraphs and
   never splits tables (`documents/chunkers/structure_chunker.py`). In FiQA, 6,216 chunks are over 1,500 characters
   (the largest is 16,990). CSV chunks average 19,291 characters. `all-MiniLM-L6-v2` reads only the first 256 word
   pieces, so text past that point is not represented in the vector.
2. The keyword leg's AND semantics (see section 3).
3. Throughput is limited by the number of gunicorn workers, not by retrieval (see section 2).

## Watching it live: Prometheus and Grafana

```bash
docker compose --profile bench up -d --build   # API on :8000, Prometheus on :9090, Grafana on :3000
```

The API exports `retrieval_stage_seconds` histograms per stage at `/metrics`, and k6 writes its results into
Prometheus. The provisioned Grafana dashboard **Knowledge Platform: Retrieval** shows p50, p95 and p99 for each
stage, the request rate, and k6's client-side latency and virtual users. Recorded numbers come from the scripts
and k6 summaries, not the dashboard: dashboard percentiles are estimates from histogram buckets.

## Reproduce

```bash
docker compose --profile bench up -d --build
docker compose --profile bench run --rm api python ../bench/load_beir.py
docker compose --profile bench run --rm api python ../bench/retrieval_latency.py
docker compose --profile bench run --rm api python ../bench/retrieval_quality.py
docker compose --profile k6 run --rm -e VUS=1 k6     # then VUS=10, VUS=50
WORKER_CONCURRENCY=1 docker compose --profile bench up -d --force-recreate worker
docker compose --profile bench run --rm api python ../bench/ingestion.py   # repeat with WORKER_CONCURRENCY=4
```
