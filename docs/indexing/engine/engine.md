The Indexing Engine owns the pipeline execution.
It contains the five processing stages.
It uses workers to execute stages asynchronously.
A scheduler controls periodic and requested indexing tasks.
Housekeeping performs maintenance operations.

# INDEXING ENGINE

## Purpose

The Indexing Engine orchestrates the complete indexing process by managing pipeline execution, worker coordination, and maintenance operations.

---

## Structure

The Indexing Engine consists of three main parts:

* **Pipeline** — Processes files through the indexing stages:

  * Discovery
  * Extraction
  * Content Processing
  * Image Analysis
  * Embedding
  * Persistence

* **Worker Orchestrator** — Manages execution of pipeline tasks by coordinating multiple workers and enabling concurrent processing.

* **Housekeeping** — Performs periodic maintenance operations to keep the indexing environment clean and consistent.

---

## Execution Model

The Indexing Engine receives indexing requests and coordinates their execution through the Worker Orchestrator.

Pipeline stages are executed by workers according to their responsibilities, while Housekeeping operates independently to maintain the indexing environment.

---

## Constraints

* Pipeline stages remain independent and composable.
* Worker management is separated from indexing logic.
* Maintenance operations are separated from normal indexing execution.
