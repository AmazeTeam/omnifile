from omnifile.modules.embedding.infrastructure.clip_embedding import CLIPEmbeddingService

def test_multimodal_embedding():

    service = CLIPEmbeddingService(
        "openai/clip-vit-base-patch32"
    )


    text_result = service.embed_text(
        [
            {
                "chunk_id": "chunk_001",
                "text": "a photo of a dog"
            }
        ],
        "job_001"
    )


    print(text_result)


    assert len(text_result) == 1
    assert text_result[0].job_id == "job_001"
    assert text_result[0].chunk_id == "chunk_001"
    assert len(text_result[0].vector) > 0

def test_image_embedding():

    service = CLIPEmbeddingService(
        "openai/clip-vit-base-patch32"
    )


    result = service.embed_image(
        [
            {
                "chunk_id": "image_001",
                "path": "tests/assets/test_image.PNG"
            }
        ],
        "job_001"
    )


    print(result)


    assert len(result) == 1
    assert len(result[0].vector) > 0

# test_multimodal_embedding()
test_image_embedding()