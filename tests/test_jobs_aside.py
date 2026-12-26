"""jobs-aside.py: which threads the background jobs get while a game runs."""
import importlib.util
import os
import unittest

PATH = os.path.join(os.path.dirname(__file__), "../scripts/.config/scripts/jobs-aside.py")
spec = importlib.util.spec_from_file_location("jobs_aside", PATH)
jobs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jobs)


class Half(unittest.TestCase):
    def test_two_caches_split_by_cache_with_both_threads_of_a_core(self):
        ryzen = {c: (0, (c % 6) // 3, (c % 6) + (c % 6) // 3) for c in range(12)}
        self.assertEqual(jobs.half(ryzen), {3, 4, 5, 9, 10, 11})

    def test_one_cache_splits_by_core(self):
        self.assertEqual(jobs.half({0: (0, 0, 0), 1: (0, 0, 0), 2: (0, 0, 1), 3: (0, 0, 1)}), {2, 3})

    def test_odd_cores_leave_the_game_the_bigger_part_and_one_core_is_never_split(self):
        self.assertEqual(jobs.half({0: (0, 0, 0), 1: (0, 0, 1), 2: (0, 0, 2)}), {2})
        self.assertEqual(jobs.half({0: (0, 0, 0)}), set())


if __name__ == "__main__":
    unittest.main()
