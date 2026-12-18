"""Load a BEIR dataset (default FiQA-2018) into one workspace: documents, chunks, vectors.

    docker compose --profile bench run --rm api python ../bench/load_beir.py [--reset]

Each BEIR document becomes one Document whose filename is the BEIR doc id. Text is split
with the app's StructureAwareChunker (same settings as documents/tasks.py) and embedded
with the app's EmbeddingGenerator. Point IDs are deterministic and the load is skipped if
the workspace is already loaded, so re-running never duplicates rows; --reset rebuilds it.
"""
import argparse
import os
import json
import time
import urllib.request
import uuid
import zipfile

from _common import DATA, setup_django, write_result

BEIR_URL = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/{name}.zip"
BATCH_DOCS = 1000


def download(name: str):
    """Download and unzip the dataset once into bench/data/<name>/."""
    target = DATA / name
    if (target / "corpus.jsonl").exists():
        return target
    DATA.mkdir(parents=True, exist_ok=True)
    archive = DATA / f"{name}.zip"
    print(f"downloading {BEIR_URL.format(name=name)}")
    urllib.request.urlretrieve(BEIR_URL.format(name=name), archive)
    with zipfile.ZipFile(archive) as zf:
        for member in zf.namelist():
            if member.endswith((".jsonl", ".tsv")):  # data files only
                zf.extract(member, DATA)
    archive.unlink()
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="fiqa")
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()

    setup_django()
    from django.contrib.postgres.search import SearchVector
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    from accounts.models import User
    from documents.chunkers import StructureAwareChunker
    from documents.embedders import EmbeddingGenerator
    from documents.models import Chunk, Document, DocumentStatus
    from documents.vector_store import VectorStore
    from workspace.models import Role, Workspace, WorkspaceMember

    path = download(args.dataset)
    # Distinct query texts, for the latency script and k6
    with open(path / "queries.jsonl", encoding="utf-8") as f:
        queries = list(dict.fromkeys(json.loads(line)["text"] for line in f))
    (path / "queries.json").write_text(json.dumps(queries))
    store = VectorStore()
    in_workspace = lambda ws: Filter(must=[FieldCondition(key="workspace_id", match=MatchValue(value=str(ws.id)))])

    user, created = User.objects.get_or_create(username="bench", defaults={"email": "bench@localhost"})
    if created:
        user.set_password(os.environ.get("BENCH_PASSWORD", "bench-local-only"))
        user.save()
    slug = f"beir-{args.dataset}"
    ws = Workspace.objects.filter(slug=slug).first()
    if ws and args.reset:
        store.client.delete(collection_name=store.collection, points_selector=in_workspace(ws))
        ws.delete()
        ws = None
    if ws:
        print(f"{slug} already loaded: {Document.objects.filter(workspace=ws).count()} documents. Use --reset to rebuild.")
        return
    ws = Workspace.objects.create(name=slug, slug=slug, created_by=user, updated_by=user)
    WorkspaceMember.objects.create(workspace=ws, user=user, role=Role.OWNER)

    chunker = StructureAwareChunker(max_chunk_size=1500, chunk_overlap=200)
    embedder = EmbeddingGenerator()
    n_docs = n_chunks = 0
    start = time.perf_counter()

    def flush(batch):
        nonlocal n_docs, n_chunks
        docs, chunks, points = [], [], []
        for beir_id, text in batch:
            pieces = chunker.chunk(text)
            doc = Document(
                workspace=ws, uploaded_by=user, filename=beir_id, file_type="txt", file_size=len(text),
                file_key=f"beir/{args.dataset}/{beir_id}", status=DocumentStatus.COMPLETED, chunk_count=len(pieces),
            )
            docs.append(doc)
            for piece in pieces:
                vector_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc.id}:{piece['chunk_index']}"))
                chunks.append(Chunk(
                    document=doc, content=piece["content"], chunk_index=piece["chunk_index"],
                    section_title=piece.get("section_title", ""), char_start=piece["char_start"],
                    char_end=piece["char_end"], vector_id=vector_id,
                ))
                points.append({"id": vector_id, "payload": {
                    "document_id": str(doc.id), "workspace_id": str(ws.id), "chunk_index": piece["chunk_index"],
                    "content": piece["content"], "filename": beir_id, "section_title": piece.get("section_title", ""),
                }})
        vectors = embedder.embed_batch([c.content for c in chunks])
        for point, vector in zip(points, vectors):
            point["vector"] = vector
        Document.objects.bulk_create(docs)
        Chunk.objects.bulk_create(chunks)
        Chunk.objects.filter(document__in=docs).update(search_vector=SearchVector("content", config="english"))
        store.upsert_vectors(points)
        n_docs += len(docs)
        n_chunks += len(chunks)
        print(f"{n_docs} documents, {n_chunks} chunks, {time.perf_counter() - start:.0f}s", flush=True)

    batch = []
    with open(path / "corpus.jsonl", encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            text = f"{row['title']}\n\n{row['text']}" if row.get("title") else row["text"]
            batch.append((row["_id"], text))
            if len(batch) == BATCH_DOCS:
                flush(batch)
                batch = []
    if batch:
        flush(batch)

    vectors_in_qdrant = store.client.count(store.collection, count_filter=in_workspace(ws), exact=True).count
    chunks_in_db = Chunk.objects.filter(document__workspace=ws).count()
    assert vectors_in_qdrant == chunks_in_db == n_chunks, (vectors_in_qdrant, chunks_in_db, n_chunks)

    write_result(f"load_{args.dataset}", {
        "dataset": f"BEIR {args.dataset} ({BEIR_URL.format(name=args.dataset)})",
        "workspace_id": str(ws.id),
        "documents": n_docs,
        "chunks": n_chunks,
        "vectors_in_qdrant": vectors_in_qdrant,
        "seconds": round(time.perf_counter() - start, 1),
    })


if __name__ == "__main__":
    main()
