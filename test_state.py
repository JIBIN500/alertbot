import unittest

AVAILABLE = "AVAILABLE"
UNAVAILABLE = "UNAVAILABLE"
UNKNOWN = "UNKNOWN"


def transition(state, pid, result, telegram_ok=True):
    prev = state.get(pid)
    if result == UNKNOWN:
        return state, False
    if result == AVAILABLE:
        if prev == "available":
            return state, False
        if not telegram_ok:
            return state, False
        new = dict(state)
        new[pid] = "available"
        return new, True
    new = dict(state)
    new[pid] = "unavailable"
    return new, False


class TestStateMachine(unittest.TestCase):
    def test_first_run_available_alerts(self):
        new, alerted = transition({}, "25045656", AVAILABLE)
        self.assertTrue(alerted)
        self.assertEqual(new["25045656"], "available")

    def test_first_run_unavailable_no_alert(self):
        new, alerted = transition({}, "25045656", UNAVAILABLE)
        self.assertFalse(alerted)
        self.assertEqual(new["25045656"], "unavailable")

    def test_unknown_never_changes(self):
        state = {"25045656": "available"}
        new, alerted = transition(state, "25045656", UNKNOWN)
        self.assertFalse(alerted)
        self.assertEqual(new, state)

    def test_unavailable_to_available_alerts(self):
        new, alerted = transition({"25045656": "unavailable"}, "25045656", AVAILABLE)
        self.assertTrue(alerted)
        self.assertEqual(new["25045656"], "available")

    def test_available_to_available_no_dup(self):
        state = {"25045656": "available"}
        new, alerted = transition(state, "25045656", AVAILABLE)
        self.assertFalse(alerted)
        self.assertEqual(new, state)

    def test_telegram_fail_keeps_state(self):
        new, alerted = transition({"25045656": "unavailable"}, "25045656", AVAILABLE, telegram_ok=False)
        self.assertFalse(alerted)
        self.assertEqual(new["25045656"], "unavailable")

    def test_unavailable_clears_flag(self):
        new, alerted = transition({"25045656": "available"}, "25045656", UNAVAILABLE)
        self.assertFalse(alerted)
        self.assertEqual(new["25045656"], "unavailable")


if __name__ == "__main__":
    unittest.main()
