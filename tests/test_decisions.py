import unittest

import pandas as pd

from src.live import decisions as dc


def _menu(rows):
    return pd.DataFrame([{"Brand": b, "platform_code": p, "area_name": a, "compare_key": k, "price": v,
                          "original_price": o, "size_label": None} for b, p, a, k, v, o in rows])


def _fees(rows):
    return pd.DataFrame([{"Brand": b, "platform_code": p, "area_name": a, "delivery_fee": d, "service_fee": None,
                          "service_fee_pct": None, "service_fee_cap": None, "small_order_fee": sf,
                          "small_order_threshold": st, "minimum_order": mn, "delivery_eta": "30 min"}
                         for b, p, a, d, sf, st, mn in rows])


K = "pizza|pepperoni|medium"
MENU = _menu([("Pizza Hut", "talabat", "Marina", K, 50, None), ("Domino's", "talabat", "Marina", K, 40, None),
              ("Domino's", "direct", "Marina", K, 45, None), ("Papa John's", "talabat", "Marina", K, 60, 80),
              ("Freedom Pizza", "talabat", "Marina", "pizza|margherita|medium", 30, None)])
FEES = _fees([("Pizza Hut", "talabat", "Marina", 9.5, None, None, 15), ("Domino's", "talabat", "Marina", 0, None, None, 10),
              ("Domino's", "direct", "Marina", 8.5, 3, 60, 0), ("Papa John's", "talabat", "Marina", 0, None, None, 20),
              ("Freedom Pizza", "talabat", "Marina", 0, None, None, 20)])


class CheckoutTests(unittest.TestCase):
    def test_fees_are_added_and_small_order_fee_applies_below_threshold(self):
        q = dc.channel_quotes(MENU, FEES, {K: 1})
        pay = {r.Channel: r.Payable for r in q.itertuples()}
        self.assertEqual(pay["Pizza Hut · Talabat"], 59.5)
        self.assertEqual(pay["Domino's · Talabat"], 40.0)
        self.assertEqual(pay["Domino's · Brand website"], 45 + 8.5 + 3)  # below the AED 60 threshold

    def test_incomplete_channels_are_not_ranked(self):
        q = dc.channel_quotes(MENU, FEES, {K: 1})
        fp = q[q["Brand"] == "Freedom Pizza"]
        self.assertTrue(fp.empty)  # lists a different recipe only
        q2 = dc.channel_quotes(MENU, FEES, {K: 1, "pizza|margherita|medium": 1})
        self.assertFalse(q2[q2["Brand"] == "Pizza Hut"].iloc[0]["Complete"])
        self.assertTrue(q2[q2["Complete"]].empty)

    def test_gap_is_split_into_items_and_fees(self):
        q = dc.channel_quotes(MENU, FEES, {K: 1})
        f = dc.hut_vs_field(q, "Marina")
        self.assertEqual(f["gap"], 19.5)
        self.assertEqual(f["items_gap"], 10.0)
        self.assertEqual(f["fees_gap"], 9.5)
        self.assertEqual(f["rank"], 3)  # Domino's x2 are cheaper; Papa John's (60) is dearer
        levers = {o["Lever"]: o["Possible"] for o in dc.ways_to_close(f)}
        self.assertFalse(levers["Waive delivery fee"])  # 9.5 < 19.5

    def test_scope_limits_to_core_rivals(self):
        m = _menu([("Pizza Hut", "talabat", "M", K, 1, None), ("Dodo Pizza", "talabat", "M", K, 1, None),
                   ("Domino's", "talabat", "M", K, 1, None)])
        self.assertEqual(set(dc.scope(m, False)["Brand"]), {"Pizza Hut", "Domino's"})
        self.assertEqual(len(dc.scope(m, True)), 3)


class OfferTests(unittest.TestCase):
    def setUp(self):
        q = dc.channel_quotes(MENU, FEES, {K: 1})
        self.grid = dc.scenario_grid(MENU, FEES, {"One": {K: 1}})
        self.assertEqual(len(self.grid), 1)

    def test_offer_kinds_and_minimum_spend(self):
        self.assertEqual(dc.apply_offer(50, 9.5, 59.5, dc.Offer("flat", 5)), (54.5, 5))
        self.assertEqual(dc.apply_offer(50, 9.5, 59.5, dc.Offer("pct", 10)), (54.5, 5))
        self.assertEqual(dc.apply_offer(50, 9.5, 59.5, dc.Offer("free_delivery")), (50.0, 9.5))
        self.assertEqual(dc.apply_offer(50, 9.5, 59.5, dc.Offer("flat", 5, min_spend=80)), (59.5, 0.0))

    def test_credit_for_share_and_curve(self):
        need = dc.credit_for_share(self.grid, 1.0, "Rival payable")
        self.assertEqual(need, 19.5)
        curve = dc.credit_curve(self.grid, "Rival payable")
        self.assertEqual(curve[curve["Credit"] == 19.5]["Share"].iloc[0], 1.0)
        self.assertEqual(curve[curve["Credit"] == 19.25]["Share"].iloc[0], 0.0)

    def test_local_credits_never_cost_more_than_blanket(self):
        g = pd.DataFrame({"Hut payable": [100, 80, 60], "Rival median": [90, 80, 70]})
        b = dc.blanket_vs_local(g)
        self.assertEqual(b["blanket_cost"], 30)
        self.assertEqual(b["local_cost"], 10)


