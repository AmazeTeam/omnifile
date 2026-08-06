# WORKER ORCHESTRATOR

## Purpose

The Worker Orchestrator manages the execution of indexing pipeline stages by coordinating workers and enabling concurrent processing.

---

## Responsibilities

* Creating, managing, and shutting down workers for indexing tasks.
* Dynamic resource (threads) allocation / freeing
* Assigning tasks to available workers.
* Controlling concurrent execution of pipeline stages.
* Tracking worker execution state and ensuring unused resources are released
* Handling worker failures.

---

## Worker Model

Each worker is responsible for executing a specific indexing task. Multiple workers can operate concurrently to improve indexing performance and efficiently process large numbers of files.

Workers execute pipeline stages independently while following the contracts defined by each stage.

---

## Admission control (pause / resume)

Before each `run_once()`, a worker asks the **`AdmissionGate`**
(`application/admission.py`) whether it may claim its next unit of work. Today
that answer is binary and global — running or paused — but the seam is the
point: a real scheduler (priorities, per-source ordering, concurrency caps,
time windows) replaces the body of that decision without touching the
orchestrator, the stage workers, or the discovery producer, because they
already *ask* rather than assume.

One gate instance is created by the factory and shared by the producer, the
orchestrator and the engine. Sharing is not incidental — a gate constructed
per-collaborator would leave `engine.pause()` closing a gate nothing reads.

**Pause is drain-safe by construction.** The gate is consulted *before*
claiming, never during, so a `run_once()` already underway always completes. It
is therefore impossible for a pause to abandon a job mid-stage, tear a write,
or strand a row in a `*-ing` state needing recovery — which is precisely what
makes it safe to expose as a user-facing button. Pause stops the pipeline
*taking on* new work; it does not interrupt work in flight.

Distinct from `stop()`: threads stay alive and no job state changes, so
resuming is instant and needs no recovery pass. Discovery honours the same
gate, so a paused run stops enqueuing rather than racing ahead filling the
queue with work nothing may claim. Both the worker loop and the discovery loop
use a *bounded* wait on the gate, so a stop issued while paused still takes
effect promptly.

Pinned by `tests/unit/test_admission.py`, including the drain-safety guarantee
and stop-while-paused.

---

## Interfaces

**Input**
* Indexing task.
* Worker configuration.

**Output**
* Task execution results.
* Worker status and execution information.

---

## Constraints

* The orchestrator manages execution, not business logic.
* Pipeline stages remain independent of worker implementation.
* The number and configuration of workers can change without modifying pipeline stages.
* Long-running tasks should not block unrelated indexing tasks thanks to concurrency.
