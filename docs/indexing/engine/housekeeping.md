# HOUSEKEEPING

## Purpose

The Housekeeping functionality maintains the health and cleanliness of the Indexing component by performing periodic maintenance operations and handling files that fail in any stage of the pipeline.

---

## Responsibilities

* Cleaning temporary buffers from the obsolete data (aftifacts of files that finished the pipeline).
* Applying recovery policy for stuck/failed files in any of the pipeline stages, including images
  stuck mid-analysis and documents parked waiting on their images.
* Removing the scratch image files of a job once it is done.

---

## Execution Model

Housekeeping runs independently from the indexing pipeline stages and is triggered periodically or when required by the Indexing Engine.

The same recovery — including for the image pipeline — also runs immediately whenever a new
indexing engine starts, so a stopped-and-resumed run recovers without depending on the periodic
sweep having run at all (see `docs/image_indexing.md`'s "Resume after a restart").

---

## Interfaces

**Input**

* Indexing buffers state.
* Recovery and cleanup policies (configuration).

**Output**

* Cleaned indexing buffers.
* Maintenance status and monitoring data about the failed files.

---

## Constraints

* Housekeeping does not perform document processing.
* Housekeeping does not modify successfully persisted knowledge.
* Cleanup operations must not interrupt active indexing tasks.
* Maintenance rules should be configurable and extensible.
