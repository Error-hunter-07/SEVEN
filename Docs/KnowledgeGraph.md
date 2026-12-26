# Knowledge graph

The graph is global across sessions. Sleep hydrates queued evidence, extracts entities, resolves nodes and proposes changes against a preview. Proposed IDs are checked against supplied context. Approved writes and queue acknowledgement share a SQLite transaction.

Evidence text stays paired with its memory ID. Entity links use matching names or aliases within evidence text. Duplicate edges preserve higher confidence and append supporting evidence. Failed sessions remain pending while the current cycle attempts other sessions.

Graph previews still copy the SQLite database. Scaling work is deferred.
