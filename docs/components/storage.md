# STORAGE

## Purpose

The Storage component persists and manages all data produced and consumed by OmniFile. It provides a unified interface for storing, retrieving, updating, and deleting system artifacts while abstracting the underlying storage technologies.

---

## Responsibilities

* Persisting document metadata.
* Persisting embeddings.
* Managing document and indexing state.
* Providing efficient access to stored data.
* Abstracting relational and vector storage implementations.

---

## Two Databases
The storage component keeps its data in two databases:
* Metadata database: for any non-vector data learned about the files
* Vector database: for the embeddings of the indexed files


---

## Interfaces

**Input**
* Read and write requests from other components.

**Output**
* Stored artifacts (files' metadata & vector embeddings).

---

## Constraints

* Storage implementations are abstracted behind well-defined interfaces.
* Data consistency is maintained across storage backends.
* Thanks to the ports and adapters architecture, storage technologies are replaceable without the functinoality of other components talking to the storage components.
* The component does not perform document processing or retrieval logic.
