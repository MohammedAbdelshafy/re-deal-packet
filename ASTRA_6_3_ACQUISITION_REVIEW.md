# Astra 6.3 acquisition review

This optional decision layer runs **after** the existing Offer Engine candidate filter and
re-deal-packet comp worksheet. It does not replace either tool or the JARVIS control plane.

## Local flow

1. Prepare listings through the existing Offer Engine and dedupe them against the contact log.
2. Independently verify comparable sales and enter them into re-deal-packet. Its base ARV and
   70%-rule MAO are screening values only.
3. Run the existing re-deal-packet command to produce `underwriting.json`.
4. Create a separate operator-entered context JSON with the buyer cap, transaction costs,
   profit reserve, assignment target and due-diligence confirmations.
5. Run the Astra review:

```powershell
python astra_deal_review.py --underwriting .\packet\underwriting.json --context .\deal_context.json --out .\astra-review
```

The output includes an explicit investor purchase ceiling and an assignment-adjusted contract
ceiling. Closing costs are modeled as a percentage of acquisition price; holding, financing,
other costs and buyer profit reserve are fixed inputs. Change this formula only with a reviewed
test and corresponding disclosure update.

## Required context structure

```json
{
  "economics": {
    "max_arv_ratio": 0.70,
    "repair_contingency_pct": 0.15,
    "closing_cost_pct": 0.03,
    "holding_cost": 5000,
    "financing_cost": 2500,
    "other_costs": 1500,
    "buyer_profit_reserve": 20000,
    "assignment_fee_target": 5000
  },
  "buyer": {
    "max_purchase_price": 250000,
    "min_beds": 3,
    "min_baths": 1,
    "min_sqft": 1000,
    "required_parking": true,
    "max_commute_minutes": 45,
    "allowed_states": ["MO"]
  },
  "property_facts": {"parking_spaces": 1, "commute_minutes": 30},
  "due_diligence": {
    "comps_verified": false,
    "owner_authority_confirmed": false,
    "title_reviewed": false,
    "occupancy_confirmed": false,
    "repair_scope_inspected": false,
    "buyer_funds_verified": false,
    "assignment_legal_reviewed": false
  }
}
```

The figures above are examples only. Use the correct active buyer buy box and local costs.
Missing or unknown buyer facts remain UNKNOWN. A due-diligence check counts only when the
operator supplies the JSON boolean `true`; strings such as `"yes"` do not count. At least
three usable sold comps are also required for a review-ready state. Buyer criteria may include
`max_commute_minutes`, matched against `property_facts.commute_minutes`; missing travel-time
evidence remains UNKNOWN.

## Decisions and boundaries

- `OUTSIDE_BUYBOX`: at least one known hard criterion fails.
- `ECONOMICS_OUTSIDE_TARGET`: asking price exceeds the adjusted ceiling.
- `HOLD_FOR_PRICE_VERIFICATION`: asking price was not supplied.
- `HOLD_FOR_DUE_DILIGENCE`: required evidence remains unconfirmed.
- `HOLD_FOR_BUYBOX_VERIFICATION`: required buyer facts remain unknown.
- `READY_FOR_HUMAN_REVIEW`: all supplied gates pass; this is **not** approval to offer,
  contact, sign, fund, or assign.

No MLS/County/recorder lookup, comp verification, buyer verification, legal opinion, or
listing-owner identity check is performed. The tool never generates or sends an offer.
It writes only to the explicit, new/empty output directory requested on the command line.

## OpenAI and Google developer architecture

The implementation is intentionally deterministic and standard-library-only. The future
specialist-worker boundary follows the OpenAI Agents SDK model of narrow agents, tools,
guardrails and tracing; see https://openai.github.io/openai-agents-python/ and
https://openai.github.io/openai-agents-python/guardrails/.

A future Google ADK/Gemini worker may propose data lookups, but it must pass every returned
function call through application-side authentication, authorization and validation.
A model function-call request is never permission to run a side effect. High-consequence
actions must receive separate human confirmation. See:
- https://google.github.io/adk-docs/
- https://ai.google.dev/gemini-api/docs/interactions

No OpenAI or Google API calls are made by this implementation. It remains usable offline.
