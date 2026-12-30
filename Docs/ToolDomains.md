# Scoped extensions

## Text workspace

Use list_directory, read_file and create_file with one-time approval under ~/.seven/workspace. Try “Create a file named ideas.md containing Project ideas”. Only flat ASCII .txt and .md names are accepted. Files cannot be overwritten. Listing returns up to 40 names from the first 1,000 entries. Reads return at most 1,200 bytes and writes accept up to 2,000 characters. No deletion, arbitrary paths or shell access.

File content can enter model context and stored history. Do not approve sensitive documents. The workspace assumes a trusted local account and is not a sandbox against concurrent hostile local filesystem changes. A failed write may leave an incomplete file. Review it before choosing a new filename.

## Personal items

create_note, create_task, complete_task and list_items use personal_items in the existing local SQLite database. list_items searches the latest ten matching records and shows IDs. All reads and writes require confirmation. Item text, chat and journal entries are local plaintext.

On Windows, start_timer accepts whole minutes and create_reminder accepts an ISO timestamp with UTC offset. cancel_reminder accepts an active timer or reminder ID. SEVEN polls every five seconds while open. Overdue items are picked up next launch. A notification is claimed before submission. Unknown or failed deliveries require manual review through list_items. Windows may suppress notifications. These reminders are unsuitable for critical alarms.

## Developer and network integrations

git_status reads branch and tracked changes from the SEVEN checkout. git_log returns up to eight abbreviated commit IDs and subjects. No arbitrary path, command or revision is accepted. Both require approval.

search_wikipedia is disabled by default. Enable Wikipedia in desktop Permissions for the current process, or set SEVEN_ONLINE_TOOLS=1 before starting SEVEN. A one-time confirmation displays the query before contacting English or Hindi Wikipedia. Do not include personal information. Search responses are untrusted and may enter history. Requests use fixed HTTPS hosts, no redirects, time and size limits. This flag controls Wikipedia retrieval only. An explicitly approved open_url request can still launch the system browser.
