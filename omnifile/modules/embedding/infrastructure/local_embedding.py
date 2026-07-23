from sentence_transformers import SentenceTransformer

from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
from omnifile.modules.shared.schemas import EmbeddingResult

class LocalEmbeddingService(EmbeddingService):

    def __init__(self, model_name: str):
        self.model_name = model_name
        self.model = SentenceTransformer(model_name)


    def embed(self, 
              chunks: list[dict], 
              job_id: str) -> list[EmbeddingResult]:

        texts = [chunk["text"] for chunk in chunks]

        vectors = self.model.encode(texts)

        return [
            EmbeddingResult(
                vector=vector.tolist(),
                job_id=job_id,
                chunk_id=chunk["chunk_id"]
            )
            for chunk, vector in zip(chunks, vectors)
        ]