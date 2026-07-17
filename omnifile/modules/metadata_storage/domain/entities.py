from dataclasses import dataclass
from datetime import datetime

from omnifile.modules.shared.schemas import BasicMetadata, InferredMetadata


@dataclass
class MetadataRecord:
    job_id: str
    basic: BasicMetadata
    inferred: InferredMetadata
    created_at: datetime
    updated_at: datetime
