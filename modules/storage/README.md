# Storage Module: Complete Guide

This document provides a comprehensive overview of the `storage` module, its architecture, components, data flow, and testing instructions. It is designed to help the engineering team understand the persistence layer and how to interact with it.

---

## 1. Module Purpose

The `storage` module is responsible **ONLY for persistence**. It is the final stage in the indexing pipeline (Discovery → Extraction → Chunking → Embedding → **Storage**).

It persists data across two specialized databases:
1. **SQLite (`metadata.db`)**: Stores relational metadata (Files, Chunks, and Embedding Records).
2. **FAISS (`index.faiss`)**: Stores dense vector embeddings for fast similarity search.

The module guarantees **atomicity and consistency** between these two databases. If an error occurs, either both databases successfully save the data, or neither does (preventing orphaned records).

---

## 2. Architecture Breakdown

The module follows **Clean Architecture** and **Domain-Driven Design (DDD)** principles, structured into four distinct layers:

### A. Domain Layer (`domain/entities.py`)
- **What it is:** Pure Python dataclasses representing the core business objects.
- **Components:** `FileMetadata`, `Chunk`, `EmbeddingRecord`.
- **Rules:** No dependencies on databases, ORMs, or external libraries.

### B. Contracts Layer (`contracts/`)
- **What it is:** Abstract Base Classes (Interfaces) that define how the application interacts with the storage layer without caring about the underlying implementation.
- **Components:** `IMetadataStore`, `IVectorStore`, `IUnitOfWork`.
- **Why it matters:** Allows us to swap SQLite for PostgreSQL or FAISS for Qdrant in the future without changing the application logic. It also makes mocking trivial for unit tests.

### C. Application Layer (`application/`)
- **What it is:** Orchestrates the persistence workflow.
- **`dtos.py (IndexingResult)`:** The Data Transfer Object that carries the complete result of the indexing pipeline (File, Chunks, Embeddings) into the storage module. It validates data shapes and lengths upon initialization.
- **`unit_of_work.py (UnitOfWork)`:** The heart of the transaction management. It ensures that SQLite and FAISS are committed atomically. If FAISS fails to save, it issues a compensating rollback to revert changes.
- **`services.py (StorageService)`:** The main entry point for the background workers. It abstracts the `UnitOfWork` away from the worker nodes.

### D. Infrastructure Layer (`infrastructure/`)
- **What it is:** The concrete implementations of the contracts using specific technologies (SQLAlchemy, FAISS).
- **`database.py`:** Configures the SQLAlchemy engine. Enables SQLite `WAL` mode for concurrent reads/writes and turns on Foreign Key enforcement.
- **`sqlite_model.py`:** SQLAlchemy ORM models. Maps tables with correct indexes, unique constraints, and relationships.
- **`mappers.py`:** Translates pure Domain Entities into ORM Models (and vice versa). Keeps the Domain layer clean of SQLAlchemy logic.
- **`sqlite_store.py`:** Implements `IMetadataStore`. Executes DB queries (inserts, selects, updates) using a provided SQLAlchemy session. It **never** commits on its own (the Unit of Work handles that).
- **`faiss_store.py`:** Implements `IVectorStore`. Manages the local FAISS index, ensuring thread safety via `RLock`, atomic disk saves via `os.replace`, and guarding against duplicate vector insertions.

---

## 3. Data Flow: What Goes In & What Comes Out

### Input (From the Worker Pipeline)
The worker passes an `IndexingResult` (DTO) into the `StorageService`:
- **Takes:** 
  - `file`: `FileMetadata`
  - `chunks`: `List[Chunk]`
  - `chunk_ids`: `numpy.ndarray` (IDs to assign to FAISS vectors)
  - `embeddings`: `numpy.ndarray` (2-D array of floats)
  - `embedding_model` & `vector_dimension`

### Processing (Inside `UnitOfWork.commit`)
1. **SQLite Phase**: 
   - Inserts `FileMetadata` (gets `file_id`).
   - Inserts `Chunks` linked to the `file_id` (gets `chunk_db_ids`).
   - Inserts `EmbeddingRecords` mapping the SQLite `chunk_db_ids` to the FAISS `chunk_ids`.
   - **Commits the SQLite transaction.**
2. **FAISS Phase**: 
   - Adds the `embeddings` and `chunk_ids` to the in-memory FAISS index.
   - Saves the index to disk automatically.
   - *(If FAISS fails, it removes the in-memory vectors and logs a CRITICAL alert).*

### Output
- **Returns:** The generated `file_id` (Integer).
- **Side Effects:** `data/metadata.db` and `data/faiss/index.faiss` are updated on disk.

---

## 4. How to Run and Test Locally

The module is covered by a robust test suite (63/63 passing tests) that runs entirely in-memory and in temporary directories (no real files are affected).

### Step 1: Install Dependencies
Ensure your environment has the required packages installed:
```bash
pip install -r requirements.txt
pip install pytest
```
*(Note: If you face issues with numpy/python versions, ensure `requirements.txt` has relaxed versions like `numpy` instead of strict pins).*

### Step 2: Run the Unit Tests
To execute the test suite and verify everything is working, run from the project root:
```bash
python -m pytest tests/unit/test_mappers.py tests/unit/test_sqlite_store.py tests/unit/test_faiss_store.py tests/unit/test_storage_unit_of_work.py -v
```

### Step 3: Integrating with the Worker
To use this module in your actual pipeline worker, initialize it like this:

```python
from modules.storage.infrastructure.database import create_default_engine, build_session_factory
from modules.storage.infrastructure.faiss_store import FaissStore
from modules.storage.application.unit_of_work import UnitOfWork
from modules.storage.application.services import StorageService

# 1. Setup Infrastructure
engine = create_default_engine(data_dir="data")
session_factory = build_session_factory(engine)
vector_store = FaissStore(dimension=384, index_dir="data/faiss", embedding_model="text-embedding-3-small")

# 2. Setup Application
uow = UnitOfWork(session_factory=session_factory, vector_store=vector_store)
storage_service = StorageService(unit_of_work=uow)

# 3. Save a pipeline result
file_id = storage_service.store(indexing_result_dto)
print(f"Successfully saved file with ID: {file_id}")
```
