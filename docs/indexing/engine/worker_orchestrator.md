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
