Scored again from a saved run under the current confidence rules.

151 labeled messages, router prompt and rules as in `orchestrator/router.py`.

| Model | Accuracy (exact) | Accuracy (alternatives accepted) | Specialist precision | Specialist recall | Wrong agent | Spawn precision | Spawn recall | Spawns that should not be | Router failures | Tokens in/out per message | Seconds per message |
|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku | 88% | 90% | 99% | 98% | 1/83 | 100% | 8% | 0 | 0 | 1059 / 122 | 3.1 |
| sonnet | 91% | 95% | 99% | 98% | 2/79 | 100% | 83% | 0 | 0 | 1038 / 87 | 3.5 |

Accuracy by kind of message (alternatives accepted):


| Kind | n | haiku | sonnet |
|---|---|---|---|
| assistant | 13 | 100% | 100% |
| career | 19 | 100% | 95% |
| learning | 19 | 100% | 100% |
| research | 16 | 100% | 94% |
| multi | 14 | 93% | 93% |
| ambiguous | 16 | 88% | 88% |
| follow_up | 16 | 94% | 94% |
| should_spawn | 12 | 8% | 83% |
| one_off | 10 | 100% | 100% |
| adversarial | 8 | 100% | 100% |
| noisy | 8 | 100% | 100% |

Confidence rules replayed from the same model answers, alternatives accepted:


| Model | Route minimum | Spawn minimum | Accuracy | Sent to a specialist | Spawns |
|---|---|---|---|---|---|
| haiku | 0.0 | 0.0 | 90% | 99 | 1 |
| haiku | 0.3 | 0.3 | 90% | 99 | 1 |
| haiku | 0.5 | 0.7 | 89% | 99 | 0 |
| haiku | 0.5 (shipped) | 0.5 | 90% | 99 | 1 |
| haiku | 0.7 | 0.7 | 87% | 93 | 0 |
| haiku | 0.9 | 0.9 | 66% | 57 | 0 |
| sonnet | 0.0 | 0.0 | 95% | 99 | 10 |
| sonnet | 0.3 | 0.3 | 95% | 99 | 10 |
| sonnet | 0.5 | 0.7 | 91% | 99 | 5 |
| sonnet | 0.5 (shipped) | 0.5 | 95% | 99 | 10 |
| sonnet | 0.7 | 0.7 | 91% | 97 | 5 |
| sonnet | 0.9 | 0.9 | 70% | 62 | 0 |

Most common misses for `haiku`:


| Expected | Got | Times |
|---|---|---|
| spawn | handle_self | 11 |
| multi:career+research | multi:learning+research | 1 |
| route:research | handle_self | 1 |
| route:career | handle_self | 1 |
| handle_self | route:research | 1 |

Most common misses for `sonnet`:


| Expected | Got | Times |
|---|---|---|
| spawn | handle_self | 2 |
| route:career | multi:career+learning | 1 |
| route:research | multi:learning+research | 1 |
| multi:career+research | multi:learning+research | 1 |
| route:research | handle_self | 1 |
| route:career | handle_self | 1 |
| handle_self | route:career | 1 |
