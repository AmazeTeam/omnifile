
from dataclasses import dataclass, field
from typing import List


@dataclass
class ExtractionResult:
    content: str
    extraction_method: str
    success: bool
    warnings: List[str] = field(default_factory=list)