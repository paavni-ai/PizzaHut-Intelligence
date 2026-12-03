import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.live.collectors import dominos, freedom, papajohns, talabat
from src.live.collectors import money
from src.live.matching import classify_item, normalize_size


class MatchingTests(unittest.TestCase):
    def test_plain_recipes_and_sizes_match(self):
        self.assertEqual(classify_item("Margarita", "Pizza", "Small"), ("pizza", "pizza|margherita|small"))
        self.assertEqual(classify_item("Classic Pepperoni", "Pizzas", "L"), ("pizza", "pizza|pepperoni|large"))
        self.assertEqual(classify_item("Veggie Supreme", "Pizzas", "Large"), ("pizza", "pizza|veggie|large"))
        self.assertEqual(classify_item("Pepperoni", "Domino's Selection", "Medium", kind_hint="pizza"),
                         ("pizza", "pizza|pepperoni|medium"))

    def test_brand_names_do_not_read_as_sizes(self):
        self.assertIsNone(normalize_size(None, "Papa John's Special"))

    def test_premium_variants_and_bundles_are_never_paired(self):
        self.assertEqual(classify_item("Mike's Hot Honey Pepperoni", "Pizza", "Large", kind_hint="pizza"),
                         ("pizza", None))
        self.assertEqual(classify_item("Solo Pepperoni Pizza", "Solo", "Box")[0], "deal")
        self.assertEqual(classify_item("2 Large Pizzas for AED 79", "Offers", None)[0], "deal")
        self.assertIsNone(classify_item("Paneer Tikka", "Pizza", "Large")[1])

    def test_non_pizza_kinds(self):
        self.assertEqual(classify_item("Chocolate Lava Cake", "Desserts", None), ("dessert", "dessert|lava_cake"))
        self.assertEqual(classify_item("Pepsi 330ml", "Drinks", None), ("drink", None))
        self.assertEqual(classify_item("Chicken Wings 6pcs", "Sides", None), ("side", "side|chicken_wings"))

    def test_size_unknown_is_not_matched(self):
        self.assertEqual(classify_item("Margherita", "Pizza", "Base option (size chosen at checkout)"),
                         ("pizza", None))

    def test_money(self):
        self.assertEqual(money("AED 29.50"), 29.5)
        self.assertEqual(money(39), 39.0)
        self.assertIsNone(money(""))


