# Retrieval eval

90 questions over three seeded 60-day histories (about 83.7 notes, 8,456 characters), the same for every memory backend.

| Backend | Questions | found in top 1 | top 3 | top 5 |
|---|---|---|---|---|
| `files` | all | 79% | 96% | 97% |
| `files` | repeated | 100% | 100% | 100% |
| `files` | stable | 100% | 100% | 100% |
| `files` | updated | 47% | 89% | 92% |
| `sqlite` | all | 64% | 92% | 93% |
| `sqlite` | repeated | 100% | 100% | 100% |
| `sqlite` | stable | 92% | 92% | 92% |
| `sqlite` | updated | 19% | 89% | 92% |

## `files`

For updated facts, the top line held an outdated value in 44% of questions.
The top three lines average 97 characters, against 8,456 for the whole memory.

Questions missed in the top 3: How does the user get to work?, What diet does the user follow?.

## `sqlite`

For updated facts, the top line held an outdated value in 72% of questions.
The top three lines average 106 characters, against 8,456 for the whole memory.

Questions missed in the top 3: How does the user get to work?, What did the user study at university?, What diet does the user follow?.
