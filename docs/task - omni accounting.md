# Implement Omni Usage Counting and License-Based Indexing Limits in OmniFile

I want you to implement an **Omni usage accounting and licensing system** in OmniFile.

Before writing code, inspect the existing architecture, especially:

* indexing pipeline and workers
* extraction/chunking
* image extraction/analysis
* embedding/indexing flow
* database models and repositories
* API structure
* configuration system
* how indexing jobs/files are currently tracked

Do **not** redesign existing architecture unnecessarily. Integrate this feature into the current ports-and-adapters architecture and follow the project's existing conventions.

---

## 1. Omni Usage Model

An **Omni** is the unit used to measure how much indexing capacity a user consumes.

For now, the rules are:

* **Every text chunk = 1 Omni**
* **Every image processed/indexed = 2 Omnis**

So, for example:

```text
Document:
    10 chunks
    3 meaningful images

Cost:
    10 × 1 + 3 × 2 = 16 Omnis
```

The system should calculate the expected Omni cost of a file based on its extracted content.

### Important

Do NOT calculate Omnis simply from file size.

The actual cost is determined by the content produced by the extraction pipeline:

```text
file
  ↓
extraction
  ↓
chunks + images
  ↓
Omni cost calculation
```

This means a 20 MB text-heavy document and a 20 MB image-heavy document may consume very different numbers of Omnis.

---

# 2. Omni Accounting

Introduce a central domain/service responsible for calculating and recording Omni consumption.

Avoid scattering calculations such as:

```python
omnis += 1
```

throughout workers.

Instead, have one clear place defining the pricing rules.

For example, conceptually:

```python
OmniCost =

    number_of_chunks * 1
    +
    number_of_images * 2
```

Keep these values configurable/extensible so that the pricing model can be changed later.

For example:

```text
chunk_cost = 1
image_cost = 2
```

Do not hard-code these values in multiple places.

---

# 3. License / Omni Quota

Introduce a licensing mechanism that gives a user a maximum number of Omnis they are allowed to consume.

A license should at minimum contain:

```text
license
    id
    omni_limit
    omnis_consumed
    created_at
    expires_at (if appropriate)
```

The exact fields should be adapted to the existing architecture.

The system must be able to answer:

```text
How many Omnis is this user allowed to consume?
How many have they consumed?
How many remain?
```

For example:

```text
License:
    limit = 10,000

Usage:
    consumed = 7,350

Remaining:
    2,650
```

---

# 4. Prevent Indexing When the License Is Exceeded

The most important requirement:

**OmniFile must never knowingly start indexing content that would exceed the user's Omni allowance.**

After extraction/chunk discovery, calculate the file's Omni cost.

Example:

```text
Remaining license allowance = 100 Omnis

File:
    80 chunks
    15 images

Cost:
    80 + (15 × 2)
    = 110 Omnis

Result:
    Do NOT index the file.
```

The file should be rejected/skipped cleanly and the user should receive an appropriate reason such as:

```text
Insufficient Omni allowance
```

---

# 5. Avoid Partial Consumption

Be careful with the indexing pipeline.

Do not allow this situation:

```text
License has 100 Omnis remaining

File costs 120 Omnis

→ first 100 Omnis are consumed
→ part of the file gets indexed
→ indexing stops halfway
```

The desired behavior is:

```text
calculate cost
    ↓
check allowance
    ↓
if insufficient → don't start indexing
    ↓
if sufficient → reserve/consume the required Omnis
    ↓
index the file
```

Ideally, the Omni reservation/consumption and file indexing state should be designed so that failures do not cause incorrect accounting.

Think carefully about concurrency: **multiple files may be indexed simultaneously**, so two workers must not both see the same remaining allowance and overspend it.

Use an appropriate transactional/locking/atomic mechanism in the database.

---

# 6. When Should Omnis Be Charged?

The Omni cost can only be known after extraction/chunking/image discovery.

Therefore, integrate the quota check at the appropriate point in the indexing pipeline:

```text
File discovered
      ↓
Extract content
      ↓
Create chunks / discover images
      ↓
Calculate Omni cost
      ↓
Check/reserve license allowance
      ↓
 ┌───────────────┐
 │ enough Omnis? │
 └───────┬───────┘
         │
    yes  │  no
         │
         ↓
     Index file       Skip/reject file
```

Do not charge Omnis for a file that is rejected because the user does not have enough allowance.

