# Benchmarks

Every number below comes from a committed script in [`bench/`](bench/) and its JSON record in
[`bench/results/`](bench/results/). Each record stores its commit, run time and machine.
Numbers are reported as measured; nothing was tuned to reach a target. The first round of results,
taken before the chunking fix, is kept in [`bench/results/baseline/`](bench/results/baseline/).

## Environment

| | |
|---|---|
| Commits | Retrieval and k6: `76a8b55`. Ingestion: `21e987d` (adds an overlap fix that cannot change FiQA's chunks, since FiQA has no chunk over 1,500 chars). Corpus load: `e10abe3` |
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
| Chunks (= vectors in Qdrant) | 65,898, none over 1,500 chars. The target was 100k; FiQA gives 65,898, reported as is |
| Load time | 957 s, about 69 chunks/s (one process, batches of 1,000 documents; the test suite ran alongside it for about 35 s) |
| Distinct queries | 6,648 |
| Labelled test queries | 648, with 2.63 relevant documents on average (`qrels/test.tsv`) |

## 1. Retrieval latency per stage, in-process

`python ../bench/retrieval_latency.py`: 50 warm-up queries (discarded), then 1,000 distinct queries.
Each query runs both variants, alternating which goes first. Concurrency 1, `top_k=5`. Milliseconds.

| Stage | Parallel legs (current) p50 / p95 / p99 | Sequential legs p50 / p95 / p99 |
|---|---|---|
| Query embedding | 11.0 / 13.1 / 15.0 | 8.7 / 10.6 / 12.5 |
| Qdrant vector search | 9.7 / 11.2 / 12.0 | 9.6 / 10.9 / 11.8 |
| Postgres full-text search | 6.6 / 18.8 / 153.1 | 5.9 / 16.2 / 158.1 |
| RRF fusion | 0.03 / 0.04 / 0.06 | 0.03 / 0.04 / 0.05 |
| **End to end** | **21.4 / 27.9 / 154.2** | **24.6 / 36.0 / 178.0** |

- Running the two legs in parallel cuts end-to-end p50 by 13% and p95 by 22%.
- Embedding is about 2 ms slower when it runs alongside the keyword leg (CPU contention).
- p99 is set by Postgres full-text search: queries with common terms match many rows, and all of them are ranked.

## 2. HTTP load on the retrieval endpoint (k6)

`docker compose --profile k6 run --rm -e VUS=<n> k6` runs [`bench/k6/retrieve.js`](bench/k6/retrieve.js) against
`POST /api/query/retrieve/`. Each run: 50 warm-up requests (excluded), then 1,000 distinct queries shared by the
virtual users. Latency is k6's own client-side measurement. Throughput is over the whole run (1,052 requests:
login, warm-up and measured).

| Virtual users | p50 | p95 | p99 | max | Failed | Throughput |
|---|---|---|---|---|---|---|
| 1 | 55.2 ms | 68.4 ms | 228.5 ms | 3,854.1 ms | 0% | 13.9 req/s |
| 10 | 215.4 ms | 309.8 ms | 452.7 ms | 986.7 ms | 0% | 41.8 req/s |
| 50 | 1,113.7 ms | 1,313.9 ms | 1,406.2 ms | 1,721.4 ms | 0% | 42.4 req/s |

- Throughput reaches its limit at about 42 req/s by 10 virtual users. In an earlier 50-user run, Prometheus showed
  server-side retrieval at about 33 ms p50 (estimated from histogram buckets) while clients waited 1.1 s. The extra
  time is spent waiting for one of the 4 gunicorn sync workers.
- At 1 user, a request takes 55 ms over HTTP against 21 ms in-process. The roughly 34 ms difference is HTTP, JWT
  auth, the membership query, and building a new `Retriever` and Qdrant client on every request. These were not
  measured separately.
- Both 1-user runs had a single multi-second outlier (3.9 s here, 5.9 s in the baseline). It was not investigated.

## 3. Retrieval quality

`python ../bench/retrieval_quality.py` uses FiQA's 648 labelled test queries. Each mode retrieves 30 chunks.
Chunks are mapped to documents (first occurrence kept) and the top 10 documents are scored against BEIR's labels.

| Mode | recall@5 | recall@10 | MRR@10 | Queries with no results |
|---|---|---|---|---|
| Hybrid (RRF, current) | 0.369 | 0.445 | 0.431 | 0 |
| Vector only | 0.377 | 0.452 | 0.445 | 0 |
| Keyword only (Postgres FTS) | 0.040 | 0.048 | 0.053 | 435 of 648 |

- Hybrid search is slightly worse than vector-only search on FiQA.
- The keyword leg uses `websearch_to_tsquery`, which requires every non-stopword term to match. Natural-language
  questions rarely match every term, so 67% of queries get no keyword results.
- Qdrant's HNSW index is approximate and is rebuilt on every load. Two loads of the same baseline code gave
  hybrid recall@5 of 0.356 and 0.349, so differences under about 0.01 are noise.

## 4. Ingestion throughput

`python ../bench/ingestion.py` takes a fixed set of 30 files built from FiQA posts (10 DOCX, 10 PDF, 10 CSV,
25 posts each, 891 KB total), producing 683 chunks (DOCX 316, PDF 197, CSV 170). Upload is not timed. Timing runs
from enqueueing every `process_document` task to the last document finishing. One warm-up file per worker process
is run first and not timed. Three runs per setting.

| Worker concurrency | Seconds, median (range) | Files/s | Chunks/s |
|---|---|---|---|
| 1 (prefork) | 25.24 (25.12 – 26.04) | 1.19 | 27.1 |
| 4 (prefork) | 16.89 (16.83 – 20.93) | 1.78 | 40.4 |

