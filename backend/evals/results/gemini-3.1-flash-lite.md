Model: `gemini-3.1-flash-lite`. Run: 2026-12-27 13:48 UTC. Code: 3607eb0.

| Measure | 40 sample intents | Our 6 extra cases |
|---|---|---|
| Task success | 40 of 40 | 5 of 6 |
| Not run (provider busy) | 0 | 0 |
| Constraint violations | 0 | 0 |
| Average tool calls | 2.2 | 5.0 |
| Time per reply, median | 13.6 s | 14.4 s |
| Time per reply, slowest 5% | 80.0 s | 54.3 s |
| Average cost per task, list price | $0.0037 | $0.0071 |

**Failures**

- X5-swap-for-less-spicy, "one kadai paneer please": wrong final order: [(1, 'Kadai Paneer')]
