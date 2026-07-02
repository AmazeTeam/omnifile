from pathlib import Path

import numpy as np

from omnifile.modules.storage.infrastructure.vectore_store_repo import FaissStore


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

    ids = np.array([1, 2, 3, 4, 5], dtype=np.int64)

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

    # ---------------------------------------------------
    # Save
    # ---------------------------------------------------

    print("\nSaving index...")

    store.save()

    print("Saved successfully!")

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

    new_store.remove(np.array([1], dtype=np.int64))

    print(f"Vectors left : {len(new_store)}")

    # ---------------------------------------------------
    # Save Again
    # ---------------------------------------------------

    new_store.save()

    print("\nEverything works successfully [OK]")


if __name__ == "__main__":
    main()