Model: `gemini-3.5-flash-lite`. Run: 2026-12-24 21:18 UTC.

| Measure | 40 sample intents | Our 6 extra cases |
|---|---|---|
| Task success | 31 of 32 | 5 of 5 |
| Not run (provider busy) | 7 | 1 |
| Constraint violations | 0 | 0 |
| Average tool calls | 3.4 | 5.2 |
| Time per reply, median | 5.0 s | 5.2 s |
| Time per reply, slowest 5% | 15.1 s | 9.2 s |
| Average cost per task, list price | $0.0053 | $0.0079 |

**Failures**

- 10, "chinese food, I am allergic to soy": did not explain the allergy conflict