Four processes give a 1.5× speed-up: embedding is CPU-bound and the processes share the same cores. The slow run at
concurrency 4 was the first one after the worker started.

## 5. Response validator

`python ../bench/validator_eval.py run --input-usd-per-m 0.30 --output-usd-per-m 2.50 --min-interval 4.5` runs the
Gemini groundedness check (`ResponseValidator._check_groundedness`) on each item of
[`bench/validator_set.jsonl`](bench/validator_set.jsonl). Commit `0ed4f3c`, model `gemini-3.5-flash-lite`, concurrency 1.
Calls start at least 4.5 s apart, because the free-tier key allows 15 requests per minute.

The set has 120 items built from FiQA test qrels, with labels assigned by construction and not reviewed by hand:
- 60 grounded: the first sentences of the context post, copied word for word.
- 30 off-topic: a post written for a different question.
- 30 fabricated: the grounded answer plus one invented, specific claim.

| | Result |
|---|---|
| False-negative rate (ungrounded marked grounded) | 0 of 57 scored |
| False-positive rate (grounded marked ungrounded) | 0 of 54 scored |
| Unverified (`grounded: null`) | 9 of 120, all Gemini `503 UNAVAILABLE` (model overloaded) |
| Added latency per query, p50 / p95 / p99 | 1,628 / 12,295 / 19,936 ms (mean 5,154 ms, n = 111) |
| Tokens per call, mean | 508 input, 43 output (including thinking) |
| Cost per query, mean | $0.00026 at paid-tier prices ($0.30 / $2.50 per 1M tokens, Google pricing page, 18 Dec 2026); $0 on the free tier used here |

- The set is easy by construction: copied sentences, unrelated posts, and obvious invented numbers. 0% error rates here
  say nothing about subtler errors such as paraphrased contradictions or partly supported claims.
- The latency tail (p95 12 s) is Gemini response time and would add directly to every chat answer.
- The free tier allows 15 requests per minute, and every chat answer uses several Gemini calls (planning, generation,
  validation). So a free-tier key serves only a few answers per minute.
- Before `117a5c7`, a failed check (error or unparseable reply) returned `grounded: true` with confidence 0.5. It now
  returns `grounded: null` and `confidence: null`, and the agent marks the answer as not verified.
- The default model changed from `gemini-2.5-flash` to `gemini-3.5-flash-lite` (`9dd3a53`), because Google no longer
  serves `gemini-2.5-flash` to new API keys.

## Before and after the fixes

### Chunk size limit (`e10abe3`, `21e987d`)

The baseline showed that the structure-aware chunker never split a single paragraph or a table. In FiQA, 6,216 chunks
were over the 1,500-char limit (the largest 16,990), and CSV chunks averaged 19,291 chars. `all-MiniLM-L6-v2` reads only
the first 256 word pieces, so most of that text was invisible to vector search. Now oversized paragraphs are split at
line, sentence or word boundaries, and tables are split by rows with the header repeated.

| | Baseline (`6c927ae`) | After |
|---|---|---|
| FiQA chunks | 57,600 (6,216 over 1,500 chars) | 65,898 (none over 1,500) |
| Vector-only recall@10 / MRR@10 | 0.429 / 0.438 | 0.452 / 0.445 |
| Hybrid recall@10 / MRR@10 | 0.430 / 0.420 | 0.445 / 0.431 |
| End-to-end latency p50 / p95 / p99 (in-process) | 19.5 / 37.3 / 191.5 ms | 21.4 / 27.9 / 154.2 ms |
| k6 at 1 / 10 / 50 users, p95 | 85.1 / 324.4 / 1,562.7 ms | 68.4 / 309.8 / 1,313.9 ms |
| Ingestion test set | 443 chunks; 1.34 files/s (1 worker), 2.26 files/s (4); single runs | 683 chunks; 1.19 files/s (1 worker), 1.78 files/s (4); medians of 3 |

Ingestion processes more chunks per file now, so files/s went down and chunks/s went up (19.7 → 27.1 at
concurrency 1). The baseline ingestion numbers were single runs.

### Rejected: match any query word in keyword search (`662cde1`, reverted in `76a8b55`)

To give the keyword leg results for more queries, the query's words were ORed instead of ANDed. Results are in
`bench/results/*_keyword_or.json`:

| | Keyword ANDs all words | Keyword ORs words |
|---|---|---|
| Keyword-only recall@10 | 0.048 | 0.184 |
| Hybrid recall@10 / MRR@10 | 0.445 / 0.431 | 0.406 / 0.395 |
| End-to-end latency p50 / p95 | 21.4 / 27.9 ms | 748.6 / 1,266.0 ms |

With OR, Postgres ranks every chunk that contains any query word. `ts_rank` has no IDF, so common words dominate, and
the extra keyword results push relevant vector results out of the fused list. The change was reverted. Making the
keyword leg useful would need IDF-aware ranking (for example a BM25 index or sparse vectors), which has not been built.

## Watching it live: Prometheus and Grafana

```bash
docker compose --profile bench up -d --build   # API on :8000, Prometheus on :9090, Grafana on :3000
```

The API exports `retrieval_stage_seconds` histograms per stage at `/metrics`, and k6 writes its results into
Prometheus. The provisioned Grafana dashboard **Knowledge Platform: Retrieval** shows p50, p95 and p99 for each stage,
the request rate, and k6's client-side latency and virtual users. Recorded numbers come from the scripts and k6
summaries, not the dashboard: dashboard percentiles are estimates from histogram buckets.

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
