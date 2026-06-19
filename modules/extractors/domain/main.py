from .. import PDFExtractor, Chunker

e = PDFExtractor()
text = e.extract(r'C:\\Users\\ahmed\\OneDrive\\Documents\\Job Seeking\\Resumes\Ahmed_Aboalesaad.pdf')
chunker = Chunker()
result = chunker.chunk(text)

print(len(result))
