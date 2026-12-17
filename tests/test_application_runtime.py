import sqlite3
import unittest
from unittest.mock import Mock, call

from lumina.application import LuminaApp


class _StopPattern:
    def __init__(self, values):
        self.values = list(values)

    def wait(self, timeout):
        assert timeout == 60
        return self.values.pop(0)


class CleanerLoopTests(unittest.TestCase):
    def test_cleanup_error_is_logged_and_next_round_still_runs(self):
        app = LuminaApp.__new__(LuminaApp)
        app.config = {'cleanup_interval_minutes': 1}
        app._stop = _StopPattern([False, False, True])
        app.db = Mock()
        app.db.cleanup.side_effect = [
            sqlite3.OperationalError('database is locked'), 4]

        with self.assertLogs('lumina.application', level='ERROR') as captured:
            app._cleaner_loop()

        self.assertEqual(app.db.cleanup.call_count, 2)
        self.assertEqual(app.db.cleanup.call_args, call(30, 5000))
        app.db.close.assert_called_once_with()
        self.assertIn('will retry next interval', captured.output[0])


if __name__ == '__main__':
    unittest.main()
