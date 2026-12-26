# Background workers

Extraction collects turns in SQLite and releases batches after five turns. Shutdown and startup release partial batches. Workers claim jobs using renewable leases. Failed jobs retry with backoff and enter the dead-letter state after five attempts. Retained payloads can be requeued with requeue_dead_job.

Generated extraction results are saved before applying facts. Replay reuses saved results and stable fact IDs. Chunk and reflection processing have separate persistence boundaries.

Session recovery can remain deferred when chunk work is pending. An idle scheduler is a future decision.
