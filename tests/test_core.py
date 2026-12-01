"""Run with:  python -m unittest discover -s tests -v   (from the project folder)"""
import sys
import tempfile
import unittest
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook  # noqa: E402

from core.db import Store  # noqa: E402
from core.export import build_workbook, import_workbook, sheet_names  # noqa: E402
from core.links import link_info  # noqa: E402
from core.reminders import renewal_items, review_due  # noqa: E402
from core.schema import SchemaError, load_schema, parse_schema  # noqa: E402
from core.validate import clean_value, validate_record  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = load_schema(ROOT / "schema.yaml")


def make_store(tmp):
    store = Store(Path(tmp) / "data" / "t.db", SCHEMA)
    store.init()
    return store


class SchemaTests(unittest.TestCase):
    def test_loads_and_has_forms(self):
        self.assertGreaterEqual(len(SCHEMA["modules"]), 45)
        self.assertEqual(len(SCHEMA["groups"]), 20)

    def test_every_form_has_title_common_fields_and_valid_selects(self):
        for key, m in SCHEMA["modules"].items():
            keys = [f["key"] for f in m["fields"]]
            for common in ("status", "doc_link", "last_reviewed", "notes", "reminder_days"):
                self.assertIn(common, keys, key)
            self.assertTrue(m["field_map"][m["title_field"]]["required"], f"{key} title should be required")
            for f in m["fields"]:
                if f["type"] == "select":
                    self.assertTrue(f["options"], f"{key}.{f['key']}")

    def test_yes_no_options_are_strings(self):
        f = SCHEMA["modules"]["mortgages"]["field_map"]["autopay"]
        self.assertEqual(f["options"], ["Yes", "No"])

    def test_bad_schemas_rejected(self):
        bad = {"groups": [{"name": "g", "modules": [{"key": "a", "fields": [["x", "X", "bogus"]]}]}]}
        with self.assertRaises(SchemaError):
            parse_schema(bad)
        dup = {"groups": [{"name": "g", "modules": [
            {"key": "a", "fields": [["x", "X", "text"]]}, {"key": "a", "fields": [["x", "X", "text"]]}]}]}
        with self.assertRaises(SchemaError):
            parse_schema(dup)
        clash = {"groups": [{"name": "g", "modules": [{"key": "a", "fields": [["notes", "Notes", "text"]]}]}]}
        with self.assertRaises(SchemaError):
            parse_schema(clash)

    def test_sheet_names_unique_and_short(self):
        names = sheet_names(SCHEMA)
        self.assertEqual(len(set(n.lower() for n in names.values())), len(names))
        self.assertTrue(all(len(n) <= 31 for n in names.values()))


class ValidateTests(unittest.TestCase):
    def f(self, module, key):
        return SCHEMA["modules"][module]["field_map"][key]

    def test_last4_rejects_long_numbers(self):
        _, err = clean_value(self.f("bank_accounts", "last4"), "123456789")
        self.assertIsNotNone(err)
        val, err = clean_value(self.f("bank_accounts", "last4"), "6789")
        self.assertEqual((val, err), ("6789", None))

    def test_excel_style_number_in_last4(self):
        val, err = clean_value(self.f("bank_accounts", "last4"), 1234.0)
        self.assertEqual((val, err), ("1234", None))

    def test_full_ssn_and_card_blocked_in_notes(self):
        n = self.f("bank_accounts", "notes")
        self.assertIsNotNone(clean_value(n, "ssn 123-45-6789")[1])
        self.assertIsNotNone(clean_value(n, "card 4111 1111 1111 1111")[1])
        self.assertIsNone(clean_value(n, "call 410-555-1234 after 5")[1])

    def test_dates_and_numbers(self):
        d = self.f("insurance_policies", "renewal_date")
        self.assertEqual(clean_value(d, "2027-03-15"), ("2027-03-15", None))
        self.assertEqual(clean_value(d, "3/15/2027"), ("2027-03-15", None))
        self.assertIsNotNone(clean_value(d, "next spring")[1])
        n = self.f("mortgages", "interest_rate")
        self.assertEqual(clean_value(n, "6.875%"), (6.875, None))
        self.assertEqual(clean_value(n, "$1,250.50"), (1250.5, None))
        self.assertIsNotNone(clean_value(n, "abc")[1])

    def test_select_case_insensitive(self):
        s = self.f("mortgages", "autopay")
        self.assertEqual(clean_value(s, "yes"), ("Yes", None))
        self.assertEqual(clean_value(s, True), ("Yes", None))
        self.assertIsNotNone(clean_value(s, "maybe")[1])

    def test_required_title(self):
        _, errors = validate_record(SCHEMA["modules"]["pets"], {"breed": "Lab"})
        self.assertTrue(any("required" in e for e in errors))