class ParserTests(unittest.TestCase):
    def test_dominos_menu(self):
        menu = {
            "Categorization": {"Food": {"Categories": [
                {"Name": "Pizza", "Products": [], "Categories": [{"Name": "Domino's Selection", "Products": ["S_PIZPX"]}]}]}},
            "Sizes": {"Pizza": {"MD": {"Name": "Medium"}, "XL": {"Name": "New Yorker"}}},
            "Flavors": {"Pizza": {"HT": {"Name": "Hand Tossed"}}},
            "Products": {"S_PIZPX": {"Code": "S_PIZPX", "Name": "Pepperoni", "ProductType": "Pizza"}},
            "Variants": {
                "MDHTPX": {"ProductCode": "S_PIZPX", "SizeCode": "MD", "FlavorCode": "HT", "Price": "39.9"},
                "XLNYPX": {"ProductCode": "S_PIZPX", "SizeCode": "XL", "FlavorCode": "NY", "Price": "74.9"},
                "AGDLFEE": {"ProductCode": "F_FEE", "Price": "8.5"},
                "SRVTLBT": {"ProductCode": "F_SRV", "Price": "1.9"},
            },
            "Coupons": {"EVL299": {"Code": "EVL299", "Name": "Get 2 large pizzas|", "Price": "34.9",
                                   "Tags": {"ExpiresOn": "2027-01-01", "Days": "Mo"}}},
        }
        items, promos, fees = dominos.parse_menu(menu)
        self.assertEqual(fees.delivery_fee, 8.5)
        self.assertEqual(len(items), 2)
        md = next(i for i in items if i.item_ref == "MDHTPX")
        self.assertEqual((md.item_name, md.size_label, md.crust, md.price, md.category),
                         ("Pepperoni", "Medium", "Hand Tossed", 39.9, "Domino's Selection"))
        self.assertEqual(next(i for i in items if i.item_ref == "XLNYPX").size_label, "New Yorker (XL)")
        self.assertEqual((promos[0].promo_code, promos[0].title, promos[0].price, promos[0].valid_until),
                         ("EVL299", "Get 2 large pizzas", 34.9, "2027-01-01"))

    def test_papajohns_menu_and_outlet(self):
        menu = {
            "categories": [{"id": 1, "visible": True, "label": {"en": "Pizzas"},
                            "categories_arr": [{"id": 11, "label": {"en": "Margherita"}}]},
                           {"id": 2, "visible": True, "label": {"en": "Deals"}}],
            "items": [
                {"id": 5, "label": {"en": 'Margherita - Medium 10"'}, "price": 47, "item_status": 2,
                 "categories": [{"id": 11}], "desc": {"en": "<p>Cheese</p>"}},
                {"id": 6, "label": {"en": "Duo Large"}, "price": 119, "item_status": 2, "categories": [{"id": 2}]},
                {"id": 7, "label": {"en": "Hidden reward"}, "price": 0, "item_status": 2, "categories": [{"id": 99}]},
            ],
        }
        items, promos = papajohns.parse_menu(menu)
        self.assertEqual([(i.item_name, i.size_label, i.price) for i in items],
                         [("Margherita", 'Medium 10"', 47.0), ("Duo Large", None, 119.0)])
        self.assertEqual([p.title for p in promos], ["Duo Large"])
        square = [{"lat": 25.0, "lng": 55.0}, {"lat": 25.0, "lng": 55.2}, {"lat": 25.2, "lng": 55.2}, {"lat": 25.2, "lng": 55.0}]
        outlets = [{"id": 1, "public": True, "deliveries": [{"districts": [{"points": square, "min_sum": 30}]}]}]
        outlet, district = papajohns.find_outlet(outlets, 25.1, 55.1)
        self.assertEqual((outlet["id"], district["min_sum"]), (1, 30))
        self.assertEqual(papajohns.find_outlet(outlets, 24.0, 55.1), (None, None))
        self.assertEqual(papajohns.delivery_fee_from_faq("<p>The cost for delivery is 8.50 AED</p>"), 8.5)

    def test_freedom_business(self):
        biz = {"categories": [
            {"name": 'Large Pizza - 13"', "products": [
                {"id": 1, "name": "Margherita", "price": 62, "enabled": True, "is_hidden": False, "snooze_until": None},
                {"id": 2, "name": "Hidden", "price": 1, "enabled": True, "is_hidden": True}]},
            {"name": "Combo", "products": [
                {"id": 3, "name": "Freedom for 2", "price": 135, "enabled": True, "is_hidden": False,
                 "snooze_until": None}]}]}
        items, promos = freedom.parse_business(biz)
        self.assertEqual([(i.item_name, i.size_label, i.price, i.category) for i in items],
                         [("Margherita", 'Large 13"', 62.0, "Pizza"), ("Freedom for 2", None, 135.0, "Combo")])
        self.assertEqual([p.title for p in promos], ["Freedom for 2"])

    def test_talabat_menu(self):
        props = {"initialMenuState": {"promotions": [], "menuData": {
            "categories": [{"id": -3, "name": "Offers", "items": [{"id": 2}]},
                           {"id": 10, "name": "Pizza", "items": [{"id": 1}, {"id": 2}]}],
            "items": [
                {"id": 1, "name": "Classic Chicken Ranch", "price": 33, "oldPrice": -1, "hasChoices": True},
                {"id": 2, "name": "Margherita Medium", "price": 30, "oldPrice": 43, "hasChoices": True},
            ]}}}
        items, promos = talabat.parse_menu(props)
        self.assertEqual(items[0].size_label, "Base option (size chosen at checkout)")
        self.assertEqual((items[1].category, items[1].price, items[1].original_price), ("Pizza", 30.0, 43.0))
        # 1 of 2 discounted is below the menu-wide threshold, so it is listed individually
        self.assertEqual(promos[0].title, "Margherita Medium: AED 30 (was AED 43)")


