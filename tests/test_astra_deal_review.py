import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import astra_deal_review as review


def packet():
    return {
        "property": {"address": "Synthetic Ave", "city": "Demo", "state": "TX",
                     "zip": "75001", "asking_price": 75000, "beds": 3, "baths": 2,
                     "sqft": 1600},
        "arv": {"median": 200000, "count": 3},
        "mao": {"rehab_estimate": 30000},
    }


def context():
    return {
        "economics": {
            "max_arv_ratio": 0.75, "repair_contingency_pct": 0.20,
            "closing_cost_pct": 0.03, "holding_cost": 5000,
            "financing_cost": 3000, "other_costs": 2000,
            "buyer_profit_reserve": 20000, "assignment_fee_target": 5000,
        },
        "buyer": {"max_purchase_price": 100000, "min_beds": 3,
                  "min_baths": 2, "min_sqft": 1500, "required_parking": True,
                  "max_commute_minutes": 45, "allowed_states": ["TX"]},
        "property_facts": {"parking_spaces": 2, "commute_minutes": 30},
        "due_diligence": {
            "comps_verified": True, "owner_authority_confirmed": True,
            "title_reviewed": True, "occupancy_confirmed": True,
            "repair_scope_inspected": True, "buyer_funds_verified": True,
            "assignment_legal_reviewed": True,
        },
    }


class TestAstraDealReview(unittest.TestCase):
    def test_fully_supported_screen_is_review_ready_not_approved(self):
        report = review.review_deal(packet(), context())
        self.assertEqual(report["decision"], "READY_FOR_HUMAN_REVIEW")
        self.assertAlmostEqual(report["economics"]["repair_budget_with_contingency"], 36000)
        self.assertAlmostEqual(report["economics"]["investor_max_purchase_before_buyer_cap"], 81553.40, places=2)
        self.assertAlmostEqual(report["economics"]["contract_price_ceiling_after_assignment"], 76553.40, places=2)
        self.assertEqual(report["economics"]["asking_price_status"], "WITHIN_SCREENING_CAP")
        self.assertTrue(report["guardrails"]["human_review_required"])
        self.assertFalse(report["guardrails"]["offer_drafted"])
        self.assertFalse(report["guardrails"]["message_sent"])

    def test_missing_evidence_holds(self):
        ctx = context()
        ctx["due_diligence"]["title_reviewed"] = False
        report = review.review_deal(packet(), ctx)
        self.assertEqual(report["decision"], "HOLD_FOR_DUE_DILIGENCE")
        self.assertEqual(report["due_diligence"]["status"], "INCOMPLETE")

    def test_missing_property_fact_does_not_pass_buybox(self):
        ctx = context()
        del ctx["property_facts"]["parking_spaces"]
        report = review.review_deal(packet(), ctx)
        self.assertEqual(report["buybox"]["status"], "BUYBOX_UNVERIFIED")
        self.assertEqual(report["decision"], "HOLD_FOR_BUYBOX_VERIFICATION")

    def test_buybox_failure_is_hard_stop(self):
        ctx = context()
        ctx["buyer"]["min_beds"] = 4
        report = review.review_deal(packet(), ctx)
        self.assertEqual(report["decision"], "OUTSIDE_BUYBOX")

    def test_ask_above_assignment_adjusted_cap_is_not_supported(self):
        data = packet()
        data["property"]["asking_price"] = 90000
        report = review.review_deal(data, context())
        self.assertEqual(report["decision"], "ECONOMICS_OUTSIDE_TARGET")

    def test_missing_economics_fails_closed(self):
        ctx = context()
        del ctx["economics"]["holding_cost"]
        with self.assertRaisesRegex(review.ReviewError, "holding_cost"):
            review.review_deal(packet(), ctx)

    def test_negative_cost_fails_closed(self):
        ctx = context()
        ctx["economics"]["holding_cost"] = -1
        with self.assertRaises(review.ReviewError):
            review.review_deal(packet(), ctx)

    def test_non_boolean_due_diligence_never_confirms(self):
        ctx = context()
        ctx["due_diligence"]["comps_verified"] = "yes"
        report = review.review_deal(packet(), ctx)
        statuses = {item["key"]: item["status"] for item in report["due_diligence"]["checks"]}
        self.assertEqual(statuses["comps_verified"], "UNCONFIRMED")
        self.assertEqual(report["decision"], "HOLD_FOR_DUE_DILIGENCE")

    def test_less_than_three_comps_blocks_review_ready(self):
        data = packet()
        data["arv"]["count"] = 2
        report = review.review_deal(data, context())
        self.assertEqual(report["due_diligence"]["checks"][0]["status"], "UNCONFIRMED")
        self.assertEqual(report["decision"], "HOLD_FOR_DUE_DILIGENCE")

    def test_commute_time_buybox_limit(self):
        ctx = context()
        ctx["property_facts"]["commute_minutes"] = 55
        report = review.review_deal(packet(), ctx)
        self.assertEqual(report["decision"], "OUTSIDE_BUYBOX")
        statuses = {item["key"]: item["status"] for item in report["buybox"]["checks"]}
        self.assertEqual(statuses["max_commute_minutes"], "FAIL")

    def test_missing_asking_price_never_becomes_review_ready(self):
        data = packet()
        data["property"]["asking_price"] = None
        report = review.review_deal(data, context())
        self.assertEqual(report["decision"], "HOLD_FOR_PRICE_VERIFICATION")

    def test_non_string_property_state_fails_closed(self):
        data = packet()
        data["property"]["state"] = 12
        with self.assertRaisesRegex(review.ReviewError, "state abbreviation"):
            review.review_deal(data, context())


if __name__ == "__main__":
    unittest.main()
