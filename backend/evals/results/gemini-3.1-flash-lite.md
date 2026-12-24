Model: `gemini-3.1-flash-lite`. Run: 2026-12-24 21:49 UTC.

| Measure | 40 sample intents | Our 6 extra cases |
|---|---|---|
| Task success | 40 of 40 | 5 of 6 |
| Not run (provider busy) | 0 | 0 |
| Constraint violations | 0 | 0 |
| Average tool calls | 2.2 | 5.0 |
| Time per reply, median | 2.1 s | 2.6 s |
| Time per reply, slowest 5% | 3.8 s | 4.6 s |
| Average cost per task, list price | $0.0033 | $0.0061 |

**Failures**

- X5-swap-for-less-spicy, "one kadai paneer please": wrong final order: [(1, 'Kadai Paneer (Large)')]
