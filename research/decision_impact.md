# Research: how many final decisions change with each method?

Whole use case on customer slices of `out`, rules_only vs the method on the same slice; decisions after policy_guard.

| Method | Customers | Model calls | Cost | Categorise time | Decisions changed vs rules | Offer amounts changed | Planted right (rules) | Planted right (method) |
|---|---|---|---|---|---|---|---|---|
| hybrid | 50 | 52 | $1.8151 | 280 s | 0 | 0 | 50/50 | 50/50 |
| model_only | 10 | 73 | $2.5751 | 415 s | 0 | 0 | 10/10 | 10/10 |

Changed decisions and budget notes:

- none

Slice groups (customer numbers): planted offer 1-15; planted refer 61-65; refer (large credit / gift) 76-80; planted no-offer 91-95; no-offer (salary history) 106-108; look-alike, one signal 111-113; look-alike, bank mortgage 121-123; ordinary 131-141. model_only slice: [1, 2, 5, 61, 62, 77, 91, 106, 111, 131].