class AreaTests(unittest.TestCase):
    def test_area_pressure_flags(self):
        li = pd.DataFrame([
            {"area_name": "A", "emirate_code": "DXB", "Brand": "Pizza Hut", "rank_position": 6, "total_listed": 50, "rating": 4.0,
             "delivery_fee": 9.5, "minimum_order": 15, "delivery_minutes": 50},
            {"area_name": "A", "emirate_code": "DXB", "Brand": "Domino's", "rank_position": 1, "total_listed": 50, "rating": 4.5,
             "delivery_fee": 0, "minimum_order": 10, "delivery_minutes": 30}])
        ap = dc.area_position(li)
        row = ap.iloc[0]
        self.assertEqual(row["Fee gap"], 9.5)
        self.assertEqual(row["ETA gap"], 20)
        self.assertIn("fee", row["Pressure"])
        self.assertIn("speed", row["Pressure"])
        self.assertIn("rating", row["Pressure"])


class FinanceTests(unittest.TestCase):
    def test_contribution_and_breakeven(self):
        p = dc.Pilot(aov=100, cogs_pct=30, commission_pct=20, delivery_cost=6, credit=5, partner_pct=0,
                     weekly_orders=100, uplift_pct=20, redeem_pct=100, weeks=1, hurdle=10)
        r = dc.pilot_result(p)
        self.assertAlmostEqual(r["contribution_per_order"], 44)
        # net = 100*0.2*44 - 120*5 = 880 - 600
        self.assertAlmostEqual(r["net_pilot"], 280)
        self.assertAlmostEqual(r["breakeven_uplift_pct"], 5 / 39 * 100)
        self.assertAlmostEqual(r["affordable_credit"], 34)
        zero = dc.pilot_result(dc.Pilot(aov=100, cogs_pct=30, commission_pct=20, delivery_cost=6, credit=5,
                                        weekly_orders=100, uplift_pct=100 * 5 / 39))
        self.assertAlmostEqual(zero["net_pilot"], 0, places=6)

    def test_partner_funding_and_cash_bridge(self):
        p = dc.Pilot(credit=10, partner_pct=50, weekly_orders=70, uplift_pct=0, redeem_pct=100, reimb_days=14)
        self.assertEqual(dc.net_credit(p), 5)
        self.assertAlmostEqual(dc.pilot_result(p)["cash_bridge"], 70 * 10 * 0.5 * 2)

    def test_upside_probability(self):
        p = dc.Pilot(aov=100, cogs_pct=30, commission_pct=20, delivery_cost=6, credit=10, weekly_orders=100,
                     uplift_pct=5, upside_uplift_pct=50, weeks=1)
        base = dc.pilot_result(p)["net_pilot"]
        self.assertLess(base, 0)
        prob = dc.upside_probability(p)
        up = dc.pilot_result(dc.replace(p, uplift_pct=50))["net_pilot"]
        self.assertAlmostEqual(prob * up + (1 - prob) * base, 0, places=6)

    def test_never_pays_back_when_credit_exceeds_contribution(self):
        p = dc.Pilot(aov=40, cogs_pct=50, commission_pct=30, delivery_cost=6, credit=5)
        self.assertEqual(dc.pilot_result(p)["breakeven_uplift_pct"], float("inf"))


class MarketTests(unittest.TestCase):
    def test_discount_depth_and_blanket_detection(self):
        m = pd.DataFrame([{"Brand": "A", "price": 5, "original_price": 10, "kind": "x"},
                          {"Brand": "A", "price": 10, "original_price": None, "kind": "x"},
                          {"Brand": "B", "price": 8, "original_price": 10, "kind": "x"}])
        d = dc.discount_depth(m).set_index("Brand")
        self.assertEqual(d.loc["A", "Share of menu on sale %"], 50.0)
        self.assertEqual(d.loc["B", "Share of menu on sale %"], 100.0)
        self.assertEqual(d.loc["A", "Median discount %"], 50.0)

    def test_stated_inches(self):
        m = pd.DataFrame([{"compare_key": "pizza|a|medium", "size_label": 'Medium 10"'},
                          {"compare_key": "pizza|a|large", "size_label": None}])
        self.assertEqual(dc.stated_inches(m), {"medium": 10.0})


if __name__ == "__main__":
    unittest.main()


class RivalWatchTests(unittest.TestCase):
    def test_moves_collapse_into_campaign_lines(self):
        from src.live.analysis import summarize_moves
        rows = [{"Brand": "Domino's", "Platform": "Talabat", "platform_code": "talabat", "item_name": f"Item {i}",
                 "size_label": "", "previous_price": 50, "current_price": 30} for i in range(6)]
        rows.append({"Brand": "Papa John's", "Platform": "Talabat", "platform_code": "talabat", "item_name": "Solo",
                     "size_label": "", "previous_price": 20, "current_price": 22})
        s = summarize_moves(pd.DataFrame(rows)).set_index("Brand")
        self.assertEqual(s.loc["Domino's", "items"], 6)
        self.assertIn("discount starting", s.loc["Domino's", "headline"])
        self.assertNotIn("discount", s.loc["Papa John's", "headline"])  # a single small rise is not a campaign

    def test_minor_items_are_not_offers(self):
        from src.live.analysis import is_minor_offer
        self.assertTrue(is_minor_offer("Aquafina Water Bottle - 500 Ml: AED 3 (was AED 5)"))
        self.assertTrue(is_minor_offer("BBQ Sauce: AED 2.4 (was AED 4)"))
        self.assertFalse(is_minor_offer("Any 3 large pizzas and 2 sides"))
