"""Hybrid retrieval: RRF fusion, concurrency, and workspace isolation (Qdrant, Postgres, Redis cache).

The RRF and concurrency tests need no services; the rest need docker-compose running.
"""
import threading
import uuid
from unittest import mock

import pytest
from django.core.cache import cache

from accounts.models import User
from search.services.retriever import Retriever


def hit(doc, idx, content=""):
    return {"document_id": doc, "chunk_index": idx, "content": content, "score": 0.0}


@pytest.fixture
def bare_retriever():
    """Retriever without loading the embedding model or connecting anywhere."""
    return Retriever.__new__(Retriever)


# =====================================================
# Reciprocal Rank Fusion
# =====================================================

class TestReciprocalRankFusion:

    def test_chunk_found_by_both_searches_ranks_first(self, bare_retriever):
        vector = [hit("d1", 0), hit("d1", 1)]
        keyword = [hit("d2", 0), hit("d1", 1)]
        merged = bare_retriever._reciprocal_rank_fusion(vector, keyword, top_k=10)
        assert (merged[0]["document_id"], merged[0]["chunk_index"]) == ("d1", 1)

    def test_scores_follow_rrf_formula(self, bare_retriever):
        k = Retriever.RRF_K
        merged = bare_retriever._reciprocal_rank_fusion([hit("d1", 0), hit("d1", 1)], [hit("d1", 1)], top_k=10)
        scores = {m["chunk_index"]: m["score"] for m in merged}
        assert scores[1] == round(1 / (k + 2) + 1 / (k + 1), 4)
        assert scores[0] == round(1 / (k + 1), 4)

    def test_duplicates_merged_by_document_and_chunk_index(self, bare_retriever):
        merged = bare_retriever._reciprocal_rank_fusion([hit("d1", 0)], [hit("d1", 0)], top_k=10)
        assert len(merged) == 1

    def test_same_chunk_index_in_different_documents_kept_apart(self, bare_retriever):
        merged = bare_retriever._reciprocal_rank_fusion([hit("d1", 0)], [hit("d2", 0)], top_k=10)
        assert {m["document_id"] for m in merged} == {"d1", "d2"}

    def test_truncates_to_top_k(self, bare_retriever):
        vector = [hit("d1", i) for i in range(10)]
        assert len(bare_retriever._reciprocal_rank_fusion(vector, [], top_k=3)) == 3

    def test_single_leg_keeps_its_order(self, bare_retriever):
        keyword = [hit("d1", 2), hit("d1", 0), hit("d1", 1)]
        merged = bare_retriever._reciprocal_rank_fusion([], keyword, top_k=10)
        assert [m["chunk_index"] for m in merged] == [2, 0, 1]

    def test_empty_inputs(self, bare_retriever):
        assert bare_retriever._reciprocal_rank_fusion([], [], top_k=5) == []


# =====================================================
# search(): concurrency and search_type
# =====================================================

class TestHybridSearch:

    def test_vector_and_keyword_searches_run_concurrently(self, bare_retriever, settings):
        # Each leg waits for the other at the barrier: run one after the other, the
        # first leg times out and the barrier breaks.
        barrier = threading.Barrier(2, timeout=5)

        def leg(result):
            def _run(*args):
                barrier.wait()
                return result
            return _run

        bare_retriever._vector_search = leg([hit("d1", 0)])
        bare_retriever._keyword_search = leg([hit("d1", 1)])
        out = bare_retriever.search("q", "ws", top_k=5)
        assert out["search_type"] == "hybrid"
        assert len(out["chunks"]) == 2

    @pytest.mark.parametrize("vector,keyword,expected", [
        ([hit("d", 0)], [], "vector_only"),
        ([], [hit("d", 0)], "keyword_only"),
        ([], [], "no_results"),
    ])
    def test_search_type_when_a_leg_is_empty(self, bare_retriever, settings, vector, keyword, expected):
        bare_retriever._vector_search = lambda *a: vector
        bare_retriever._keyword_search = lambda *a: keyword
        assert bare_retriever.search("q", "ws", top_k=5)["search_type"] == expected


# =====================================================
# Workspace isolation: Qdrant and Postgres full-text search
# =====================================================

SHARED_TOPIC_A = "# Leave policy\nWorkspace A employees get twenty days of paid leave per year.\n"
SHARED_TOPIC_B = "# Leave policy\nWorkspace B staff get fifteen days of paid leave annually.\n"


