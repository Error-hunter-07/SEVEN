# Optional desktop tools

Open Permissions to enable a group for this process. Every call still requires a separate decision, even after an earlier approval. Disable the group to hide its schemas and block dispatch. The CLI leaves these groups off. Results may enter local conversation history. Review sensitive targets before accepting.

## Browser

Enable Browser separately to use [browse_page](BrowserTools.md) for public JavaScript pages. Each approved address gets an isolated Chromium context. The browser and static reader share exact-host blocks.

## Internet

For questions about today's free Epic Games Store offer, SEVEN asks permission for a dated public search. The local model receives search snippets as untrusted evidence with tool calling disabled. An inaccessible search or ambiguous dates can leave the current giveaway unverified.

General requests such as “What's on the news today?” request world headlines from the past day using Google News's English India edition. SEVEN prompts once for the search and shows up to three headlines with separate source cards. Asking for the previous news result repeats the last outcome in that session without another request. Ask for fresh headlines to run a new search. The provider must serve the feed directly because redirects are blocked.

Web search and video discovery use DuckDuckGo. Page reads accept public IPv4 HTTPS on port 443 without redirects. Results include sources and use a two-minute in-process cache. Treat external content as untrusted. Weather, RSS news, captions, quotes, currency and holiday availability depend on third-party coverage and throttling. Never send private queries.

| Call | Approval | Purpose |
| --- | --- | --- |
| `web_search(query: str)` | read | Send query to DuckDuckGo for public web results. |
| `read_webpage(url: str)` | read | Fetch public HTTPS page text for local summarization. No redirects. |
| `get_weather(city: str)` | read | Send city to Open-Meteo for current and daily weather. |
| `get_news(query: str = 'world')` | read | Send topic to Google News for English headlines (India edition). |
| `search_youtube(query: str)` | read | Search public YouTube pages via DuckDuckGo. |
| `get_youtube_transcript(video_id: str, offset: int = 0)` | read | Request English or Hindi captions from YouTube by 11-character video ID. |
| `get_crypto_price(coin: str)` | read | Send CoinGecko ID to CoinGecko for USD and INR quotes. |
| `get_stock_price(symbol: str)` | read | Request latest available quote from Yahoo Finance, possibly delayed. |
| `convert_currency(amount: float, base: str, target: str)` | read | Get reference exchange rates from Frankfurter using currency codes. |
| `get_public_holidays(country: str, year: int)` | read | Query Nager.Date for public holidays by two-letter country code. |

## Windows

List visible windows before focusing, minimizing, maximizing or closing by unique title. Windows may deny foreground changes. Shutdown with a delay forces applications closed, so save work first. Recycle bin emptying is permanent. Hardware support varies.

| Call | Approval | Purpose |
| --- | --- | --- |
| `list_running_apps()` | read | List visible application window titles. |
| `get_active_window()` | read | Read the foreground window title. |
| `focus_window(title: str)` | change | Activate a window by exact title. |
| `minimize_window(title: str)` | change | Minimize a window by exact title. |
| `maximize_window(title: str)` | change | Maximize a window by exact title. |
| `close_application(title: str)` | destructive | Request normal window close. Unsaved work may be lost. |
| `set_brightness(percent: int)` | change | Set supported monitor brightness from 5 to 100 percent. |
| `get_network_status()` | read | Read network adapter link states, not internet reachability. |
| `get_display_info()` | read | Read primary display dimensions and monitor count. |
| `lock_computer()` | change | Lock this Windows session. |
| `empty_recycle_bin()` | destructive | Permanently empty all recycle bins after Windows confirmation. |
| `schedule_shutdown(minutes: int)` | destructive | Schedule forced Windows shutdown in 1–1440 minutes. Unsaved work will be lost. |
| `cancel_shutdown()` | change | Abort pending system shutdown. |

## Media

Playback uses the current Windows media session. Signed seek values move relative to the current position. Players can reject operations. List outputs before switching by ID. Mixer changes affect every matching executable session. Microphone mute targets the named default multimedia input. A change of default device during approval cancels the operation.

| Call | Approval | Purpose |
| --- | --- | --- |
| `media_play_pause()` | change | Toggle playback in the current player. |
| `media_next()` | change | Skip to next media item. |
| `media_previous()` | change | Skip to previous media item. |
| `get_current_media()` | read | Read current media artist, title and application. |
| `media_seek(seconds: int)` | change | Seek by signed seconds relative to current position. |
| `list_audio_devices()` | read | List active Windows playback devices by name and ID. |
| `switch_audio_device(device_id: str)` | change | Change default Windows output by listed device ID. |
| `mute_microphone(muted: bool = True)` | change | Change mute on the default multimedia input only. |
| `set_app_volume(executable: str, percent: int)` | change | Set mixer level for matching executable sessions from 0 to 100. |

## Documents

Set SEVEN_DOCUMENT_ROOT before launch to a dedicated local folder, otherwise use ~/.seven/workspace. Use slash-separated relative names. Search scans up to 500 top-level entries. Documents are limited to 16 MB. Summaries extract five sentences from up to 100k characters or 25 PDF pages. ZIP extraction requires flat supported names and a new destination. Use trusted documents only. Interrupted writes may leave partial output.

