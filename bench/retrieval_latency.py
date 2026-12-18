"""Retrieval latency per stage and end to end: parallel legs (current code) vs sequential legs.

    docker compose --profile bench run --rm api python ../bench/retrieval_latency.py

In-process, no HTTP. Uses distinct FiQA queries: the first --warmup run once and are
discarded, the next --queries are measured. Each query runs both variants, alternating
which goes first. This path has no answer cache and no Gemini call.
"""
import argparse
import json
import time

from _common import DATA, setup_django, summarize, write_result

STAGES = ["embedding", "qdrant", "postgres_fts", "fusion", "total"]


def sequential(retriever, query, workspace_id, top_k):
    """The pre-parallel code path: vector leg, then keyword leg, then fusion."""
    from search.services.retriever import _record
    timings = {}
    start = time.perf_counter()
    vector = retriever._vector_search(query, workspace_id, top_k * 3, timings)
    keyword = retriever._keyword_search(query, workspace_id, top_k * 3, timings)
    fusion_start = time.perf_counter()
    retriever._reciprocal_rank_fusion(vector, keyword, top_k)
    _record(timings, "fusion", fusion_start)
    _record(timings, "total", start)
    return timings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="fiqa")
    parser.add_argument("--warmup", type=int, default=50)
    parser.add_argument("--queries", type=int, default=1000)
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()

    setup_django()
    from search.services.retriever import Retriever
    from workspace.models import Workspace

    workspace_id = str(Workspace.objects.get(slug=f"beir-{args.dataset}").id)
    queries = json.loads((DATA / args.dataset / "queries.json").read_text())
    assert len(queries) >= args.warmup + args.queries, "not enough distinct queries"
    warmup, measured = queries[:args.warmup], queries[args.warmup:args.warmup + args.queries]

    retriever = Retriever()
    for q in warmup:
        retriever.search(q, workspace_id, top_k=args.top_k)
        sequential(retriever, q, workspace_id, args.top_k)

    runs = {"parallel": [], "sequential": []}
    for i, q in enumerate(measured):
        order = ["parallel", "sequential"] if i % 2 == 0 else ["sequential", "parallel"]
        for variant in order:
            if variant == "parallel":
                runs["parallel"].append(retriever.search(q, workspace_id, top_k=args.top_k)["stage_ms"])
            else:
                runs["sequential"].append(sequential(retriever, q, workspace_id, args.top_k))

    results = {
        variant: {stage: summarize([t[stage] for t in timings if stage in t]) for stage in STAGES}
        for variant, timings in runs.items()
    }
    for variant, stages in results.items():
        print(variant, {s: (v["p50"], v["p95"], v["p99"]) for s, v in stages.items()})

    write_result("retrieval_latency", {
        "dataset": f"BEIR {args.dataset}, distinct queries from queries.jsonl",
        "warmup_queries": args.warmup,
        "measured_queries": len(measured),
        "top_k": args.top_k,
        "concurrency": 1,
        "cache": "no answer cache on this path; Postgres and Qdrant page caches warm after warm-up",
        "unit": "ms",
        "results": results,
    })


if __name__ == "__main__":
    main()
