from abc import ABC, abstractmethod
from pathlib import Path

from .contracts.extractor import Extractor
from .infrastructure.pdf import PDFExtractor
from .infrastructure.ppt import PPTExtractor
from .infrastructure.docx import DOCXExtractor
from .infrastructure.chunker import Chunker
