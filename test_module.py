import json
import tempfile
import unittest
from pathlib import Path

from module import PersistentPriorityQueue


class PersistentPriorityQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage = str(Path(self.temp_dir.name) / "queue.json")
        self.q = PersistentPriorityQueue(self.storage)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_insert_peek_extract_and_empty(self):
        a = self.q.insert("medium", 10)
        b = self.q.insert("urgent", 1)
        c = self.q.insert("low", 50)

        self.assertEqual(len(self.q), 3)
        self.assertEqual(self.q.peek("min")["id"], b)
        self.assertEqual(self.q.peek("max")["id"], c)

        self.assertEqual(self.q.extract_min()["id"], b)
        self.assertEqual(self.q.extract_max()["id"], c)
        self.assertEqual(self.q.extract_min()["id"], a)
        self.assertTrue(self.q.is_empty())
        self.assertIsNone(self.q.extract_min())
        self.assertIsNone(self.q.extract_max())

    def test_update_priority(self):
        a = self.q.insert("task-a", 10)
        b = self.q.insert("task-b", 20)

        self.assertTrue(self.q.update(b, priority=1))
        self.assertEqual(self.q.peek("min")["id"], b)

        self.assertTrue(self.q.update(a, priority=100))
        self.assertEqual(self.q.peek("max")["id"], a)

    def test_update_value(self):
        item_id = self.q.insert({"name": "old"}, 3)
        self.assertTrue(self.q.update(item_id, value={"name": "new"}))

        item = self.q.peek()
        self.assertEqual(item["value"], {"name": "new"})
        self.assertEqual(item["priority"], 3)

    def test_update_priority_and_value_persists(self):
        item_id = self.q.insert("old", 20)
        self.assertTrue(self.q.update(item_id, priority=2, value="new"))

        reloaded = PersistentPriorityQueue(self.storage)
        item = reloaded.peek("min")
        self.assertEqual(item["id"], item_id)
        self.assertEqual(item["priority"], 2)
        self.assertEqual(item["value"], "new")

    def test_delete(self):
        item_id = self.q.insert("delete-me", 7)
        self.assertTrue(self.q.delete(item_id))
        self.assertFalse(self.q.delete(item_id))
        self.assertTrue(self.q.is_empty())

    def test_deleted_item_does_not_reappear(self):
        deleted = self.q.insert("deleted", 1)
        kept = self.q.insert("kept", 2)
        self.q.delete(deleted)

        self.assertEqual(self.q.peek("min")["id"], kept)
        reloaded = PersistentPriorityQueue(self.storage)
        self.assertEqual(len(reloaded), 1)
        self.assertEqual(reloaded.peek("min")["id"], kept)

    def test_persistence_across_instances(self):
        a = self.q.insert("first", 2)
        b = self.q.insert("second", 9)

        reloaded = PersistentPriorityQueue(self.storage)
        self.assertEqual(len(reloaded), 2)
        self.assertEqual(reloaded.peek("min")["id"], a)
        self.assertEqual(reloaded.peek("max")["id"], b)

        reloaded.extract_min()

        reloaded_again = PersistentPriorityQueue(self.storage)
        self.assertEqual(len(reloaded_again), 1)
        self.assertEqual(reloaded_again.peek()["id"], b)

    def test_stable_order_for_equal_priorities_min(self):
        first = self.q.insert("first", 5)
        second = self.q.insert("second", 5)

        self.assertEqual(self.q.extract_min()["id"], first)
        self.assertEqual(self.q.extract_min()["id"], second)

    def test_stable_order_for_equal_priorities_max(self):
        first = self.q.insert("first", 5)
        second = self.q.insert("second", 5)

        self.assertEqual(self.q.extract_max()["id"], first)
        self.assertEqual(self.q.extract_max()["id"], second)

    def test_invalid_priority(self):
        with self.assertRaises(TypeError):
            self.q.insert("x", "high")

        with self.assertRaises(ValueError):
            self.q.insert("x", float("inf"))

    def test_invalid_json_value(self):
        with self.assertRaises(TypeError):
            self.q.insert({1, 2, 3}, 1)

        with self.assertRaises(TypeError):
            self.q.insert(float("nan"), 1)

    def test_invalid_peek_selector(self):
        with self.assertRaises(ValueError):
            self.q.peek("middle")

    def test_update_requires_change(self):
        item_id = self.q.insert("x", 1)
        with self.assertRaises(ValueError):
            self.q.update(item_id)

    def test_missing_item_update(self):
        self.assertFalse(self.q.update("missing-id", priority=10))

    def test_storage_is_valid_json(self):
        self.q.insert({"task": "email", "metadata": [1, 2]}, 3)
        data = json.loads(Path(self.storage).read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["entries"]), 1)


if __name__ == "__main__":
    unittest.main()
