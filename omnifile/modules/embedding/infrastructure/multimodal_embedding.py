from omnifile.modules.embedding.contracts.embedding_service import MultimodalEmbeddingService
from omnifile.modules.embedding.domain.embedding_result import EmbeddingResult

from transformers import AutoProcessor, AutoModel
from PIL import Image
import torch


class LocalMultimodalEmbeddingService(MultimodalEmbeddingService):

    def __init__(self, model_name, device="cpu"):
        self.device = device

        self.processor = AutoProcessor.from_pretrained(
            model_name
        )

        self.model = AutoModel.from_pretrained(
            model_name
        ).to(device)

    def embed_text(self, chunks: list[dict], job_id: str) -> list[EmbeddingResult]:

        texts = [chunk["text"] for chunk in chunks]

        inputs = self.processor(
            text=texts,
            return_tensors="pt",
            padding=True
        )

        with torch.no_grad():
            vectors = self.model.get_text_features(**inputs)

        vectors = vectors.cpu().numpy()

        return [
            EmbeddingResult(
                vector=vector.tolist(),
                job_id=job_id,
                chunk_id=chunk["chunk_id"]
            )
            for chunk, vector in zip(chunks, vectors)
        ]



    def embed_image(self, items: list[dict], job_id: str) -> list[EmbeddingResult]:

        images = [
            Image.open(item["path"])
            for item in items
        ]

        inputs = self.processor(
            images=images,
            return_tensors="pt"
        )

        with torch.no_grad():
            vectors = self.model.get_image_features(**inputs)

        vectors = vectors.cpu().numpy()

        return [
            EmbeddingResult(
                vector=vector.tolist(),
                job_id=job_id,
                chunk_id=item["chunk_id"]
            )
            for item, vector in zip(items, vectors)
        ]