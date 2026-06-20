from abc import ABC, abstractmethod
from pathlib import Path
import os


from .contracts.extractor import Extractor
from .contracts.C_discoverer import Discoverer

from .infrastructure.pdf import PDFExtractor
from .infrastructure.ppt import PPTExtractor
from .infrastructure.docx import DOCXExtractor
from .infrastructure.chunker import Chunker
