# Tool selection

The first agent iteration retains the scratchpad planning gate. For a matched task the loop continues to a task iteration even when the planner emits only text. The same frozen allowlist goes to model schemas and both executor paths. Selection does not grant permission.

The selector ranks exact tool names and bilingual keyword phrases, with a numeric expression rule and short follow-up context from the last user message. It considers at most 20 ranked candidates, 10 schemas and an estimated 8,500 JSON bytes. The existing model context check is authoritative. Explicit saves are prioritized. Unmatched queries retain the two scratchpad state operations.

Test routing by comparing expected name sets against select(). Add tags and tests with each tool. Avoid deriving authority or routing instructions from untrusted tool output.

## Initial verification

After a verified task operation, the selector can rerank up to twice per turn using only successful operation names. For example, list_directory makes read_file relevant. Only predefined read dependencies receive a boost. Every follow-up still requires independent permission. The agent never ranks using file or clipboard text.

The 26-tool Windows catalog selected 3.5 schemas on average over six queries (greeting, battery plus time, past conversation, CPU and RAM, unit conversion, arithmetic). Over 300 local calls, selection averaged 0.30 ms. All 12 required-name fixtures in tests/tools/test_routing_cases.py passed. This small fixture set measures routing, not general model accuracy. Live checks with an isolated scratchpad verified calculate(714 * 93) and Tokyo time using the real handlers.

The first planning request receives an ephemeral list of future candidates. This avoids guessing names before task schemas are available. Model previews are suppressed for a planning answer that will be discarded. Follow-ups use the prior user message and exclude tagged tool-result context.
