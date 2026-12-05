"""Catch tuple regression: ftplib.all_errors must be flattened in mixed handlers."""
import ast
import ftplib
from pathlib import Path
import unittest


class FTPExceptionRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path("ftp_client.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_no_nested_ftplib_all_errors_in_exception_tuples(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.ExceptHandler) or not isinstance(node.type, ast.Tuple):
                continue
            for elt in node.type.elts:
                self.assertFalse(isinstance(elt, ast.Attribute) and
                                 isinstance(elt.value, ast.Name) and
                                 elt.value.id == "ftplib" and elt.attr == "all_errors",
                                 "ftplib.all_errors is a tuple; use starred expansion")

    def test_flattened_handler_catches_ftp_errors(self):
        caught = False
        try:
            raise ftplib.error_temp("421 disconnected")
        except (OSError, EOFError, *ftplib.all_errors):
            caught = True
        self.assertTrue(caught)

    def test_both_handlers_flattened(self):
        self.assertIn("except (*ftplib.all_errors, AttributeError, ValueError) as exc:", self.source)
        self.assertIn("except (OSError, EOFError, *ftplib.all_errors) as exc:", self.source)


if __name__ == "__main__":
    unittest.main()