class StoreRoundTripTests(unittest.TestCase):
    def test_save_and_read_latest(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "t.db")
            with patch.dict(os.environ, {"DATABASE_URL": "", "PIZZA_DATABASE_BACKEND": "sqlite"}), \
                 patch("src.db.connection.get_database_url", return_value=None):
                from src.live import store
                store.ensure_live_schema(db)
                r = store.CollectionResult(brand_code="dominos", platform_code="direct", area_name="Dubai Marina",
                                           branch_name="Dubai Marina", raw=[b"{}"])
                r.items = [store.MenuItem(item_name="Pepperoni", price=39.9, size_label="Medium", kind_hint="pizza")]
                r.fees = store.Fees(delivery_fee=8.5)
                r.promotions = [store.Promotion(title="BOGO Monday")]
                run_id = store.save_result(r, "g1", db)
                blocked = store.CollectionResult(brand_code="pizza_hut", platform_code="direct", area_name="Dubai",
                                                 status="blocked", http_status=403, error="HTTP 403")
                store.save_result(blocked, "g1", db)
                menu = store.get_latest_menu(db)
                self.assertEqual([(m["item_name"], m["compare_key"]) for m in menu],
                                 [("Pepperoni", "pizza|pepperoni|medium")])
                self.assertEqual(store.get_latest_fees(db)[0]["delivery_fee"], 8.5)
                self.assertEqual(store.get_latest_promotions(db)[0]["title"], "BOGO Monday")
                statuses = {s["source_key"]: s["last_status"] for s in store.get_sources_status(db)}
                self.assertEqual(statuses["pizza_hut|direct|dubai"], "blocked")
                self.assertEqual(store.get_raw_snapshot(run_id, db), b"{}")


if __name__ == "__main__":
    unittest.main()


class VersioningTests(unittest.TestCase):
    """Change-only storage, price-change detection and subscribers on a temp SQLite DB."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "t.db")
        self.env = patch.dict(os.environ, {"DATABASE_URL": "", "PIZZA_DATABASE_BACKEND": "sqlite"})
        self.env.start()
        from src.live import store
        self.store = store
        store.ensure_live_schema(self.db)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _run(self, prices, group):
        s = self.store
        r = s.CollectionResult(brand_code="dominos", platform_code="direct", area_name="Dubai Marina", raw=[b"x"])
        # Two rows share name/size/crust with different prices (as some Talabat menus do).
        r.items = [s.MenuItem(item_name="Pepperoni", size_label="Medium", crust="Thin", price=p, kind_hint="pizza")
                   for p in prices]
        return s.save_result(r, group, self.db)

    def test_unchanged_menu_stores_no_rows_and_changes_are_not_cross_joined(self):
        s = self.store
        first = self._run([40.0, 45.0], "g1")
        second = self._run([40.0, 45.0], "g2")
        count = s._rows("SELECT COUNT(*) AS n FROM live_menu_prices WHERE run_id = ?", (second,), self.db)[0]["n"]
        self.assertEqual(count, 0)
        self.assertEqual(len(s.get_latest_menu(self.db)), 2)
        self.assertEqual(s.get_price_changes(db_path=self.db), [])
        self._run([42.0, 45.0], "g3")
        changes = s.get_price_changes(db_path=self.db)
        self.assertEqual([(c["previous_price"], c["current_price"]) for c in changes], [(40.0, 42.0)])
        self.assertNotEqual(first, second)

    def test_subscribers(self):
        s = self.store
        self.assertEqual(s.add_subscriber("Name@Example.com", self.db), "added")
        self.assertEqual(s.add_subscriber("name@example.com", self.db), "exists")
        with self.assertRaises(ValueError):
            s.add_subscriber("not-an-email", self.db)
        token = s.active_subscribers(self.db)[0]["token"]
        self.assertTrue(s.unsubscribe(token, self.db))
        self.assertEqual(s.active_subscribers(self.db), [])
        self.assertEqual(s.add_subscriber("name@example.com", self.db), "reactivated")
