"""Regression coverage for the local OpenAI-compatible embedding contract."""

from pathlib import Path

from embeddings_service import LocalEmbeddingService


class _FakeRuntime:
    def embed(self, values):
        for _ in values:
            yield [0.25] * 384


class _TestEmbeddings(LocalEmbeddingService):
    def _runtime(self):
        return _FakeRuntime()


def _service(tmp_path):
    import logging
    return _TestEmbeddings(Path(tmp_path), logging.getLogger("test.embeddings"))


def test_local_embeddings_preserve_batch_order_and_contract(tmp_path):
    result = _service(tmp_path).embed({
        "model": "sentence-transformers/all-MiniLM-L6-v2",
        "input": ["one", "two"],
    })
    assert result["model"] == "sentence-transformers/all-MiniLM-L6-v2"
    assert result["embedding_dimensions"] == 384
    assert [item["index"] for item in result["data"]] == [0, 1]
    assert all(len(item["embedding"]) == 384 for item in result["data"])


def test_local_embeddings_allow_only_their_declared_dimension(tmp_path):
    service = _service(tmp_path)
    try:
        service.embed({"model": "local:minilm", "input": "one", "dimensions": 64})
    except ValueError as exc:
        assert "fixed 384-dimension" in str(exc)
    else:
        raise AssertionError("A mismatched embedding dimension was accepted.")
