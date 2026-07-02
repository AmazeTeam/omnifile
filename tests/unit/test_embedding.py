from omnifile.modules.embedding.infrastructure.local_embedding import LocalEmbeddingService


def test_embedding_generation():

    service = LocalEmbeddingService(
        "BAAI/bge-small-en-v1.5"
    )

    result = service.embed(
    [
        {
            "chunk_id": "chunk_001",
            "text": "we need a vacation"
        }
    ],
    "job_001"
)

    print(result)

    assert len(result) == 1
    assert result[0].job_id == "job_001"
    assert result[0].chunk_id == "chunk_001"
    assert len(result[0].vector) > 0


test_embedding_generation()