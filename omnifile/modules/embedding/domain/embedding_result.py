from dataclasses import dataclass


@dataclass
class EmbeddingResult:
    vector: list[float]
    job_id: str
    chunk_id: str