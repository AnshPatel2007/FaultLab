import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location('reliability_report', Path(__file__).parents[1]/'host/reliability_report.py')
report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report)


class ReliabilityReportTests(unittest.TestCase):
    def test_running_session_cannot_advertise_final_pass(self):
        html = report.render({'state': 'RUNNING', 'acceptance': 'PASS'})
        self.assertIn('Session acceptance: INCOMPLETE', html)

    def test_interrupted_failed_session_remains_visibly_failed(self):
        html = report.render({'state': 'INTERRUPTED', 'acceptance': 'FAIL'})
        self.assertIn('Session acceptance: FAIL / INTERRUPTED', html)

    def test_untrusted_error_is_escaped(self):
        html = report.render({'errors': ['<script>alert(1)</script>']})
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_unmeasured_is_not_zero(self):
        self.assertEqual(report.ms(None), 'Unmeasured')
        self.assertEqual(report.ms('50000001'), '50.000 ms')


if __name__ == '__main__': unittest.main()
