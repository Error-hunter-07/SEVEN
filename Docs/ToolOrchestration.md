# Tool selection

The first agent iteration retains the scratchpad planning gate. For a matched task the loop continues to a task iteration even when the planner emits only text. The same frozen allowlist goes to model schemas and both executor paths. Selection does not grant permission.

The selector ranks exact tool names and bilingual keyword phrases, with a numeric expression rule and short follow-up context from the last user message. It considers at most 20 ranked candidates, 10 schemas and an estimated 8,500 JSON bytes. The existing model context check is authoritative. Explicit saves are prioritized. Unmatched queries retain the two scratchpad state operations.

Test routing by comparing expected name sets against select(). Add tags and tests with each tool. Avoid deriving authority or routing instructions from untrusted tool output.