@pytest.fixture
def two_workspaces(make_workspace, ingest):
    """Two workspaces whose documents cover the same topic, so only the filter separates them."""
    alice = User.objects.create_user(username="alice", email="alice@example.com", password="pass12345")
    bob = User.objects.create_user(username="bob", email="bob@example.com", password="pass12345")
    ws_a, ws_b = make_workspace(alice, "ws-a"), make_workspace(bob, "ws-b")
    doc_a = ingest(ws_a, alice, SHARED_TOPIC_A, filename="a.txt")
    doc_b = ingest(ws_b, bob, SHARED_TOPIC_B, filename="b.txt")
    return {"ws_a": ws_a, "ws_b": ws_b, "doc_a": doc_a, "doc_b": doc_b}


@pytest.mark.django_db
class TestRetrievalIsolation:

    QUERY = "how many days of paid leave"

    @pytest.mark.parametrize("leg", ["_vector_search", "_keyword_search"])
    def test_each_leg_only_returns_own_workspace(self, two_workspaces, leg):
        retriever = Retriever()
        for ws, doc in [("ws_a", "doc_a"), ("ws_b", "doc_b")]:
            results = getattr(retriever, leg)(self.QUERY, str(two_workspaces[ws].id), 10)
            assert results, f"{leg} found nothing in {ws}"
            assert {r["document_id"] for r in results} == {str(two_workspaces[doc].id)}

    def test_keyword_search_matches_when_only_some_words_present(self, two_workspaces):
        # "vacation" and "allowance" appear in neither document; "leave" does
        results = Retriever()._keyword_search("vacation leave allowance", str(two_workspaces["ws_a"].id), 10)
        assert {r["document_id"] for r in results} == {str(two_workspaces["doc_a"].id)}

    @pytest.mark.parametrize("query", ["", "!!! & | ()", "the of and"])
    def test_keyword_search_handles_queries_without_searchable_words(self, two_workspaces, query):
        assert Retriever()._keyword_search(query, str(two_workspaces["ws_a"].id), 10) == []

    def test_hybrid_search_only_returns_own_workspace(self, two_workspaces):
        out = Retriever().search(self.QUERY, str(two_workspaces["ws_b"].id), top_k=10)
        assert out["search_type"] == "hybrid"
        assert {c["document_id"] for c in out["chunks"]} == {str(two_workspaces["doc_b"].id)}


# =====================================================
# Workspace isolation: Redis answer cache
# =====================================================

@pytest.mark.django_db
class TestAnswerCacheIsolation:

    @pytest.fixture
    def planner(self):
        with mock.patch("orchestrator.planner.genai"):
            from orchestrator.planner import QueryPlanner
            planner = QueryPlanner()
        planner._classify = lambda *a, **kw: {"type": "simple", "sub_queries": []}
        return planner

    def test_cached_answer_not_served_to_other_workspace(self, planner):
        question = f"What is the leave policy? {uuid.uuid4()}"
        ws_a, ws_b = str(uuid.uuid4()), str(uuid.uuid4())
        key_a = planner.plan(question, ws_a)["cache_key"]
        planner.cache_result(key_a, {"content": "Workspace A's answer", "sources": [{"filename": "a.txt"}]})
        try:
            assert planner.plan(question, ws_a)["cached_result"]["content"] == "Workspace A's answer"
            plan_b = planner.plan(question, ws_b)
            assert plan_b["cache_key"] != key_a
            assert plan_b["cached_result"] is None
        finally:
            cache.delete(key_a)


# =====================================================
# Retrieval-only endpoint and /metrics
# =====================================================

@pytest.mark.django_db
class TestRetrieveEndpoint:

    def test_outsider_gets_403(self, two_workspaces):
        from conftest import client_for
        outsider = User.objects.get(username="bob")
        response = client_for(outsider).post(
            "/api/query/retrieve/", {"question": "paid leave days", "workspace_id": str(two_workspaces["ws_a"].id)},
            format="json",
        )
        assert response.status_code == 403

    def test_member_gets_chunks_and_stage_timings(self, two_workspaces):
        from conftest import client_for
        alice = User.objects.get(username="alice")
        response = client_for(alice).post(
            "/api/query/retrieve/", {"question": "paid leave days", "workspace_id": str(two_workspaces["ws_a"].id)},
            format="json",
        )
        assert response.status_code == 200
        assert response.data["search_type"] == "hybrid"
        assert set(response.data["stage_ms"]) == {"embedding", "qdrant", "postgres_fts", "fusion", "total"}
        assert {c["document_id"] for c in response.data["chunks"]} == {str(two_workspaces["doc_a"].id)}

        metrics = client_for(alice).get("/metrics").content.decode()
        assert 'retrieval_stage_seconds_count{stage="qdrant"}' in metrics
