import asyncio
import json
import unittest
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qdrant_client import QdrantClient, models
from app.ingestion.ingest import DATA_DIR, SOURCES, load_corpus
from app.services import retriever, tools


class RetrievalTests(unittest.TestCase):
    def test_all_structured_corpora_are_loaded(self):
        records = load_corpus()
        counts = Counter(row["type"] for row in records)
        for source in (*SOURCES, "iea", "nia"):
            expected = json.loads((DATA_DIR / f"{source}.json").read_text(encoding="utf-8"))
            self.assertEqual(counts[source], len(expected))
        self.assertTrue(all(row["text"].strip() and isinstance(row["title"], str) for row in records))

    def test_distinct_points_with_same_prefix_survive_both_searches(self):
        client = QdrantClient(":memory:")
        self.addCleanup(client.close)
        client.create_collection("test", vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
        payload = {"type": "bns", "id": "Section 1", "title": "", "text": "x" * 60}
        client.upsert("test", [models.PointStruct(id=i, vector=[1., 0.], payload={**payload, "text": payload["text"] + str(i)}) for i in (1, 2)])
        encoder = Mock()
        encoder.encode.return_value = [[1., 0.]]
        with patch.object(retriever, "client", client), patch.object(retriever, "COLLECTION_NAME", "test"), patch.object(retriever, "get_embedder", return_value=encoder):
            result = retriever.fetch_results("section 1", "bns section 1", 4)
        self.assertCountEqual([hit.id for hit in result], [1, 2])

    def test_only_complete_section_reference_gets_boosted(self):
        hits = [SimpleNamespace(payload={"id": ref}, score=0) for ref in ["Section 1", "Section 10", "Section 10A", ""]]
        retriever.rerank_by_keywords(hits, "explain section 10.")
        self.assertEqual([hit.score for hit in hits], [0, 2 * retriever.KEYWORD_BOOST, 0, 0])

    def test_agent_search_tool_returns_identifiable_source(self):
        row = {"type": "nia", "id": "Section 2", "title": "Example", "text": "Retrieved passage"}
        with patch.object(tools, "retrieve", return_value=[row]):
            output = asyncio.run(tools.search_legal_docs_async("question"))
        self.assertIn("NIA Section 2", output)
        self.assertIn(row["text"], output)