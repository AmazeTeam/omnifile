
from services.extraction_service import ExtractionService


def main():

    service = ExtractionService()

    file_path = r"path"

    result = service.extract_file(file_path)

    if result.success:

        print("Extraction Successful")
        print("-" * 50)

        print(result.content[:1000])

    else:

        print("Extraction Failed")

        for warning in result.warnings:
            print(warning)


if __name__ == "__main__":
    main()