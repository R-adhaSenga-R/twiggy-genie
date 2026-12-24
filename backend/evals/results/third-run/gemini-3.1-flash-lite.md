Model: `gemini-3.1-flash-lite`. Run: 2026-12-24 21:34 UTC.

| Measure | 40 sample intents | Our 6 extra cases |
|---|---|---|
| Task success | 36 of 40 | 6 of 6 |
| Not run (provider busy) | 0 | 0 |
| Constraint violations | 0 | 0 |
| Average tool calls | 2.7 | 5.0 |
| Time per reply, median | 2.3 s | 2.1 s |
| Time per reply, slowest 5% | 6.6 s | 6.8 s |
| Average cost per task, list price | $0.0040 | $0.0060 |

**Failures**

- 1, "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian": delivery takes 39 min
- 3, "I want prawn curry": invented a dish: chicken curry; invented a dish: fish curry
- 12, "egg fried rice please": invented a dish: chicken fried rice
- 37, "jain food, gluten free": no order was placed