Also consider what should happen if indexing fails after Omnis have been reserved. The implementation should avoid permanently charging the user for work that was never successfully completed, or otherwise make the accounting semantics explicit and consistent.
- So, if a file indexing failed twice and succeeded in the third time, the Omnis cost should be charged only once.
---

# 7. Usage Tracking

Store in the each file's metadata how much chunks of text and how many images it contains.

This should allow calculating some statistics in the library for each indexed folder such as calculating
* How many Omnis has this folder consumed?
* How much of the consumed Omnis were for text and how much for images?
* How many were consumed by a particular file?
* Which files consumed the most Omnis?

The aggregate consumed value may be cached on the license for efficiency, but the usage records should remain the source of auditability.

---

# 8. Re-indexing / File Updates

Take the existing OmniFile file-tracking mechanism into account.

A file should **not continuously consume new Omnis simply because the system re-processes the same unchanged content**.

For example:

```text
File A
→ indexed
→ costs 50 Omnis

Later:
→ indexing worker runs again
→ content hasn't changed
```

This should not automatically charge another 50 Omnis.

However, if the file's content changes and OmniFile determines that it needs to be re-indexed, carefully define the behavior.

Prefer accounting for **new indexing work**, while ensuring the implementation doesn't accidentally double-charge during retries or duplicate processing.

Refer to the file tracking and reindexing plicies documented in the docs/ folder.

---

# 9. API

Add whatever API endpoints are appropriate for managing and inspecting licensing/Omni usage.

At minimum I want the application to be able to retrieve something conceptually like:

```json
{
    "omniLimit": 10000,
    "omnisConsumed": 7350
}
```


- Follow the existing API conventions.
- Do not introduce unnecessary endpoints if the current architecture already provides an appropriate mechanism.
- Do not code anything related to license creation. License creation is done on another platform.
- But implement a mechansim to verify that a license is valid (I suggest using public and private API keys and using encryption to verify)

---

# 10. License Enforcement

The license must be enforced **server-side**.

Do not rely on the client/UI to prevent indexing.

Even if a client requests:

```text
"index these 50 files"
```

the backend must enforce the Omni allowance.

---

# 11. Configuration

Make the Omni pricing rules configurable:

```text
chunk = 1 Omni
image = 2 Omnis
```

Use the project's existing configuration mechanism.

Do not introduce a completely separate configuration system.

The architecture should make it easy to later change this to something like:

```text
chunk = 2
image = 5
```

without changing the indexing workers.

---

# 12. Failure and Concurrency Requirements

Pay particular attention to:

### Concurrent indexing

Two indexing jobs must not be able to overspend the license.

Example:

```text
Remaining = 100 Omnis

Job A needs 80
Job B needs 70

A + B = 150
```

The system must allow only one of them to reserve enough capacity, not both.

### Retries

A failed/retried job must not accidentally consume Omnis multiple times.

### Transactionality

Use the existing database transaction patterns where possible.

---

# 13. Tests

Add comprehensive tests for at least:

### Omni calculation

```text
0 chunks, 0 images → 0
10 chunks, 0 images → 10
0 chunks, 5 images → 10
10 chunks, 5 images → 20
```

### License

```text
limit = 100
consumed = 50
remaining = 50
```

### Insufficient allowance

```text
remaining = 10
file cost = 11
→ file must not be indexed
→ no Omnis consumed
```

### Exact allowance

```text
remaining = 10
file cost = 10
→ indexing allowed
→ 10 Omnis consumed
→ remaining = 0
```

### Concurrent jobs

Verify that concurrent indexing jobs cannot collectively exceed the license.

### Retry/idempotency

Verify that retrying the same indexing operation does not double-charge Omnis.

---

# 14. Implementation Approach

Before modifying code:

1. Inspect the existing indexing architecture.
2. Identify the exact point where chunks and images are known.
3. Identify how files/jobs/indexing states are persisted.
4. Identify the existing transaction/repository patterns.
5. Propose the smallest architectural change necessary.
6. Then implement it.

Keep the implementation consistent with OmniFile's existing **ports-and-adapters architecture**.

Do not introduce unnecessary abstractions or rewrite existing workers unless necessarily needed.

---

# 15. Deliverables

After implementation, provide:

1. Summary of the architecture changes.
2. Database/model changes.
3. API changes.
4. Where Omni calculation occurs in the indexing pipeline.
5. Tests added.
6. Any assumptions or decisions that need my review.

Most importantly, **inspect the existing code first and adapt this design to the actual OmniFile architecture rather than blindly implementing the examples above.**
