SUPPORTED_EXTENSIONS = {
    ".pdf": "PDFExtractor",
    ".docx": "DOCXExtractor",
    ".ppt": "PPTExtractor",
    ".pptx": "PPTExtractor",
    ".txt": "TextExtractor",   # REVIEW FIX (#9)
    ".md": "TextExtractor",    # REVIEW FIX (#9)
    ".csv": "TextExtractor",   # REVIEW FIX (#9)
}

# Search's file-type filter (the "extension" field in
# retrieval/domain/filter_registry.py's FILTER_REGISTRY). Lowercase,
# undotted -- the same form BasicMetadata.extension is stored in (discoverer.py:
# path.suffix.lower().lstrip('.')). Written out literally rather than
# derived from SUPPORTED_EXTENSIONS + text_indexing's image-extension set,
# so modules/shared never has to import from modules/text_indexing
# (dependencies point inward/across, not backward).
KNOWN_SEARCH_EXTENSIONS = {
    "pdf", "docx", "doc", "ppt", "pptx", "txt", "md", "csv",
    "jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff",
}

