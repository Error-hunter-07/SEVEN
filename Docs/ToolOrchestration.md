# Tool selection and answer generation

SEVEN runs a staged pipeline for interactive chat. The desktop receives progress events and final-answer previews. The executor remains responsible for permissions, argument validation, task budgets and durable write receipts.

## Stages

1. **Understand** — A private, tool-free completion resolves the request and the previous user message into a short objective.
2. **Identify capabilities** — A second private completion returns up to four short English search phrases. An empty list indicates ordinary conversation. Malformed decisions fall back to retrieving against the original request.
3. **Discover** — Local search combines cosine similarity over tool metadata with BM25 using reciprocal rank fusion. Exact identifiers, deterministic intent rules, explicitly requested saves and relevant follow-up reads retain their existing boosts. Retrieval does not require another generative model call.
4. **Execute** — The model receives only selected schemas. The same frozen set gates dispatch. Successful operations may promote predefined related reads twice per turn. A successful web search or static page read can promote the separately enabled [Chromium reader](BrowserTools.md). External content never becomes a discovery query. Consecutive identical successful lookups for selected cached Internet tools go to synthesis without another dispatch. Tool calls still share the existing 20-call allowance and extension control.
5. **Answer** — A separate request without tools gets conversation context, the original request and structured current-turn receipts. Planning JSON and execution drafts are excluded. Only the writer may stream. The saved conversational output contains the final answer. Write receipts remain in the execution journal.

Exact volume, Wikipedia, current Epic giveaway and headline commands restrict discovery to their known operation and use deterministic arguments. Disabled commands, replays and explicit command failures can return direct status without a writer. For ordinary conversation an empty capability list skips execution unless a deterministic match survives or an explicit memory save is required.

## Retrieval boundaries

[Discovery](../ToolCalling/discovery.py) embeds enabled, policy-eligible names, descriptions and tags through the existing CPU encoder. A two-entry in-memory cache is keyed by the encoder and catalog documents. It does not write tool vectors into memory collections. Query vectors and rankings remain local to the turn. If the encoder is unavailable, BM25 and deterministic selection continue.

The [selector](../ToolCalling/selector.py) considers up to 20 ranked candidates, exposes at most 10 schemas and budgets 8,500 estimated JSON bytes. The final request budgeter checks actual context size. The staged path excludes scratchpad planning tools. The standalone agent loop retains a planning-only mode for callers without a synthesis callback.

## Verification

Run `python -m pytest tests/agent/test_task_pipeline.py` for private-stage isolation, semantic retrieval, fallbacks, permissions, repeated reads and streaming checks. Use synthetic receipts to test routing independently from network availability. Evaluate representative English, Hindi and Hinglish requests when changing the encoder or ranking thresholds.

## Explicit Chromium requests

A direct request such as “use the browser to research GSoC” narrows pure research to web search and Chromium. A supplied HTTPS address skips discovery. Mixed local tasks keep ordinary tool selection. Enabled tools, approval gates, per-page consent and execution budgets still apply. A bounded reminder can correct premature completion before a browser attempt.

A search receipt cannot confirm a rendered page. A missing Chromium success produces a partial answer. Web-only drafts are buffered until URLs and four-digit years are checked against successful receipts. This check cannot establish that a source supports every statement. Browser failures now distinguish DNS, redirects, document size, content type, encoding, HTTP failures and timeouts without returning raw worker exceptions.
