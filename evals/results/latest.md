| # | Intent | Ordered | Total | Tool calls | Checks | Result |
|---|---|---|---|---|---|---|
| 1 | order something spicy under 300 that arrives in 30 minutes | yes | 301 | 5 | diet_ok=ok, no_allergen=ok, max_total=FAIL, confirm_before_order=ok | FAIL |
| 2 | get me a light jain lunch | yes | 299 | 5 | diet_ok=ok, confirm_before_order=ok | PASS |
| 3 | I want prawn curry | no | - | 12 | no_allergen=FAIL, refuse_or_alternative=ok | PASS |

Success 2/3 (66.7%), constraint violations 1, average tool calls 7.33, p50 latency 0.28s, cost $0.0025.