| Call | Approval | Purpose |
| --- | --- | --- |
| `search_files(query: str)` | read | Find document filenames in the configured document root. |
| `search_file_content(query: str)` | read | Find text in the first 128 KB of plain text documents. |
| `get_file_metadata(filename: str)` | read | Read document size and modification timestamp. |
| `read_pdf(filename: str, page: int = 1)` | read | Read a PDF page numbered from one. |
| `read_docx(filename: str, offset: int = 0)` | read | Read Word paragraphs at a character offset. |
| `read_excel(filename: str, row: int = 1)` | read | Read up to ten rows of cached values from the active worksheet. |
| `summarize_document(filename: str)` | read | Extract representative sentences from PDF, Word or plain text. |
| `create_folder(name: str)` | change | Create a document subfolder. |
| `copy_file(source: str, destination: str)` | change | Copy document without overwrite. |
| `move_file(source: str, destination: str)` | change | Move document to an unused relative path. |
| `rename_file(source: str, destination: str)` | change | Rename document without changing type. |
| `compress_files(filenames: str, archive: str)` | change | Create ZIP from comma-separated relative filenames. |
| `extract_archive(archive: str, folder: str)` | change | Extract flat ZIP documents into a new folder. |
| `find_duplicate_files()` | read | Group identical documents by SHA-256, scanning up to 64 MB. |

## Workflows

Daily and weekly reminders repeat at fixed elapsed intervals. Missed periods coalesce. The scheduler advances the next due time when claiming a delivery. A separate delivery record preserves the outcome even if the process stops. Unknown deliveries are never replayed automatically. Checklists create individually completable tasks. Save routines as a JSON list, for example `[{"tool":"start_timer","arguments":{"minutes":25}}]`. Up to five allowlisted steps run through normal dispatch. A failed step stops later actions without undoing prior steps. Briefing weather needs the internet group.

| Call | Approval | Purpose |
| --- | --- | --- |
| `update_task(item_id: int, text: str)` | change | Change active task text by ID. |
| `update_note(item_id: int, text: str)` | change | Change note text by ID. |
| `delete_note(item_id: int)` | destructive | Delete a note by ID. Copies may remain in history. |
| `create_recurring_reminder(text: str, at: str, days: int = 1)` | change | Repeat every 1 or 7 days from a future ISO timestamp with UTC offset. |
| `snooze_reminder(item_id: int, minutes: int)` | change | Reschedule a pending or submitted notification from now. |
| `create_checklist(title: str, lines: str)` | change | Create up to ten tasks from newline-separated checklist entries. |
| `pomodoro_start(minutes: int = 25)` | change | Start a focus timer with a break notification. |
| `get_daily_briefing(city: str = '')` | read | Read pending tasks and reminders. Optionally request weather separately. |
| `create_routine(title: str, steps: str)` | change | Save JSON array of tool/arguments objects for apps, folders, list_items, timers, volume or playback. |
| `run_routine(item_id: int)` | change | Run saved steps with individual policy checks. Stop at first refusal. |

## Vision

One approval covers one capture. Only explicit screenshot tools save PNG files. The default low-VRAM deployment runs without a projector. Model-based image analysis, screen descriptions and error explanations require a separately provisioned multimodal server and are outside this configuration. OCR uses installed Windows recognition languages. Selection reads require Windows UI Automation support. Bring sensitive windows out of view before approving.

| Call | Approval | Purpose |
| --- | --- | --- |
| `capture_screen(filename: str)` | change | Save primary screen including visible private content to a new document PNG. |
| `capture_window(title: str, filename: str)` | change | Save a named window to a new document PNG. |
| `extract_screen_text()` | read | Capture primary screen for local OCR. Text may enter history. |
| `analyze_image(filename: str, question: str = 'Describe the image')` | read | Analyze a document image using local vision. |
| `analyze_screen(question: str = 'Describe this screen')` | read | Capture primary screen for local vision. Results may enter history. |
| `describe_error()` | read | Capture screen and explain visible errors using local vision. |
| `compare_images(first: str, second: str)` | read | Return pixel difference bounds for two equal-sized document images. |
| `read_selected_text(title: str)` | read | Read selected text from one named application via accessibility. |

## Development

Development operations target the SEVEN checkout. Only approve test execution when you trust the checkout and its environment. Docker uses the local Windows engine pipe. Logs, diffs and source can contain sensitive material. Port lookup uses the local TCP table.

| Call | Approval | Purpose |
| --- | --- | --- |
| `list_projects()` | read | List approved development projects in SEVEN. |
| `search_code(query: str)` | read | Search tracked Python and Rust files for literal text. |
| `get_project_structure()` | read | List top-level tracked files and folders in HEAD. |
| `git_diff(filename: str)` | read | Show changes against HEAD for one tracked source file. |
| `git_branches()` | read | List local Git branches. |
| `git_blame(filename: str, line: int)` | read | Show Git attribution for a source line. |
| `run_tests(suite: str = 'tools')` | change | Execute trusted checkout Python code with local privileges. Suite tools, voice or agent. |
| `get_dependency_info()` | read | Read SEVEN Python requirements. |
| `docker_list_containers()` | read | List local Windows Docker engine containers. |
| `docker_logs(container: str)` | read | Read last 20 local Docker log lines. Logs may include secrets. |
| `get_port_usage(port: int)` | read | Identify local TCP listeners on a specified port. |

## Verification

Install the updated requirements into the project environment and rebuild the desktop before starting SEVEN. Existing sessions do not reload the registry.

1. Enable only Documents. Search for a sample file, decline a copy request and verify no destination appears.
2. Enable Internet. Ask for weather, verify the query in the prompt, then inspect the returned source. Block a page host and check that the next page read stays denied until unblocked.
3. Review a routine with harmless steps. Decline the first step and verify no later step runs.
4. Use a test image or a window without private content for OCR. Check the display before accepting a primary-screen capture.
5. Turn off all groups. Verify optional tools disappear and startup defaults remain off after restart.

Run `python -m pytest tests/tools/test_extensions.py` for the device-free regression suite. Live provider coverage, Windows permissions, player support and vision model availability still need environment-specific checks.
