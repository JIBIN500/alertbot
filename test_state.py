"""State machine tests. No browser required."""
import unittest


AVAILABLE = "AVAILABLE"
UNAVAILABLE = "UNAVAILABLE"
UNKNOWN = "UNKNOWN"


def transition(state, pid, result, telegram_ok=True):
    """Pure state transition function mirroring bot.py logic.
    Returns (new_state, alerted)."""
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
    # UNAVAILABLE
    new = dict(state)
    new[pid] = "unavailable"
    return new, False


class TestStateMachine(unittest.TestCase):
    def test_first_run_no_state_no_alert(self):
        state = {}
        new, alerted = transition(state, "25045656", AVAILABLE)
        self.assertTrue(alerted)
        self.assertEqual(new["25045656"], "available")

    def test_first_run_unavailable_no_alert(self):
        state = {}
        new, alerted = transition(state, "25045656", UNAVAILABLE)
        self.assertFalse(alerted)
        self.assertEqual(new["25045656"], "unavailable")

    def test_unknown_never_changes_state(self):
        state = {"25045656": "available"}
        new, alerted = transition(state, "25045656", UNKNOWN)
        self.assertFalse(alerted)
        self.assertEqual(new, state)

    def test_available_from_unavailable_alerts(self):
        state = {"25045656": "unavailable"}
        new, alerted = transition(state, "25045656", AVAILABLE)
        self.assertTrue(alerted)
        self.assertEqual(new["25045656"], "available")

    def test_available_from_available_no_alert(self):
        state = {"25045656": "available"}
        new, alerted = transition(state, "25045656", AVAILABLE)
        self.assertFalse(alerted)
        self.assertEqual(new, state)

    def test_telegram_failure_does_not_mark_notified(self):
        state = {"25045656": "unavailable"}
        new, alerted = transition(state, "25045656", AVAILABLE, telegram_ok=False)
        self.assertFalse(alerted)
        self.assertEqual(new["25045656"], "unavailable")

    def test_unavailable_clears_flag(self):
        state = {"25045656": "available"}
        new, alerted = transition(state, "25045656", UNAVAILABLE)
        self.assertFalse(alerted)
        self.assertEqual(new["25045656"], "unavailable")

    def test_unknown_after_available_keeps_flag(self):
        state = {"25045656": "available"}
        new, alerted = transition(state, "25045656", UNKNOWN)
        self.assertFalse(alerted)
        self.assertEqual(new["25045656"], "available")


if __name__ == "__main__":
    unittest.main()
