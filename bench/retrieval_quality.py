"""Retrieval quality on BEIR labels: recall@5, recall@10 and MRR@10 for hybrid, vector-only
and keyword-only search.

    docker compose --profile bench run --rm api python ../bench/retrieval_quality.py

Labels are BEIR's human relevance judgements (qrels/test.tsv), at document level. Each mode
returns its top 30 chunks; chunks are mapped to their BEIR document (the Document filename),
duplicates dropped keeping the first, and the first 10 documents are scored. Hybrid
fuses the top 90 chunks from each leg (the app uses 3 x top_k candidates per leg).
"""
import argparse
import csv
import json
from collections import defaultdict

from _common import DATA, setup_django, write_result

CHUNKS = 30


def first_docs(chunks, n=10):
    seen = []
    for c in chunks:
        if c["filename"] not in seen:
            seen.append(c["filename"])
    return seen[:n]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="fiqa")
    parser.add_argument("--split", default="test")
    args = parser.parse_args()

    setup_django()
    from search.services.retriever import Retriever
    from workspace.models import Workspace

    workspace_id = str(Workspace.objects.get(slug=f"beir-{args.dataset}").id)
    path = DATA / args.dataset
    relevant = defaultdict(set)
    with open(path / "qrels" / f"{args.split}.tsv", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if int(row["score"]) > 0:
                relevant[row["query-id"]].add(row["corpus-id"])
    with open(path / "queries.jsonl", encoding="utf-8") as f:
        text = {q["_id"]: q["text"] for q in map(json.loads, f)}

    retriever = Retriever()
    modes = {
        "hybrid": lambda q: retriever.search(q, workspace_id, top_k=CHUNKS)["chunks"],
        "vector_only": lambda q: retriever._vector_search(q, workspace_id, CHUNKS),
        "keyword_only": lambda q: retriever._keyword_search(q, workspace_id, CHUNKS),
    }
    results = {}
    for mode, run in modes.items():
        r5 = r10 = mrr = empty = 0.0
        for qid, rel in relevant.items():
            docs = first_docs(run(text[qid]))
            empty += not docs
            r5 += len(rel & set(docs[:5])) / len(rel)
            r10 += len(rel & set(docs[:10])) / len(rel)
            mrr += next((1 / (i + 1) for i, d in enumerate(docs) if d in rel), 0.0)
        n = len(relevant)
        results[mode] = {
            "recall@5": round(r5 / n, 4), "recall@10": round(r10 / n, 4), "mrr@10": round(mrr / n, 4),
            "queries_with_no_results": int(empty),
        }
        print(mode, results[mode])

    write_result("retrieval_quality", {
        "dataset": f"BEIR {args.dataset}, qrels/{args.split}.tsv (human relevance labels)",
        "labelled_queries": len(relevant),
        "avg_relevant_docs_per_query": round(sum(map(len, relevant.values())) / len(relevant), 2),
        "chunks_retrieved_per_mode": CHUNKS,
        "results": results,
    })


if __name__ == "__main__":
    main()
