"""Prometheus metrics for the retrieval path, served at /metrics."""
from prometheus_client import Histogram

RETRIEVAL_STAGE_SECONDS = Histogram(
    "retrieval_stage_seconds",
    "Time spent in each retrieval stage",
    ["stage"],  # embedding, qdrant, postgres_fts, fusion, total
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 1.0, 2.5),
)
