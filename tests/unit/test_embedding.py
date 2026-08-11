from unittest.mock import patch

from omnifile.modules.embedding.infrastructure.local_embedding import LocalEmbeddingService


class _FakeVector:
    # REVIEW FIX (#11): stand-in for a model output vector (no numpy / real model needed)
    def __init__(self, data):
        self._data = data

    def tolist(self):
        return self._data


def test_local_embedding_generation():
    # REVIEW FIX (#11): mock SentenceTransformer so the test is hermetic (no downloads / network).
    # Patched at its source (sentence_transformers.SentenceTransformer), not as a
    # local_embedding module attribute: the import now lives inside _load() (deferred to the
    # background thread, see local_embedding.py) rather than at module level, so there is no
    # such attribute to patch there anymore.
    with patch("sentence_transformers.SentenceTransformer") as MockST:
        MockST.return_value.encode.return_value = [_FakeVector([0.1, 0.2, 0.3])]

        service = LocalEmbeddingService("dummy-model")
        result = service.embed(
            [{"chunk_id": "chunk_001", "text": "we need a vacation"}],
            "job_001",
        )

    assert len(result) == 1
    assert result[0].job_id == "job_001"
    assert result[0].chunk_id == "chunk_001"
    assert result[0].vector == [0.1, 0.2, 0.3]
