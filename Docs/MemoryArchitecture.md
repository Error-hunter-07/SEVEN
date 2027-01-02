# SEVEN memory architecture

![Memory classification](MemoryClassification.png)

## Storage boundaries

| Component | Storage | Role |
| --- | --- | --- |
| Conversation history | In-process history, SQLite session snapshots and turns | Recent model messages and crash recovery |
| Scratchpad | In-memory object | Current task plan, execution status and tool output |
| Working memory | SQLite | Session notes and scoped reflection directives |
| Semantic memory | Chroma | Versioned facts and preferences |
| Episodic memory | Chroma | Session summaries and archived source episodes |
| Knowledge graph | SQLite | Global entities, relationships and supporting memory links |
| Durable jobs | SQLite | Extraction batches, chunk summaries, reflections and replay state |

## Scratchpad

![Scratchpad](Scratchpad.png)

`Scratchpad.begin_task` resets task planning, execution status and tool outputs before context construction. Session notes and memory updates have a separate lifecycle. Tool updates validate supported fields and scalar values. Agent progress records execution events separately from the planned next step. The scratchpad remains process-local and is reset at session end.

## Working memory and reflections

![Working memory and reflections](WorkingMemoryAndReflections.png)

The working-memory tool writes session-owned rows through its database client. Reads filter active, unexpired records. Tool updates include the owning session ID. Reflection jobs review chunk narratives and session goals, then store directives with scope, confidence and expiry. Prompt construction selects eligible global directives and directives belonging to the current session. Session-end consolidation reviews reflections for retention or promotion. Expired working rows are pruned during lifecycle maintenance.

## Episodic memory

![Episodic memory](EpisodicMemory.png)

Completed turns are persisted in SQLite. A rolling chunk job summarizes each five-turn interval and records the covered range and receipt. Partial chunks are flushed on shutdown. Session finalization writes an episode to Chroma using a stable session-derived ID, then atomically queues graph work and closes the session. Failed writes retain the finalization record and backup.

Recent and oldest browsing sorts eligible episodes before limiting results. Semantic episode searches can apply a date filter before similarity ranking. Archived sources are excluded from normal recall and retained for evidence. Maintenance merges batches of 20 eligible episodes at escalating age thresholds of 180, 365 and 730 days. Failed merges leave sources intact.

## Semantic memory

![Semantic memory](SemanticMemory.png)

Eligible turns append to a collecting SQLite job. Five turns release it for extraction; startup and shutdown can release a partial batch. The worker reuses a persisted extraction result on replay and supplies the originating session ID and stable fact identities.

The promotion policy rejects temporary instructions and ineligible facts. Similarity search finds candidates for claim comparison. Duplicates reinforce existing facts, clear corrections create superseding versions, and ambiguous candidates remain pending with references in the SQLite memory review queue. Pending and superseded facts are excluded from current recall. The review queue is available for a future UI workflow.

Semantic maintenance applies only newly elapsed 30-day decay cycles. The lifecycle uses a 0.98 multiplier per cycle, prunes below the importance floor and reduces overflow toward the configured target.

## Global knowledge graph

![Knowledge graph](KnowledgeGraph.png)

Session finalization queues evidence for the manual `/sleep` command. The scheduler hydrates memory IDs with their texts, extracts entities, resolves them against the global graph and proposes operations against a preview. Validation checks supplied IDs and operation rules. Graph changes, evidence links and the queue acknowledgement commit together. Failed sessions remain pending while other sessions can be processed in that cycle.

![Knowledge graph query](KnowledgeGraphQuery.png)

Querying combines exact, alias, keyword and semantic candidates. The ranking service selects bounded seeds and traverses active relationships within node and hop limits. Evidence links connect graph nodes and edges to their source memories across sessions.

## Semantic recall

![Semantic recall](SemanticRecall.png)

A query is embedded and searched in Chroma. Current recall filters superseded and pending candidates; explicit searches can update access metadata. Version inspection follows supersession links to historical records.

## Related guides

- [Session lifecycle and recovery](SessionFlow.md)
- [Tool execution](ToolArchitecture.md)
- [All architecture diagrams](README.md)

## Background summary quality and recovery

For CPU inference set `BACKGROUND_LLM_MODEL_PATH` to the downloaded Qwen3.5-2B-Q4_K_M.gguf file and `BACKGROUND_LLM_MODEL` to its filename. Use a Qwen3.5-compatible llama.cpp server with reasoning off. Restart SEVEN to apply. This server also handles extraction and reflection. Blank settings preserve the main-model fallback. Weights and personal configuration stay local.

Turn warnings remain in structured receipts. The chunk worker strips old warning headers from assistant replies, retries thin output once and uses bounded excerpts from every turn if generation fails. Session summaries preserve the source narrative on validation failure. A length check cannot establish factual accuracy.

Periodic and shutdown reflections share a durable ID for identical evidence. The episode is committed before waiting for reflection completion. Existing jobs retain their original IDs. Graph processing defers a queue row if evidence loading raises, while pruned records may still be absent.
