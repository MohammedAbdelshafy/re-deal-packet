#!/usr/bin/env python3
"""Astra 6.3 deterministic real-estate deal review.

Consumes re-deal-packet underwriting.json plus operator-entered context.
No listing scrape, comp verification, network calls, offer generation,
outreach, contracts, or investment recommendation is performed.
"""
from __future__ import annotations
import argparse, json, math
from pathlib import Path

DUE_DILIGENCE_KEYS = (
    "comps_verified", "owner_authority_confirmed", "title_reviewed",
    "occupancy_confirmed", "repair_scope_inspected", "buyer_funds_verified",
    "assignment_legal_reviewed",
)
ECONOMICS_KEYS = (
    "max_arv_ratio", "repair_contingency_pct", "closing_cost_pct",
    "holding_cost", "financing_cost", "other_costs", "buyer_profit_reserve",
    "assignment_fee_target",
)

class ReviewError(ValueError):
    """Invalid review input."""

def _number(value, label, *, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool):
        raise ReviewError(f"{label} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReviewError(f"{label} must be a finite number") from exc
    if not math.isfinite(result) or result < 0:
        raise ReviewError(f"{label} must be finite and non-negative")
    return result

def _load_json(path):
    file_path = Path(path)
    if file_path.is_symlink() or not file_path.is_file() or file_path.stat().st_size > 4 * 1024 * 1024:
        raise ReviewError(f"Invalid or oversized input file: {file_path}")
    try:
        return json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReviewError(f"Cannot read JSON input: {file_path}") from exc

def _buybox_check(prop, buyer, facts):
    checks, hard_fail, unknown = [], False, False
    def check(key, label, actual, minimum=None, maximum=None):
        nonlocal hard_fail, unknown
        if actual is None:
            status, detail = "UNKNOWN", "Property fact was not supplied; verify from a reliable source."
            unknown = True
        elif minimum is not None and actual < minimum:
            status, detail = "FAIL", f"{label} {actual} is below required minimum {minimum}."
            hard_fail = True
        elif maximum is not None and actual > maximum:
            status, detail = "FAIL", f"{label} {actual} exceeds permitted maximum {maximum}."
            hard_fail = True
        else:
            status, detail = "PASS", f"{label} meets the supplied buyer criterion."
        checks.append({"key": key, "label": label, "status": status, "detail": detail})

    for key, field, label in (("min_beds", "beds", "Bedrooms"),
                              ("min_baths", "baths", "Bathrooms"),
                              ("min_sqft", "sqft", "Living area (sqft)")):
        if key in buyer:
            check(key, label, _number(prop.get(field), f"property.{field}", optional=True),
                  minimum=_number(buyer[key], f"buyer.{key}"))
    if buyer.get("required_parking") is True:
        check("required_parking", "Parking spaces",
              _number(facts.get("parking_spaces"), "property_facts.parking_spaces", optional=True),
              minimum=1)
    if "max_commute_minutes" in buyer:
        check("max_commute_minutes", "Commute time (minutes)",
              _number(facts.get("commute_minutes"), "property_facts.commute_minutes", optional=True),
              maximum=_number(buyer["max_commute_minutes"], "buyer.max_commute_minutes"))
    if "allowed_states" in buyer:
        states = buyer["allowed_states"]
        if not isinstance(states, list) or not all(isinstance(x, str) for x in states):
            raise ReviewError("buyer.allowed_states must be an array of state strings")
        state = prop.get("state")
        if state is not None and not isinstance(state, str):
            raise ReviewError("property.state must be a state abbreviation string")
        if not state:
            checks.append({"key": "allowed_states", "label": "Property state", "status": "UNKNOWN",
                           "detail": "Property state was not supplied; verify it."})
            unknown = True
        elif state.upper() not in {x.upper() for x in states}:
            checks.append({"key": "allowed_states", "label": "Property state", "status": "FAIL",
                           "detail": f"Property state {state} is not included in the buyer's allowed states."})
            hard_fail = True
        else:
            checks.append({"key": "allowed_states", "label": "Property state", "status": "PASS",
                           "detail": f"Property state {state} is within the buyer's allowed states."})
    return {"status": "OUTSIDE_BUYBOX" if hard_fail else
            "BUYBOX_UNVERIFIED" if unknown else "BUYBOX_PASS", "checks": checks}

def review_deal(underwriting, context):
    """Build an evidence-aware, buyer-aware screening decision."""
    if not isinstance(underwriting, dict) or not isinstance(context, dict):
        raise ReviewError("underwriting and context must be JSON objects")
    prop, arv_data, mao_data = (underwriting.get("property") or {},
                                underwriting.get("arv") or {},
                                underwriting.get("mao") or {})
    if not all(isinstance(x, dict) for x in (prop, arv_data, mao_data)):
        raise ReviewError("Underwriting packet is missing property, arv or mao objects")
    economics = context.get("economics") or {}
    buyer, facts, diligence = (context.get("buyer") or {},
                               context.get("property_facts") or {},
                               context.get("due_diligence") or {})
    if not all(isinstance(x, dict) for x in (economics, buyer, facts, diligence)):
        raise ReviewError("economics, buyer, property_facts and due_diligence must be objects")
    missing = [key for key in ECONOMICS_KEYS if key not in economics]
    if missing:
        raise ReviewError("Missing required economics inputs: " + ", ".join(missing))
    arv = _number(arv_data.get("median"), "underwriting.arv.median", optional=True)
    rehab = _number(mao_data.get("rehab_estimate"), "underwriting.mao.rehab_estimate", optional=True)
    if arv is None or rehab is None:
        missing.append("verified_arv_or_rehab_estimate")
    if missing:
        raise ReviewError("Cannot calculate deal cap; missing: " + ", ".join(missing))

    ratio = _number(economics["max_arv_ratio"], "economics.max_arv_ratio")
    contingency = _number(economics["repair_contingency_pct"], "economics.repair_contingency_pct")
    closing_pct = _number(economics["closing_cost_pct"], "economics.closing_cost_pct")
    if ratio <= 0 or ratio > 1 or contingency > 2 or closing_pct > 1:
        raise ReviewError("Ratios must be plausible: max_arv_ratio in (0,1], contingency <= 2, closing_cost_pct <= 1")
    holding, finance, other = (_number(economics[k], "economics." + k)
                               for k in ("holding_cost", "financing_cost", "other_costs"))
    profit_reserve = _number(economics["buyer_profit_reserve"], "economics.buyer_profit_reserve")
    assignment = _number(economics["assignment_fee_target"], "economics.assignment_fee_target")
    repair_with_contingency = rehab * (1 + contingency)
    pre_purchase_budget = arv * ratio - repair_with_contingency - holding - finance - other - profit_reserve
    investor_cap = max(0.0, pre_purchase_budget / (1 + closing_pct))
    buyer_cap = _number(buyer.get("max_purchase_price"), "buyer.max_purchase_price", optional=True)
    investor_cap_after_buyer_limit = min(investor_cap, buyer_cap) if buyer_cap is not None else investor_cap
    contract_cap = max(0.0, investor_cap_after_buyer_limit - assignment)
    asking = _number(prop.get("asking_price"), "property.asking_price", optional=True)
    price_status = "ASKING_NOT_SUPPLIED" if asking is None else (
        "WITHIN_SCREENING_CAP" if asking <= contract_cap else "ASKING_ABOVE_CONTRACT_CAP")
    buybox = _buybox_check(prop, buyer, facts)

    comp_count = _number(arv_data.get("count"), "underwriting.arv.count", optional=True)
    diligence_checks = [{
        "key": "minimum_comp_count",
        "status": "CONFIRMED" if comp_count is not None and comp_count >= 3 else "UNCONFIRMED",
        "detail": f"{comp_count:g} usable comps supplied; at least 3 are required for this screen." if comp_count is not None
                  else "Comparable count is missing from the underwriting packet.",
    }]
    for key in DUE_DILIGENCE_KEYS:
        value = diligence.get(key)
        diligence_checks.append({"key": key,
            "status": "CONFIRMED" if value is True else "UNCONFIRMED",
            "detail": "Operator marked this check confirmed." if value is True
                      else "Required evidence has not been confirmed."})
    diligence_complete = all(x["status"] == "CONFIRMED" for x in diligence_checks)
    if buybox["status"] == "OUTSIDE_BUYBOX":
        decision = "OUTSIDE_BUYBOX"
    elif price_status == "ASKING_NOT_SUPPLIED":
        decision = "HOLD_FOR_PRICE_VERIFICATION"
    elif price_status == "ASKING_ABOVE_CONTRACT_CAP":
        decision = "ECONOMICS_OUTSIDE_TARGET"
    elif not diligence_complete:
        decision = "HOLD_FOR_DUE_DILIGENCE"
    elif buybox["status"] != "BUYBOX_PASS":
        decision = "HOLD_FOR_BUYBOX_VERIFICATION"
    else:
        decision = "READY_FOR_HUMAN_REVIEW"

    return {
        "schema_version": "1.0", "engine": "astra-6.3-real-estate-review",
        "decision": decision, "decision_is_advisory": True,
        "property": {k: prop.get(k) for k in ("address", "city", "state", "zip", "asking_price")},
        "economics": {
            "arv_input": arv, "usable_comp_count": comp_count,
            "max_arv_ratio": ratio, "repair_estimate": rehab,
            "repair_contingency_pct": contingency,
            "repair_budget_with_contingency": round(repair_with_contingency, 2),
            "closing_cost_pct_of_purchase_price": closing_pct,
            "holding_cost": holding, "financing_cost": finance, "other_costs": other,
            "buyer_profit_reserve": profit_reserve,
            "investor_max_purchase_before_buyer_cap": round(investor_cap, 2),
            "buyer_max_purchase_price": buyer_cap, "assignment_fee_target": assignment,
            "contract_price_ceiling_after_assignment": round(contract_cap, 2),
            "asking_price": asking,
            "asking_vs_contract_ceiling": round(asking-contract_cap, 2) if asking is not None else None,
            "asking_price_status": price_status,
            "formula": "(ARV × max_ARV_ratio − rehab × (1 + contingency) − holding − financing − other − buyer_profit_reserve) / (1 + closing_cost_pct), then apply buyer cap and subtract assignment fee",
            "assumptions": [
                "All cost and deal inputs are operator-supplied and unverified by this tool.",
                "Closing costs are modeled as a percentage of acquisition purchase price.",
                "Buyer profit reserve is a required cash margin in the screening formula, not guaranteed profit.",
                "Assignment fee target is subtracted from the investor's maximum purchase price.",
                "Taxes, resale costs, utilities, insurance, liens, title defects, financing terms and unmodeled overruns are not independently modeled.",
                "The 70% rule in the base packet is a heuristic; this review uses the explicit max_arv_ratio supplied here.",
            ],
        },
        "buybox": buybox,
        "due_diligence": {"status": "COMPLETE" if diligence_complete else "INCOMPLETE",
                          "checks": diligence_checks},
        "guardrails": {
            "comps_independently_verified": False, "listing_or_owner_independently_verified": False,
            "offer_drafted": False, "message_sent": False, "contract_created_or_signed": False,
            "investment_advice": False, "human_review_required": True,
            "next_action": "Review evidence and assumptions with the buyer and qualified local professionals; do not submit an offer solely from this screen.",
        },
    }

def render_markdown(report):
    e = report["economics"]
    asking = "not supplied" if e["asking_price"] is None else "$" + format(e["asking_price"], ",.0f")
    lines = [
        "# Astra 6.3 — Property acquisition review", "",
        f"**Decision: {report['decision']}**", "",
        "Advisory screening only. Numbers and confirmations are operator-entered; this tool does not verify a property, comps, title, buyer funds or legal eligibility.",
        "", "## Price ceiling", "",
        f"- ARV input: ${e['arv_input']:,.0f}",
        f"- Rehab + contingency: ${e['repair_budget_with_contingency']:,.0f}",
        f"- Investor max purchase (before buyer cap): ${e['investor_max_purchase_before_buyer_cap']:,.0f}",
        f"- Contract ceiling after buyer cap and assignment fee: ${e['contract_price_ceiling_after_assignment']:,.0f}",
        f"- Asking price: {asking}", f"- Price status: {e['asking_price_status']}",
        "", "## Buyer buy-box", "", f"Status: **{report['buybox']['status']}**", "",
    ]
    for item in report["buybox"]["checks"]:
        lines.append(f"- {item['status']}: {item['label']} — {item['detail']}")
    lines += ["", "## Due diligence", "", f"Status: **{report['due_diligence']['status']}**", ""]
    for item in report["due_diligence"]["checks"]:
        lines.append(f"- {item['status']}: {item['key']}")
    lines += [
        "", "## Required human actions", "",
        "- Verify sold comps and adjustments from reliable local sources.",
        "- Confirm ownership/authority, occupancy, title, access, liens and property condition.",
        "- Obtain a scoped repair estimate and confirm transaction/holding/financing costs.",
        "- Verify buyer capacity and legal assignment structure in the relevant jurisdiction.",
        "- Review final numbers before any offer or contact.", "",
        "No offer, contract, outreach or external action was created.", "",
    ]
    return "\n".join(lines)

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--underwriting", required=True, help="Existing re-deal-packet underwriting.json")
    parser.add_argument("--context", required=True, help="Operator-entered buyer, cost and diligence JSON")
    parser.add_argument("--out", required=True, help="New output directory (must not contain existing review files)")
    args = parser.parse_args(argv)
    try:
        underwriting = _load_json(args.underwriting)
        context = _load_json(args.context)
        report = review_deal(underwriting, context)
        out = Path(args.out)
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise ReviewError("Output directory must be new or empty; refusing to overwrite.")
        out.mkdir(parents=True, exist_ok=True)
        (out / "astra_deal_review.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "astra_deal_review.md").write_text(render_markdown(report), encoding="utf-8")
        print(json.dumps({"decision": report["decision"], "output": str(out.resolve())}, indent=2))
        return 0
    except (ReviewError, OSError) as exc:
        parser.exit(2, f"astra-deal-review: {exc}\n")

if __name__ == "__main__":
    raise SystemExit(main())
