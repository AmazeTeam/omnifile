from omnifile.modules.embedding.contracts.embedding_service import (
    MultimodalEmbeddingService
)

from omnifile.modules.embedding.domain.embedding_result import (
    EmbeddingResult
)

from transformers import CLIPProcessor, CLIPModel
from PIL import Image
import torch


class CLIPEmbeddingService(MultimodalEmbeddingService):

    def __init__(
        self,
        model_name: str = "openai/clip-vit-base-patch32",
        device: str = "cpu"
    ):

        self.device = device

        self.processor = CLIPProcessor.from_pretrained(
            model_name
        )

        self.model = CLIPModel.from_pretrained(
            model_name
        ).to(device)

        self.model.eval()


    def embed_text(
        self,
        chunks: list[dict],
        job_id: str
    ) -> list[EmbeddingResult]:


        texts = [
            chunk["text"]
            for chunk in chunks
        ]


        inputs = self.processor(
            text=texts,
            return_tensors="pt",
            padding=True,
            truncation=True
        )


        inputs = {
            key: value.to(self.device)
            for key, value in inputs.items()
        }


        with torch.no_grad():

            outputs = self.model.get_text_features(**inputs)

        vectors = outputs.detach().cpu().numpy()  # REVIEW FIX (#10): get_*_features returns the tensor directly (no .pooler_output)

        return [
            EmbeddingResult(
                vector=vector.tolist(),
                job_id=job_id,
                chunk_id=chunk["chunk_id"]
            )

            for chunk, vector in zip(
                chunks,
                vectors
            )
        ]



    def embed_image(
        self,
        items: list[dict],
        job_id: str
    ) -> list[EmbeddingResult]:


        images = [
            Image.open(item["path"]).convert("RGB")
            for item in items
        ]


        inputs = self.processor(
            images=images,
            return_tensors="pt"
        )


        inputs = {
            key: value.to(self.device)
            for key, value in inputs.items()
        }


        with torch.no_grad():

            outputs = self.model.get_image_features(**inputs)


        vectors = outputs.detach().cpu().numpy()  # REVIEW FIX (#10): get_*_features returns the tensor directly (no .pooler_output)


        return [
            EmbeddingResult(
                vector=vector.tolist(),
                job_id=job_id,
                chunk_id=item["chunk_id"]
            )

            for item, vector in zip(
                items,
                vectors
            )
        ]