class StoreTests(unittest.TestCase):
    def test_crud_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            mod = SCHEMA["modules"]["pets"]
            clean, errors = validate_record(mod, {"name": "Rex", "breed": "Beagle"}, apply_defaults=True)
            self.assertEqual(errors, [])
            rid = store.save("pets", clean)
            self.assertEqual(store.get("pets", rid)["name"], "Rex")
            self.assertEqual(store.get("pets", rid)["status"], "Active")
            self.assertEqual(store.get("pets", rid)["reminder_days"], 30)
            clean["breed"] = "Lab"
            store.save("pets", clean, rid)
            self.assertEqual(store.get("pets", rid)["breed"], "Lab")
            self.assertEqual(len(store.list("pets", "lab")), 1)
            self.assertEqual(len(store.list("pets", "zzz")), 0)
            store.delete("pets", rid)
            self.assertEqual(store.count("pets"), 0)

    def test_unknown_form_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            with self.assertRaises(KeyError):
                store.list('pets"; DROP TABLE pets; --')

    def test_new_schema_field_added_to_existing_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            raw = {"groups": [{"name": "g", "modules": [{"key": "pets", "label": "Pets", "fields": [
                ["name", "Name", "text", {"required": True}], ["colour", "Colour", "text"]]}]}]}
            newer = parse_schema(raw)
            Store(store.path, newer).init()  # adds the missing column
            s2 = Store(store.path, newer)
            rid = s2.save("pets", {"name": "Tom", "colour": "grey"})
            self.assertEqual(s2.get("pets", rid)["colour"], "grey")

    def test_backups(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            self.assertGreater(len(store.backup_bytes()), 1000)
            self.assertIsNotNone(store.daily_backup())
            self.assertIsNone(store.daily_backup())  # only once a day


class ReminderTests(unittest.TestCase):
    def test_overdue_soon_and_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            mod = SCHEMA["modules"]["insurance_policies"]
            today = date(2026, 11, 30)

            def add(name, due, status="Active"):
                c, e = validate_record(mod, {"policy_name": name, "renewal_date": due, "status": status})
                self.assertEqual(e, [])
                store.save("insurance_policies", c)

            add("Past", today - timedelta(days=5))
            add("Soon", today + timedelta(days=10))
            add("Far", today + timedelta(days=400))
            add("Closed one", today + timedelta(days=3), status="Closed")
            items = renewal_items(store, SCHEMA, today=today, window_days=90)
            self.assertEqual([i["record"] for i in items], ["Past", "Soon"])
            self.assertLess(items[0]["days_left"], 0)
            self.assertTrue(items[1]["alert"])  # 10 days <= default 30-day reminder

    def test_review_due(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            mod = SCHEMA["modules"]["pets"]
            today = date(2026, 11, 30)
            for name, reviewed in (("Never", None), ("Old", "2025-01-01"), ("Fresh", "2026-10-01")):
                c, _ = validate_record(mod, {"name": name, "last_reviewed": reviewed})
                store.save("pets", c)
            names = [r["record"] for r in review_due(store, SCHEMA, today=today)]
            self.assertEqual(sorted(names), ["Never", "Old"])


class LinkTests(unittest.TestCase):
    def test_nas_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            nas = Path(tmp) / "nas"
            (nas / "Home").mkdir(parents=True)
            (nas / "Home" / "deed.pdf").write_text("x")
            base = "https://nas.example/share"
            ok = link_info("Home/deed.pdf", str(nas), base)
            self.assertEqual(ok["status"], "ok")
            self.assertEqual(ok["url"], base + "/Home/deed.pdf")
            self.assertEqual(link_info("Home/missing.pdf", str(nas))["status"], "missing")
            self.assertEqual(link_info("/etc/passwd", str(nas))["status"], "unchecked")  # never probes outside
            self.assertEqual(link_info("../../etc/passwd", str(nas))["status"], "unchecked")
            self.assertEqual(link_info("https://x.y/z", str(nas))["kind"], "url")
            self.assertEqual(link_info("", str(nas))["kind"], "none")
            self.assertEqual(link_info("Home/deed.pdf", str(Path(tmp) / "nope"))["status"], "unchecked")


class ExcelTests(unittest.TestCase):
    def test_round_trip_update_and_insert(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = make_store(tmp)
            mod = SCHEMA["modules"]["mortgages"]
            c, e = validate_record(mod, {"loan_name": "Main", "interest_rate": "6.875", "autopay": "Yes",
                                         "rate_reset_date": "2031-01-01", "loan_no": "4321"}, apply_defaults=True)
            self.assertEqual(e, [])
            a.save("mortgages", c)
            data = build_workbook(a, SCHEMA)

            wb = load_workbook(BytesIO(data))
            self.assertIn("Renewals", wb.sheetnames)
            ws = wb[sheet_names(SCHEMA)["mortgages"]]
            self.assertEqual(ws["A2"].value, 1)
            self.assertEqual(ws["B2"].value, "Main")

            # edit in "Excel": change a value, add a new row with blank ID
            headers = [c.value for c in ws[1]]
            ws.cell(row=2, column=headers.index("Interest rate (%)") + 1, value=5.5)
            ws.append([None, "Second home loan"])
            buf = BytesIO()
            wb.save(buf)

            dry = import_workbook(a, SCHEMA, buf.getvalue(), dry_run=True)
            self.assertEqual((dry["updated"], dry["inserted"]), (1, 1))
            self.assertEqual(a.count("mortgages"), 1)  # dry run saved nothing

            real = import_workbook(a, SCHEMA, buf.getvalue(), dry_run=False)
            self.assertEqual(real["errors"], [])
            self.assertEqual(a.count("mortgages"), 2)
            self.assertEqual(a.get("mortgages", 1)["interest_rate"], 5.5)
            second = [r for r in a.list("mortgages") if r["loan_name"] == "Second home loan"][0]
            self.assertEqual(second["status"], "Active")  # default applied to new rows

    def test_importing_twice_does_not_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = make_store(tmp)
            wb = load_workbook(BytesIO(build_workbook(a, SCHEMA, template=True)))
            ws = wb[sheet_names(SCHEMA)["pets"]]
            headers = [c.value for c in ws[1]]
            col = {h: i for i, h in enumerate(headers)}
            for name, breed in (("Rex", "Beagle"), ("Mia", "Siamese"), ("rex ", "Beagle")):  # last: same name in file
                row = [None] * len(headers)
                row[col["Name"]], row[col["Species or breed"]] = name, breed
                ws.append(row)
            buf = BytesIO()
            wb.save(buf)
            data = buf.getvalue()

            dry = import_workbook(a, SCHEMA, data, dry_run=True)
            self.assertEqual((dry["inserted"], dry["matched"]), (2, 1))   # duplicate name inside the file
            self.assertEqual(a.count("pets"), 0)

            first = import_workbook(a, SCHEMA, data, dry_run=False)
            self.assertEqual((first["inserted"], first["matched"]), (2, 1))
            self.assertEqual(a.count("pets"), 2)

            second = import_workbook(a, SCHEMA, data, dry_run=False)      # same file again
            self.assertEqual((second["inserted"], second["matched"]), (0, 3))
            self.assertEqual(a.count("pets"), 2)

            plain = import_workbook(a, SCHEMA, data, dry_run=False, match_by_title=False)
            self.assertEqual(plain["inserted"], 3)                         # opt-out adds them again
            self.assertEqual(a.count("pets"), 5)

    def test_name_match_only_changes_filled_cells(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = make_store(tmp)
            c, _ = validate_record(SCHEMA["modules"]["pets"], {"name": "Rex", "breed": "Beagle", "vet": "Dr. Lee"},
                                   apply_defaults=True)
            rid = a.save("pets", c)
            wb = load_workbook(BytesIO(build_workbook(a, SCHEMA, template=True)))
            ws = wb[sheet_names(SCHEMA)["pets"]]
            headers = [c.value for c in ws[1]]
            row = [None] * len(headers)
            row[headers.index("Name")], row[headers.index("Vet phone")] = "REX", "410-555-0100"
            ws.append(row)
            buf = BytesIO()
            wb.save(buf)
            rep = import_workbook(a, SCHEMA, buf.getvalue(), dry_run=False)
            self.assertEqual((rep["matched"], rep["inserted"]), (1, 0))
            got = a.get("pets", rid)
            self.assertEqual((got["vet"], got["breed"], got["vet_phone"]), ("Dr. Lee", "Beagle", "410-555-0100"))
            self.assertEqual(got["name"], "REX")

    def test_import_reports_bad_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = make_store(tmp)
            wb = load_workbook(BytesIO(build_workbook(a, SCHEMA, template=True)))
            ws = wb[sheet_names(SCHEMA)["bank_accounts"]]
            headers = [c.value for c in ws[1]]
            row = [None] * len(headers)
            row[headers.index("Card nickname") if "Card nickname" in headers else 1] = "Checking"
            row[headers.index("Account number (last 4)")] = "123456789"  # too long
            ws.append(row)
            buf = BytesIO()
            wb.save(buf)
            rep = import_workbook(a, SCHEMA, buf.getvalue(), dry_run=False)
            self.assertEqual(rep["skipped"], 1)
            self.assertTrue(any("last 4" in e for e in rep["errors"]))
            self.assertEqual(a.count("bank_accounts"), 0)

    def test_formula_text_stays_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = make_store(tmp)
            c, _ = validate_record(SCHEMA["modules"]["pets"], {"name": "=1+1"})
            a.save("pets", c)
            wb = load_workbook(BytesIO(build_workbook(a, SCHEMA)))
            cell = wb[sheet_names(SCHEMA)["pets"]]["B2"]
            self.assertEqual(cell.data_type, "s")
            self.assertEqual(cell.value, "=1+1")

    def test_template_has_dropdowns(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = make_store(tmp)
            wb = load_workbook(BytesIO(build_workbook(a, SCHEMA, template=True)))
            ws = wb[sheet_names(SCHEMA)["mortgages"]]
            self.assertTrue(ws.data_validations.dataValidation)
            self.assertNotIn("Renewals", wb.sheetnames)


if __name__ == "__main__":
    unittest.main()
