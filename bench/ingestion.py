"""Ingestion throughput: files/sec and chunks/sec through the real Celery task.

    WORKER_CONCURRENCY=4 docker compose --profile bench up -d worker
    docker compose --profile bench run --rm api python ../bench/ingestion.py

Builds a fixed set of 10 DOCX, 10 PDF and 10 CSV files from FiQA text (same files every
run), uploads them to MinIO and creates their Documents (not timed), then enqueues every
process_document task at once and times until the last one finishes. Before that, one
warm-up file per worker process is ingested so each process has loaded the embedding model.
"""
import argparse
import csv
import io
import json
import time

from _common import DATA, setup_django, write_result

PER_TYPE = 10
POSTS_PER_FILE = 25


def build_files(dataset: str) -> tuple:
    """Return ({filename: bytes}, warm-up text). Deterministic: file k uses FiQA posts k*25 .. k*25+24."""
    import docx
    import fitz

    with open(DATA / dataset / "corpus.jsonl", encoding="utf-8") as f:
        posts = [json.loads(next(f)) for _ in range(3 * PER_TYPE * POSTS_PER_FILE + 100)]
    files = {}
    for k in range(3 * PER_TYPE):
        group = posts[k * POSTS_PER_FILE:(k + 1) * POSTS_PER_FILE]
        kind = ["docx", "pdf", "csv"][k // PER_TYPE]
        if kind == "docx":
            d = docx.Document()
            for p in group:
                d.add_heading(f"Post {p['_id']}", level=1)
                d.add_paragraph(p["text"])
            buf = io.BytesIO()
            d.save(buf)
        elif kind == "pdf":
            pdf = fitz.open()
            for p in group:
                page = pdf.new_page()
                page.insert_textbox(fitz.Rect(50, 50, 545, 800), f"Post {p['_id']}\n\n{p['text']}", fontsize=9)
            buf = io.BytesIO(pdf.tobytes())
        else:
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["post_id", "text"])
            writer.writerows([p["_id"], p["text"]] for p in group)
            buf = io.BytesIO(buf.getvalue().encode())
        files[f"file{k:02d}.{kind}"] = buf.getvalue()
    warmup = "\n\n".join(p["text"] for p in posts[-100:])
    return files, warmup


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="fiqa")
    args = parser.parse_args()

    setup_django()
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    from accounts.models import User
    from config.celery import app
    from documents.models import Chunk, Document, DocumentStatus
    from documents.storage import StorageClient
    from documents.tasks import process_document
    from documents.vector_store import VectorStore
    from workspace.models import Role, Workspace, WorkspaceMember

    stats = app.control.inspect(timeout=5).stats() or {}
    assert stats, "no Celery worker running"
    concurrency = sum(s["pool"]["max-concurrency"] for s in stats.values())

    storage, store = StorageClient(), VectorStore()
    user = User.objects.get(username="bench")
    old = Workspace.objects.filter(slug="bench-ingest").first()
    if old:  # clean the previous run out of all three stores
        for doc in Document.objects.filter(workspace=old):
            storage.delete_file(doc.file_key)
        store.client.delete(collection_name=store.collection, points_selector=Filter(
            must=[FieldCondition(key="workspace_id", match=MatchValue(value=str(old.id)))]))
        old.delete()
    ws = Workspace.objects.create(name="bench-ingest", slug="bench-ingest", created_by=user, updated_by=user)
    WorkspaceMember.objects.create(workspace=ws, user=user, role=Role.OWNER)

    def upload(name, content):
        ext = name.rsplit(".", 1)[1]
        key = f"{ws.id}/{name}"
        storage.upload_file(io.BytesIO(content), key)
        return Document.objects.create(workspace=ws, uploaded_by=user, filename=name, file_type=ext,
                                       file_size=len(content), file_key=key)

    def run(docs):
        start = time.perf_counter()
        for d in docs:
            process_document.delay(str(d.id))
        ids = [d.id for d in docs]
        while Document.objects.filter(id__in=ids, status__in=[DocumentStatus.PENDING, DocumentStatus.PROCESSING]).exists():
            time.sleep(0.05)
        return time.perf_counter() - start

    files, warmup_text = build_files(args.dataset)
    warm = [upload(f"warmup{i}.txt", warmup_text.encode()) for i in range(concurrency)]
    run(warm)

    docs = [upload(name, content) for name, content in files.items()]
    seconds = run(docs)

    done = Document.objects.filter(id__in=[d.id for d in docs])
    failed = list(done.exclude(status=DocumentStatus.COMPLETED).values_list("filename", "error_message"))
    chunks = Chunk.objects.filter(document__in=done).count()
    by_type = {t: {"files": PER_TYPE, "chunks": Chunk.objects.filter(document__in=done, document__file_type=t).count()}
               for t in ["docx", "pdf", "csv"]}
    print(f"concurrency={concurrency} files={len(docs)} chunks={chunks} seconds={seconds:.2f} failed={failed}")

    write_result(f"ingestion_concurrency{concurrency}", {
        "dataset": f"{len(docs)} files built from BEIR {args.dataset} posts ({POSTS_PER_FILE} posts per file)",
        "files": len(docs),
        "bytes": sum(len(c) for c in files.values()),
        "chunks": chunks,
        "by_type": by_type,
        "failed": failed,
        "worker_concurrency": concurrency,
        "warmup": f"{concurrency} files, one per worker process, not timed",
        "seconds": round(seconds, 2),
        "files_per_sec": round(len(docs) / seconds, 2),
        "chunks_per_sec": round(chunks / seconds, 1),
        "timed_span": "first task enqueued to last document finished (Celery + extract + chunk + embed + store)",
    })


if __name__ == "__main__":
    main()
