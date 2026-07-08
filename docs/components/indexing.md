# INDEXING

## Purpose

The Indexing engine component transforms raw files into searchable knowledge that can be efficiently retrieved by the Retrieval Engine.

---

## Responsibilities

Core Resonibilities:
* Discovering and ingesting supported files.
* Extracting textual, visual, and structural information.
* Processing extracted content into retrieval-friendly representations.
* Generating embeddings.
* Persisting indexing artifacts.
* Maintaining indexing state throughout the document lifecycle.

Indexing Management Responsibilities
* Reporting indexing progress and status for monitoring.
* Index selectively (specific file types / specific folders)
* Work recursively on folders
* Pausing and resuming the indexing process
* Scheduling the indexing process for specfic time (e.g. Everyday 3AM to 5AM until done)

---

## Pipeline

Every file progresses through the following logical stages:

```text
Discovery
    ↓
Content Extraction
    ↓
Content Processing
    ↓
Embedding
    ↓
Persistence
```

The implementation of each stage is documented separately.

---

## Produced Artifacts

The indexing process may produce one or more of the following artifacts:

* Document metadata.
* Extracted content.
* Content chunks.
* Images and visual descriptions.
* Embeddings.
* Search indexes.
* Processing metadata and status.

---

## Interfaces

**Input**

* Files from supported sources.
* Indexing requests.

**Output**

* Searchable knowledge persisted in the storage subsystem.
* Processing status and indexing metadata.

---

## Constraints

* Processing stages are independent and composable.
* The component supports both text and image indexing.
* Indexing operations are resumable and idempotent.
* Long-running tasks such as extraction, embedding, and sotring execute asynchronously.
* New processing capabilities are added through extensible components rather than modifying existing behavior.
