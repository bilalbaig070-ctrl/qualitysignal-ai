import os, tempfile, unittest, importlib.util
import pandas as pd
import core, security

class Core(unittest.TestCase):
    def test_redaction_keeps_dates(self):
        out = core.redact_text("2026-12-20 call 0300-1234567 a@b.com")
        self.assertIn("2026-12-20", out); self.assertNotIn("1234567", out); self.assertNotIn("a@b.com", out)
    def test_categories(self):
        self.assertEqual(core.categorize("Phone does not charge")[0], "Charging")
        self.assertEqual(core.categorize("Phone gets very hot")[0], "Hardware / Heating")
    def test_password(self):
        h = security.hash_password("a-long-password")
        self.assertTrue(security.verify_password("a-long-password", h))
        self.assertFalse(security.verify_password("wrong-password", h))
    def test_import_needs_columns(self):
        with self.assertRaises(ValueError): core.normalize_import(pd.DataFrame({"x": [1]}))

@unittest.skipUnless(importlib.util.find_spec("sqlalchemy"), "SQLAlchemy not installed")
class Database(unittest.TestCase):
    def test_tenant_isolation_and_lockout(self):
        os.environ["QS_DATABASE_URL"] = "sqlite:///" + tempfile.mktemp()
        import database as db
        a = db.create_workspace("Alpha", "Owner A", "a@x.com", "password-123")
        b = db.create_workspace("Beta", "Owner B", "b@x.com", "password-123")
        cid = db.create_complaint(a["company_id"], {"product": "P", "complaint": "Battery drains fast"})
        self.assertTrue(db.get_complaints(b["company_id"]).empty)
        self.assertFalse(db.update_complaint_status(b["company_id"], cid, "Closed"))
        for _ in range(5): self.assertIsNone(db.authenticate("a@x.com", "bad"))
        with self.assertRaises(ValueError): db.authenticate("a@x.com", "password-123")

if __name__ == "__main__": unittest.main()
