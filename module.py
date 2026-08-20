"""
Persistent Priority Queue

A double-ended priority queue that supports min/max access and persists its
state to a JSON file. The implementation keeps two heaps in memory:
- min-heap for extract_min / minimum peek
- max-heap for extract_max / maximum peek

Updates use lazy invalidation through per-item versions, so changing a
priority does not require searching through a heap.
"""

from __future__ import annotations

import heapq
import json
import math
import os
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, Optional


_UNSET = object()


class PersistentPriorityQueue:
    """A persistent double-ended priority queue backed by a JSON file."""

    def __init__(self, storage_path: str = "priority_queue.json") -> None:
        self.storage_path = Path(storage_path)
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._min_heap = []
        self._max_heap = []
        self._next_sequence = 0
        self._lock = threading.RLock()
        self._load()


    def insert(self, value: Any, priority: float) -> str:
        """
        Insert a value with a numeric priority.

        Lower numeric priority is considered "smaller".
        Returns a unique item id that can later be used by update/delete.
        """
        self._validate_priority(priority)
        self._validate_json_value(value)

        with self._lock:
            item_id = str(uuid.uuid4())
            sequence = self._next_sequence
            self._next_sequence += 1

            entry = {
                "id": item_id,
                "value": value,
                "priority": priority,
                "sequence": sequence,
                "version": 0,
            }
            self._entries[item_id] = entry
            self._push_entry(entry)
            self._save()
            return item_id

    def extract_min(self) -> Optional[Dict[str, Any]]:
        """Remove and return the item with the smallest priority."""
        with self._lock:
            entry = self._pop_valid(self._min_heap, is_max=False)
            if entry is None:
                return None

            del self._entries[entry["id"]]
            self._save()
            return self._public_item(entry)

    def extract_max(self) -> Optional[Dict[str, Any]]:
        """Remove and return the item with the largest priority."""
        with self._lock:
            entry = self._pop_valid(self._max_heap, is_max=True)
            if entry is None:
                return None

            del self._entries[entry["id"]]
            self._save()
            return self._public_item(entry)

    def peek(self, which: str = "min") -> Optional[Dict[str, Any]]:
        """
        Return, without removing, an extreme item.

        which="min" (default) -> smallest priority
        which="max"           -> largest priority
        """
        if which not in {"min", "max"}:
            raise ValueError("peek(which=...) must be either 'min' or 'max'")

        with self._lock:
            if which == "min":
                entry = self._peek_valid(self._min_heap, is_max=False)
            else:
                entry = self._peek_valid(self._max_heap, is_max=True)

            return None if entry is None else self._public_item(entry)

    def update(
        self,
        item_id: str,
        priority: Optional[float] = None,
        value: Any = _UNSET,
    ) -> bool:
        """
        Update an existing item by id.

        Either priority, value, or both may be supplied.
        Returns False if the item does not exist, otherwise True.
        """
        if priority is None and value is _UNSET:
            raise ValueError("update requires a new priority and/or value")

        if priority is not None:
            self._validate_priority(priority)
        if value is not _UNSET:
            self._validate_json_value(value)

        with self._lock:
            entry = self._entries.get(item_id)
            if entry is None:
                return False

            priority_changed = (
                priority is not None and priority != entry["priority"]
            )

            if value is not _UNSET:
                entry["value"] = value

            if priority is not None:
                entry["priority"] = priority

            if priority_changed:
  
                entry["version"] += 1
                self._push_entry(entry)

            self._save()
            return True

    def delete(self, item_id: str) -> bool:
        """
        Delete an item by id.

        Heap nodes are lazily discarded when they reach the top.
        Returns True if an item was removed, otherwise False.
        """
        with self._lock:
            if item_id not in self._entries:
                return False

            del self._entries[item_id]
            self._save()
            return True

    def is_empty(self) -> bool:
        """Return True when the queue contains no active items."""
        with self._lock:
            return not self._entries


    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _push_entry(self, entry: Dict[str, Any]) -> None:
        item_id = entry["id"]
        priority = entry["priority"]
        sequence = entry["sequence"]
        version = entry["version"]

        heapq.heappush(
            self._min_heap,
            (priority, sequence, item_id, version),
        )
        heapq.heappush(
            self._max_heap,
            (-priority, sequence, item_id, version),
        )

    def _peek_valid(self, heap, is_max: bool) -> Optional[Dict[str, Any]]:
        while heap:
            stored_priority, _sequence, item_id, version = heap[0]
            entry = self._entries.get(item_id)

            if entry is None:
                heapq.heappop(heap)
                continue

            current_priority = -stored_priority if is_max else stored_priority
            if (
                version != entry["version"]
                or current_priority != entry["priority"]
            ):
                heapq.heappop(heap)
                continue

            return entry

        return None

    def _pop_valid(self, heap, is_max: bool) -> Optional[Dict[str, Any]]:
        entry = self._peek_valid(heap, is_max=is_max)
        if entry is None:
            return None

        heapq.heappop(heap)
        return entry


    def _load(self) -> None:
        """Load persisted state and rebuild both heaps."""
        with self._lock:
            if not self.storage_path.exists():
                return

            try:
                raw = self.storage_path.read_text(encoding="utf-8")
                if not raw.strip():
                    return
                data = json.loads(raw)
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(
                    f"Could not load queue storage '{self.storage_path}': {exc}"
                ) from exc

            entries = data.get("entries", [])
            next_sequence = data.get("next_sequence", 0)

            if not isinstance(entries, list) or not isinstance(next_sequence, int):
                raise ValueError("Invalid persistent priority queue file format")

            self._entries.clear()
            self._min_heap.clear()
            self._max_heap.clear()

            max_sequence = -1
            for entry in entries:
                self._validate_loaded_entry(entry)
                item_id = entry["id"]
                if item_id in self._entries:
                    raise ValueError(f"Duplicate item id in storage: {item_id}")

                self._entries[item_id] = entry
                self._push_entry(entry)
                max_sequence = max(max_sequence, entry["sequence"])

            self._next_sequence = max(next_sequence, max_sequence + 1)

    def _save(self) -> None:
        """
        Persist state atomically.

        Data is first written to a temporary file in the same directory and
        then swapped into place with os.replace().
        """
        parent = self.storage_path.parent
        parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "version": 1,
            "next_sequence": self._next_sequence,
            "entries": list(self._entries.values()),
        }

        fd, temp_name = tempfile.mkstemp(
            prefix=f".{self.storage_path.name}.",
            suffix=".tmp",
            dir=str(parent),
            text=True,
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as temp_file:
                json.dump(
                    payload,
                    temp_file,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                temp_file.flush()
                os.fsync(temp_file.fileno())

            os.replace(temp_name, self.storage_path)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    @staticmethod
    def _validate_priority(priority: float) -> None:
        if isinstance(priority, bool) or not isinstance(priority, (int, float)):
            raise TypeError("priority must be an int or float")
        if not math.isfinite(priority):
            raise ValueError("priority must be finite")

    @staticmethod
    def _validate_json_value(value: Any) -> None:
        try:
            json.dumps(value, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise TypeError("value must be JSON-serializable") from exc

    @classmethod
    def _validate_loaded_entry(cls, entry: Dict[str, Any]) -> None:
        if not isinstance(entry, dict):
            raise ValueError("Invalid entry in persistent storage")

        required = {"id", "value", "priority", "sequence", "version"}
        if not required.issubset(entry):
            raise ValueError("Stored entry is missing required fields")

        if not isinstance(entry["id"], str) or not entry["id"]:
            raise ValueError("Stored item id must be a non-empty string")
        cls._validate_priority(entry["priority"])
        cls._validate_json_value(entry["value"])

        if (
            isinstance(entry["sequence"], bool)
            or not isinstance(entry["sequence"], int)
            or entry["sequence"] < 0
        ):
            raise ValueError("Stored sequence must be a non-negative integer")

        if (
            isinstance(entry["version"], bool)
            or not isinstance(entry["version"], int)
            or entry["version"] < 0
        ):
            raise ValueError("Stored version must be a non-negative integer")

    @staticmethod
    def _public_item(entry: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": entry["id"],
            "value": entry["value"],
            "priority": entry["priority"],
        }


if __name__ == "__main__":
    queue = PersistentPriorityQueue("demo_queue.json")

    if queue.is_empty():
        queue.insert("send welcome email", 20)
        queue.insert("process payment", 5)
        queue.insert("generate report", 50)

    print("Minimum:", queue.peek("min"))
    print("Maximum:", queue.peek("max"))
