import ast
from pathlib import Path
import unittest

class NavigationLogBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(__file__).with_name('switchnest.py').read_text(encoding='utf-8')
        ast.parse(cls.source)

    def test_reminder_banner_removed_without_losing_status(self):
        self.assertNotIn('self.hotspot_reminder',self.source)
        self.assertNotIn('Reminder: Turn ON Windows Mobile Hotspot',self.source)
        self.assertIn('self.service_cards["Hotspot"].configure',self.source)

    def test_gui_queue_is_bounded(self):
        method=self.source.split('    def flush_log(self):',1)[1].split('    def poll_live_health(self):',1)[0]
        self.assertIn('for _ in range(48):',method)
        self.assertIn('self.after(25 if not self.logq.empty() else 200, self.flush_log)',method)
        self.assertNotIn('while True:',method)

    def test_shutdown_completion_still_processed(self):
        self.assertIn("self._finish_shutdown(line[1])",self.source)

if __name__=='__main__':
    unittest.main()
