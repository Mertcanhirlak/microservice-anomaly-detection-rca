import unittest
from unittest.mock import call, patch

from experiments.power import CONTINUOUS, SYSTEM_REQUIRED, keep_awake


class PowerTests(unittest.TestCase):
    def test_idle_sleep_requirement_is_released_even_when_collection_fails(self):
        with patch("experiments.power.platform.system", return_value="Windows"), patch("experiments.power.set_execution_state", return_value=CONTINUOUS) as api:
            with self.assertRaisesRegex(ValueError, "collection failed"):
                with keep_awake() as state:
                    self.assertTrue(state["idle_sleep_inhibited"])
                    raise ValueError("collection failed")
            self.assertEqual([call(CONTINUOUS | SYSTEM_REQUIRED), call(CONTINUOUS)], api.call_args_list)

    def test_failed_inhibition_prevents_collection_from_starting(self):
        with patch("experiments.power.platform.system", return_value="Windows"), patch("experiments.power.set_execution_state", return_value=0):
            with self.assertRaises(OSError):
                with keep_awake():
                    self.fail("Collection must not start")

    def test_other_platforms_do_not_call_windows_api(self):
        with patch("experiments.power.platform.system", return_value="Linux"), patch("experiments.power.set_execution_state") as api:
            with keep_awake() as state:
                self.assertFalse(state["idle_sleep_inhibited"])
            api.assert_not_called()
