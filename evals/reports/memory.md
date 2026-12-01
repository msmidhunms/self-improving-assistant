Model: `haiku` for writing the plan and answering. 60 simulated days, 30 questions per run (12 stable, 6 repeated, 12 updated), 3 seeds, so 90 answers per condition.

| Condition | Recall | Stable | Repeated | Updated: newest | Updated: old value | Notes | Chars | Hidden by index cap | Dreams applied | Dream tokens in/out per run |
|---|---|---|---|---|---|---|---|---|---|---|
| none | 93% | 100% | 100% | 83% | 0% | 84 | 8,373 | 4.3 | - | - |
| daily | 99% | 100% | 100% | 97% | 0% | 31 | 2,533 | 0.0 | 180/180 | 204k / 120k |
| weekly | 100% | 100% | 100% | 100% | 0% | 48 | 3,049 | 0.0 | 24/24 | 36k / 41k |
| empty | 0% | 0% | 0% | 0% | 0% | 0 | 0 | 0.0 | - | - |

Recall for each seed:

| Condition | seed 7 | seed 8 | seed 9 |
|---|---|---|---|
| none | 93% | 93% | 93% |
| daily | 100% | 100% | 97% |
| weekly | 100% | 100% | 100% |
| empty | 0% | 0% | 0% |
