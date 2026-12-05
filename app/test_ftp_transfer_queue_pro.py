import ast
import pathlib
import unittest

SOURCE = (pathlib.Path(__file__).parent / "ftp_client.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
PANEL = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "FTPPanel")
METHODS = {n.name: n for n in PANEL.body if isinstance(n, ast.FunctionDef)}

class TransferQueueProTests(unittest.TestCase):
    def test_syntax(self):
        ast.parse(SOURCE)

    def test_waiting_rows_created_before_transfer(self):
        body = ast.get_source_segment(SOURCE, METHODS["start_transfer"])
        self.assertIn('self.pending.append(job)', body)
        self.assertIn('self.job_rows[row_id] = job', body)
        self.assertIn('"Waiting"', body)
        self.assertIn('self._start_next()', body)

    def test_queue_promotes_waiting_row(self):
        body = ast.get_source_segment(SOURCE, METHODS["_start_next"])
        self.assertIn('self.pending.pop(0)', body)
        self.assertIn('self.queue_tree.set(self.active_job_id, "state", "Active")', body)
        self.assertNotIn('self.queue_tree.insert(', body)

    def test_removal_is_waiting_only(self):
        body = ast.get_source_segment(SOURCE, METHODS["remove_waiting_transfer"])
        self.assertIn('!= "Waiting"', body)
        self.assertIn('self.pending.remove(job)', body)
        self.assertNotIn('self.cancel()', body)
        self.assertNotIn('self.transfer.cancel', body)

    def test_address_bars_precede_navigation_on_both_sides(self):
        for side in ("local", "remote"):
            self.assertLess(SOURCE.index(f"{side}_address = ttk.Entry("),
                            SOURCE.index(f"{side}_nav = ttk.Frame("))
            self.assertLess(SOURCE.index(f"{side}_nav = ttk.Frame("),
                            SOURCE.index(f"{side}_search_bar = ttk.Frame("))

    def test_existing_transfer_controls_preserved(self):
        for method in ("cancel", "toggle_queue_pause", "retry_failed", "upload_many",
                       "download", "upload_folder", "_start_next", "pump"):
            self.assertIn(method, METHODS)

if __name__ == "__main__":
    unittest.main()
