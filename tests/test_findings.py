import unittest
from datetime import datetime, timezone

import pandas as pd

from src.live import bundles, export
from src.live.findings import run_checks


def _listings(hut_fee=9.5, hut_eta=45, hut_status="Open"):
    rows = []
    for area in ("A", "B"):
        rows.append({"area_name": area, "emirate_code": "DXB", "Brand": "Pizza Hut", "rank_position": 5, "total_listed": 50, "rating": 4.5,
                     "delivery_fee": hut_fee, "minimum_order": 15, "delivery_minutes": hut_eta, "open_status": hut_status, "run_id": 7})
        for i, b in enumerate(("Domino's", "Papa John's", "Freedom Pizza")):
            rows.append({"area_name": area, "emirate_code": "DXB", "Brand": b, "rank_position": 1 + i, "total_listed": 50, "rating": 4.5,
                         "delivery_fee": 0, "minimum_order": 10, "delivery_minutes": 25, "open_status": "Open", "run_id": 8 + i})
    return pd.DataFrame(rows)


def _checks(listings):
    e = pd.DataFrame()
    return {c.id: c for c in run_checks(e, e, listings, e, e, e, e)}


class FindingTests(unittest.TestCase):
    def test_fee_and_eta_findings_carry_evidence_and_owner(self):
        c = _checks(_listings())
        self.assertFalse(c["delivery_fee"].passed)
        self.assertEqual(c["delivery_fee"].severity, "high")           # every area is affected
        self.assertEqual(c["delivery_fee"].owner, "Aggregator & partnerships")
        self.assertEqual(c["delivery_fee"].runs, [7])
        self.assertEqual(len(c["delivery_fee"].rows), 2)
        self.assertFalse(c["eta"].passed)
        self.assertEqual(c["eta"].rows[0]["Gap (min)"], 20)

    def test_clean_data_passes_and_uses_neutral_titles(self):
        c = _checks(_listings(hut_fee=0, hut_eta=25))
        self.assertTrue(c["delivery_fee"].passed)
        self.assertTrue(c["eta"].passed)
        self.assertEqual(c["delivery_fee"].shown_title, "Delivery fee is level with rivals")

    def test_closed_branch_is_flagged_high_when_rivals_are_open(self):
        c = _checks(_listings(hut_status="Close"))
        self.assertFalse(c["availability"].passed)
        self.assertEqual(c["availability"].severity, "high")
        self.assertEqual(c["availability"].rows[0]["Rivals shown Open"], 3)

    def test_message_is_copyable_text(self):
        msg = _checks(_listings())["delivery_fee"].message("today")
        self.assertIn("[HIGH]", msg)
        self.assertIn("Owner: Aggregator & partnerships", msg)
        self.assertIn("Evidence: collection runs #7", msg)

    def test_stale_source_fails_data_health(self):
        e = pd.DataFrame()
        old = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=40)).isoformat()
        src = pd.DataFrame([{"Brand": "Domino's", "Platform": "Talabat", "area_name": "A", "last_success_at": old}])
        c = {x.id: x for x in run_checks(e, e, e, e, e, e, src)}
        self.assertFalse(c["data_health"].passed)


class BundleTests(unittest.TestCase):
    def test_reads_counts_sizes_and_extras(self):
        p = bundles.parse_bundle("Any 3 large pizzas and 2 sides or chicken with 2.28L drink")
        self.assertEqual((p["pizzas"], p["size"], p["extras"]), (3, "large", "sides + drink"))
        self.assertEqual(bundles.parse_bundle("2 Medium Italian crust Deal")["pizzas"], 2)
        self.assertEqual(bundles.parse_bundle("Buy 1 large pizza and get the 2nd pizza for free")["pizzas"], 2)
        self.assertTrue(bundles.parse_bundle("Get 2 large pizzas for 34.90 each")["per_each"])

    def test_does_not_guess(self):
        self.assertIsNone(bundles.parse_bundle("Twin Box"))
        self.assertIsNone(bundles.parse_bundle("Chicken wings 10 large"))

    def test_price_per_pizza(self):
        promos = pd.DataFrame([{"Brand": "A", "Platform": "Talabat", "title": "3 large pizzas", "description": "", "price": 120.0},
                               {"Brand": "B", "Platform": "Talabat", "title": "2 large pizzas for 35 each", "description": "", "price": 35.0},
                               {"Brand": "C", "Platform": "Talabat", "title": "Mystery box", "description": "", "price": 50.0}])
        ok, bad = bundles.bundle_table(promos, pd.DataFrame())
        got = dict(zip(ok["Brand"], ok["AED per pizza"]))
        self.assertEqual(got, {"A": 40.0, "B": 35.0})
        self.assertEqual(list(bad["Brand"]), ["C"])


class CalendarTests(unittest.TestCase):
    def test_ics_has_events_for_rivals_only_and_escapes_text(self):
        status = pd.DataFrame([
            {"Brand": "Domino's", "Platform": "Talabat", "title": "2 pizzas, one price; deal", "first_seen": "2026-12-01T10:00:00+04:00",
             "last_seen": "2026-12-03T10:00:00+04:00", "status": "Ended"},
            {"Brand": "Pizza Hut", "Platform": "Talabat", "title": "Own offer", "first_seen": "2026-12-01T10:00:00+04:00",
             "last_seen": "2026-12-03T10:00:00+04:00", "status": "Running"},
            {"Brand": "Papa John's", "Platform": "Talabat", "title": "BBQ Sauce", "first_seen": "2026-12-01T10:00:00+04:00",
             "last_seen": "2026-12-03T10:00:00+04:00", "status": "Running"}])
        ics = export.build_ics(status, datetime(2026, 12, 5, tzinfo=timezone.utc))
        self.assertEqual(ics.count("BEGIN:VEVENT"), 1)
        self.assertIn("DTSTART;VALUE=DATE:20261201", ics)
        self.assertIn("DTEND;VALUE=DATE:20261204", ics)           # inclusive of the last day seen
        self.assertIn("2 pizzas\\, one price\\; deal", ics)
        self.assertTrue(ics.startswith("BEGIN:VCALENDAR") and ics.rstrip().endswith("END:VCALENDAR"))


if __name__ == "__main__":
    unittest.main()
