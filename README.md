# Persistent Priority Queue — SDE Assignment

A dependency-free **persistent double-ended priority queue** implemented in Python using two binary heaps and file-based JSON storage.

The assignment requires the primary implementation to be named `module.<extension>`; the implementation is therefore in **`module.py`**.

<p align="center">
  <img src="docs/architecture.svg" alt="Persistent Priority Queue architecture diagram" width="100%" />
</p>

## Submission compliance

| Assignment requirement | Implementation |
|---|---|
| `insert` | `PersistentPriorityQueue.insert()` |
| `extract_min` | `PersistentPriorityQueue.extract_min()` |
| `extract_max` | `PersistentPriorityQueue.extract_max()` |
| `peek` | `PersistentPriorityQueue.peek("min" \| "max")` |
| `update` | `PersistentPriorityQueue.update()` |
| `delete` | `PersistentPriorityQueue.delete()` |
| `is_empty` | `PersistentPriorityQueue.is_empty()` |
| Persistent state | JSON file-based storage |
| Main file name | `module.py` |
| Allowed language | Python |
| Setup instructions | This `README.md` |

## Design

The queue keeps four main pieces of state:

1. **Min-heap** — efficient access to the smallest numeric priority.
2. **Max-heap** — efficient access to the largest numeric priority.
3. **Active-entry dictionary** — maps each generated item ID to the current value, priority, insertion sequence and version.
4. **JSON persistence layer** — stores all active entries and restores them when a new queue instance starts.

A single binary heap is ideal for one extreme, not both. A min-heap makes `extract_min` efficient but does not make `extract_max` efficient. Maintaining both a min-heap and max-heap makes both operations efficient while keeping the implementation easy to reason about.

### Update and delete strategy: lazy invalidation

Searching through a heap to update or delete an arbitrary item would be expensive. Instead:

- Every item has a `version`.
- Updating its priority increments the version and pushes a fresh node into both heaps.
- Deleting an item removes it from the active-entry dictionary.
- Old heap nodes are considered stale and are discarded when they reach the top of a heap.

This avoids scanning a heap for every update or delete.

### Persistence strategy

Every mutating operation (`insert`, `extract_*`, `update`, `delete`) saves the active state.

The save is performed atomically:

```text
current in-memory state
        |
        v
write temporary JSON file
        |
        v
flush + fsync
        |
        v
os.replace(temp, storage_file)
```

Writing to a temporary file first prevents a partially written destination file from being exposed if a normal write fails midway.

When a queue object is created, the JSON file is loaded and both heaps are rebuilt from the active entries.

## API behavior

```python
from module import PersistentPriorityQueue

q = PersistentPriorityQueue("queue.json")

job_a = q.insert("send email", 20)
job_b = q.insert("process payment", 5)
job_c = q.insert("generate report", 50)

print(q.peek())        # same as peek("min")
print(q.peek("max"))

q.update(job_a, priority=1)
q.update(job_b, value="process payment safely")

print(q.extract_min())
print(q.extract_max())

q.delete(job_b)
print(q.is_empty())
```

`insert()` returns a UUID string. That ID is used for `update()` and `delete()`.

Returned items have this shape:

```python
{
    "id": "<uuid>",
    "value": "send email",
    "priority": 20
}
```

### Operation semantics

- **Priority must be a finite `int` or `float`.**
- Smaller numeric values are returned by `extract_min`; larger numeric values are returned by `extract_max`.
- `peek()` defaults to the minimum item; use `peek("max")` for the maximum.
- `extract_min()`, `extract_max()` and `peek()` return `None` for an empty queue.
- `update()` and `delete()` return `False` if the supplied item ID does not exist.
- Values must be JSON-serializable because the queue is persisted as JSON.
- Equal priorities are **stable**: items inserted earlier are extracted earlier.

## Complexity

Let `n` be the number of active items.

| Operation | In-memory data-structure cost |
|---|---:|
| `insert` | `O(log n)` |
| `peek("min")` / `peek("max")` | amortized `O(log n)` during stale-node cleanup; `O(1)` when the top is current |
| `extract_min` / `extract_max` | amortized `O(log n)` |
| `update` priority | `O(log n)` |
| `update` value only | `O(1)` |
| `delete` | `O(1)` |
| `is_empty` | `O(1)` |

The JSON backend writes the complete active state after each mutation, so the persistence portion of a mutation is **`O(n)` in stored data size**. This is a deliberate trade-off for a small, portable, dependency-free assignment.

For a high-throughput production system, PostgreSQL transactions, an append-only journal/WAL, batching or another storage engine would be more appropriate.

## Requirements

- Python **3.9+**
- No third-party packages

## Run

No installation step is needed.

### Demo

```bash
python module.py
```

This uses `demo_queue.json` in the current directory. The file is runtime data and is intentionally ignored by Git.

### Tests

```bash
python -m unittest -v
```

The test suite covers the required operations plus persistence, stable ordering, updates, deleted/stale entries and invalid input.

## Real-world priority queue use cases

- **Operating-system scheduling** — selecting processes or tasks according to priority.
- **Background job processing** — handling urgent jobs before lower-priority work.
- **Shortest-path algorithms** — Dijkstra's algorithm and A* repeatedly select the best candidate.
- **Event simulation** — processing events in timestamp/priority order.
- **Network traffic management** — prioritizing packets or requests according to QoS rules.
- **Incident/support systems** — processing critical incidents ahead of routine requests.

## Project structure

```text
persistent-priority-queue/
├── module.py               # Main implementation required by the assignment
├── test_module.py          # Automated tests
├── README.md               # Design, usage and interview notes
├── docs/
│   └── architecture.svg    # Architecture diagram used in this README
└── .gitignore
```

![Priority Queue Test Results](docs/test-results.png)

## Why this implementation?

Common priority-queue implementations include:

- binary heap;
- balanced binary search tree / ordered multiset;
- min-max heap or interval heap;
- database-backed ordered rows.

A normal binary heap is simple and efficient but optimized for only one extreme. Because this challenge explicitly asks for both `extract_min` and `extract_max`, the two-heap approach gives a straightforward solution with efficient min/max access.

The dictionary provides direct lookup by item ID for update/delete operations, and version numbers make lazy invalidation possible.

## Trade-offs and production considerations

This implementation is designed for correctness, clarity and interview discussion rather than maximum write throughput.

Important trade-offs:

- Repeated priority updates can temporarily leave stale nodes inside the heaps; they are removed lazily.
- JSON persistence rewrites the active state after every mutation.
- The `threading.RLock` protects operations within one queue instance, but the JSON backend is **not intended for multiple independent processes writing the same file concurrently**.

For multi-process or distributed use, a relational database such as PostgreSQL with transactions and appropriate indexes would be a stronger storage choice.

## Interview discussion summary

If asked to explain the solution briefly:

> I used two heaps because the assignment requires efficient access to both the minimum and maximum priority. A dictionary stores the current version of each item, and heap entries carry version numbers so updates and deletes can use lazy invalidation instead of scanning a heap. Active state is persisted to JSON after mutations using a temporary file followed by `os.replace`, and the heaps are rebuilt from persisted active entries on startup.
