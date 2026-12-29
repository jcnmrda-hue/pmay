from __future__ import annotations

import ast
import io
import unittest
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook


class OpenpyxlExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        tree = ast.parse(app_path.read_text(encoding="utf-8"))
        wanted = {"export_excel", "make_fund_template"}
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        namespace = {"pd": pd, "io": io}
        module = ast.Module(body=functions, type_ignores=[])
        exec(compile(module, str(app_path), "exec"), namespace)
        cls.export_excel = staticmethod(namespace["export_excel"])
        cls.make_fund_template = staticmethod(namespace["make_fund_template"])

    def test_export_excel_uses_openpyxl_and_creates_valid_workbook(self):
        df = pd.DataFrame({"Application Number": ["APP-1"], "Amount": [100000]})
        payload = self.export_excel(df, "Payment Review")
        workbook = load_workbook(io.BytesIO(payload), data_only=True)
        sheet = workbook["Payment Review"]
        self.assertEqual(sheet["A1"].value, "Application Number")
        self.assertEqual(sheet["B2"].value, 100000)
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertTrue(sheet.auto_filter.ref)

    def test_fund_template_uses_openpyxl_and_contains_instructions(self):
        payload = self.make_fund_template()
        workbook = load_workbook(io.BytesIO(payload), data_only=True)
        self.assertIn("Fund Ledger", workbook.sheetnames)
        self.assertIn("Instructions", workbook.sheetnames)
        self.assertEqual(workbook["Fund Ledger"].freeze_panes, "A2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
