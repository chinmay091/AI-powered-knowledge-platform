"""Response validator accuracy, latency and token use on a labelled set.

    docker compose --profile bench run --rm api python ../bench/validator_eval.py draft
    (review bench/validator_set.jsonl by hand)
    docker compose --profile bench run --rm api python ../bench/validator_eval.py run \
        --input-usd-per-m <price> --output-usd-per-m <price> [--min-interval 4.5]

draft builds the set from FiQA test queries, using one human-labelled relevant post as the
context (one chunk, as the app passes retrieved chunks):
  grounded      the first sentences of that post, copied word for word        (label true)
  off_topic     the first sentences of a post for a different query            (label false)
  fabricated    the grounded answer plus one invented, specific claim          (label false)
run calls ResponseValidator._check_groundedness (the Gemini part of validation) on each item.
A false negative is an ungrounded answer marked grounded; a false positive is a grounded
answer marked ungrounded. Calls that error or cannot be parsed come back as unverified
(grounded = None) and are counted separately.
"""
import argparse
import csv
import json
import re
import time

from _common import DATA, REPO, setup_django, summarize, write_result

SET = REPO / "bench" / "validator_set.jsonl"
N_GROUNDED, N_OFF_TOPIC, N_FABRICATED = 60, 30, 30
FABRICATIONS = [
    "The IRS raised this limit to $4,750 in 2019.",
    "A 2017 Federal Reserve study found that 62% of households do this.",
    "Under Section 1256 this is always taxed at a flat 15% rate.",
    "Most brokers charge a fixed fee of $12.50 for this.",
    "Vanguard reported that this strategy returned 9.3% per year from 1990 to 2010.",
]


def lead(text: str, max_chars=400) -> str:
    """First sentences of a post, up to max_chars, cut at a sentence end."""
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
    out = ""
    for s in sentences:
        if out and len(out) + len(s) > max_chars:
            break
        out = f"{out} {s}".strip()
    return out


def draft(dataset: str):
    path = DATA / dataset
    with open(path / "corpus.jsonl", encoding="utf-8") as f:
        corpus = {d["_id"]: d["text"] for d in map(json.loads, f)}
    with open(path / "queries.jsonl", encoding="utf-8") as f:
        queries = {q["_id"]: q["text"] for q in map(json.loads, f)}
    first_relevant = {}
    with open(path / "qrels" / "test.tsv", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if int(row["score"]) > 0 and len(corpus[row["corpus-id"]].split()) >= 40:
                first_relevant.setdefault(row["query-id"], row["corpus-id"])
    qids = list(first_relevant)[:N_GROUNDED]

    items = []
    for i, qid in enumerate(qids):
        context = corpus[first_relevant[qid]]
        answer = lead(context)
        base = {"query": queries[qid], "context_doc": first_relevant[qid], "context": context}
        items.append({**base, "id": f"g{i:02d}", "kind": "grounded", "answer": answer, "label_grounded": True})
        if i < N_OFF_TOPIC:
            other = first_relevant[qids[(i + N_GROUNDED // 2) % N_GROUNDED]]
            items.append({**base, "id": f"o{i:02d}", "kind": "off_topic", "answer": lead(corpus[other]),
                          "label_grounded": False})
        if i < N_FABRICATED:
            items.append({**base, "id": f"f{i:02d}", "kind": "fabricated",
                          "answer": f"{answer} {FABRICATIONS[i % len(FABRICATIONS)]}", "label_grounded": False})
    SET.write_text("".join(json.dumps(it) + "\n" for it in items), encoding="utf-8")
    print(f"wrote {SET.relative_to(REPO)}: {len(items)} items")


def run(input_price: float, output_price: float, min_interval: float):
    setup_django()
    from django.conf import settings
    from search.services.validator import ResponseValidator

    items = [json.loads(l) for l in SET.read_text(encoding="utf-8").splitlines()]
    validator = ResponseValidator()
    usage, latency = [], []
    real_generate = validator.client.models.generate_content

    def timed_generate(**kwargs):  # wrap the Gemini call to record latency and tokens
        start = time.perf_counter()
        response = real_generate(**kwargs)
        latency.append((time.perf_counter() - start) * 1000)
        meta = response.usage_metadata
        usage.append({"input": meta.prompt_token_count or 0,
                      "output": (meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)})
        return response
    validator.client.models.generate_content = timed_generate

    rows = []
    last_call = 0.0
    for it in items:
        # Space calls out to stay under a requests-per-minute quota (free tier: 15/min)
        time.sleep(max(0.0, last_call + min_interval - time.perf_counter()))
        last_call = time.perf_counter()
        chunk = {"filename": it["context_doc"], "chunk_index": 0, "content": it["context"]}
        out = validator._check_groundedness(it["answer"], [chunk])
        rows.append({"id": it["id"], "kind": it["kind"], "label": it["label_grounded"],
                     "predicted": out["grounded"], "issues": out["issues"]})

    scored = [r for r in rows if r["predicted"] is not None]
    pos = [r for r in scored if r["label"]]
    neg = [r for r in scored if not r["label"]]
    fn = sum(r["predicted"] for r in neg)
    fp = sum(not r["predicted"] for r in pos)
    by_kind = {k: {"items": sum(r["kind"] == k for r in rows),
                   "marked_grounded": sum(r["predicted"] is True for r in rows if r["kind"] == k),
                   "unverified": sum(r["predicted"] is None for r in rows if r["kind"] == k)}
               for k in ["grounded", "off_topic", "fabricated"]}
    tokens_in = [u["input"] for u in usage]
    tokens_out = [u["output"] for u in usage]
    cost = [(i * input_price + o * output_price) / 1e6 for i, o in zip(tokens_in, tokens_out)]
    print(json.dumps(by_kind), f"FN={fn}/{len(neg)} FP={fp}/{len(pos)}")

    write_result("validator", {
        "dataset": f"bench/validator_set.jsonl ({len(items)} items built from BEIR FiQA test qrels)",
        "model": settings.GEMINI_MODEL,
        "items": len(items),
        "unverified": sum(r["predicted"] is None for r in rows),
        "false_negative_rate": round(fn / len(neg), 4) if neg else None,
        "false_positive_rate": round(fp / len(pos), 4) if pos else None,
        "scored_ungrounded": len(neg),
        "scored_grounded": len(pos),
        "by_kind": by_kind,
        "added_latency_ms": summarize(latency) if latency else None,
        "tokens_per_call": {"input": summarize(tokens_in), "output_incl_thinking": summarize(tokens_out)} if usage else None,
        "price_usd_per_million_tokens": {"input": input_price, "output": output_price},
        "cost_usd_per_query_mean": round(sum(cost) / len(cost), 6) if cost else None,
        "concurrency": 1,
        "min_seconds_between_calls": min_interval,
        "rows": rows,
    })


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft")
    d.add_argument("--dataset", default="fiqa")
    r = sub.add_parser("run")
    r.add_argument("--input-usd-per-m", type=float, required=True)
    r.add_argument("--output-usd-per-m", type=float, required=True)
    r.add_argument("--min-interval", type=float, default=0.0, help="seconds between call starts")
    args = parser.parse_args()
    if args.cmd == "draft":
        draft(args.dataset)
    else:
        run(args.input_usd_per_m, args.output_usd_per_m, args.min_interval)


if __name__ == "__main__":
    main()
