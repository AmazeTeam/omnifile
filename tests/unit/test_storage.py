from langchain_community.document_loaders import bigquery
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))

import numpy as np

from modules.storage.infrastructure.faiss_store import FaissStore


def main():
    print("=" * 60)
    print("Creating FAISS Store...")
    print("=" * 60)

    store = FaissStore(
        dimension=384,
        index_dir=Path("data/faiss"),
        embedding_model="all-MiniLM-L6-v2",
    )

    print(store)

    # ---------------------------------------------------
    # Create Dummy Data
    # ---------------------------------------------------

    np.random.seed(42)

    ids = np.array([50, 60, 70, 80, 90], dtype=np.int64)

    embeddings = np.random.rand(5, 384).astype(np.float32)

    print("\nAdding vectors...")

    store.add(ids, embeddings)

    print(f"Vectors in index : {len(store)}")

    # ---------------------------------------------------
    # Search
    # ---------------------------------------------------

    print("\nSearching...")

    query = embeddings[0]

    found_ids, scores = store.search(
        query_embedding=query,
        top_k=3,
    )

    print("Returned IDs :", found_ids)
    print("Scores       :", scores)

    print("\nSaving VectorDB")
    store.save()
    print("\nSuccefully Saved")

    # ---------------------------------------------------
    # Load Again
    # ---------------------------------------------------

    print("\nLoading another instance...")

    new_store = FaissStore(
        dimension=384,
        index_dir=Path("data/faiss"),
        embedding_model="all-MiniLM-L6-v2",
    )

    print(f"Loaded vectors : {len(new_store)}")

    # ---------------------------------------------------
    # Search Again
    # ---------------------------------------------------

    print("\nSearching after reload...")
    query = np.random.rand(384).astype(np.float32)  
    found_ids, scores = new_store.search(
        query_embedding=query,
        top_k=3,
    )

    print("Returned IDs :", found_ids)
    print("Scores       :", scores)

    # ---------------------------------------------------
    # Remove
    # ---------------------------------------------------

    print("\nRemoving ID = 1")

    new_store.remove(np.array([10], dtype=np.int64))

    print(f"Vectors left : {len(new_store)}")

    # ---------------------------------------------------
    # Save Again
    # ---------------------------------------------------

    new_store.save()

    print("\nEverything works successfully ✅")


if __name__ == "__main__":
    main()