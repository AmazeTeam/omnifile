from .. import PDFExtractor, Chunker , DOCXExtractor , PPTExtractor

e = PDFExtractor()
text = e.extract(r'..\tests\assets\test_pdf.pdf')
chunker = Chunker()
result = chunker.chunk(text)
print(result)
print(len(result))

# e= DOCXExtractor()
# text = e.extract(r"D:\\215179\\proposal.docx")
# print(text)

# e = PPTExtractor()
# text = e.extract(r"C:\Users\ahmed\OneDrive\Desktop\English")
# chunker = Chunker()
# res = chunker.chunk(text)
# print(len(res))

