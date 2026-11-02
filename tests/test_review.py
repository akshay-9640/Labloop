import copy
import unittest

from labloop.audit.review import decision_path


class ReviewEvidenceTests(unittest.TestCase):
    def test_path_ignores_reading_noise_but_retains_failed_attempts_and_actions(self):
        state = {"observations": [{"attempt": 1, "point": {"tau": 1}, "result": {"sty": 100}}],
                 "failures": [{"attempt": 2, "point": {"tau": 2}, "reason": "outage"}], "rejections": []}
        original = copy.deepcopy(state)
        path = decision_path(state, 2)
        state["observations"][0]["result"]["sty"] = 10000
        self.assertEqual(path, decision_path(state, 2))
        state["failures"] = []
        self.assertNotEqual(path, decision_path(state, 2))
        self.assertEqual(original["observations"][0]["result"]["sty"], 100)

    def test_later_validation_does_not_change_search_path(self):
        state = {"observations": [{"attempt": 1, "point": {"tau": 1}}], "failures": [], "rejections": []}
        path = decision_path(state, 1)
        state["observations"].append({"attempt": 2, "point": {"tau": 2}})
        self.assertEqual(path, decision_path(state, 1))
        self.assertNotEqual(path, decision_path(state, 2))
