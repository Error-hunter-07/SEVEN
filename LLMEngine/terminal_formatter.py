"""ANSI presentation for the command line only."""
import re


def format_for_display(message: str) -> str:
    if not message:
        return message

    # FIX: code blocks must be extracted BEFORE the inline single-backtick
    # regex runs. Previously the inline-code regex ran first and, being
    # non-greedy, matched the two backticks of a ```lang fence as if they
    # were inline code, mangling every triple-backtick code block before
    # the code-block regex ever got a chance to match it. Pulling code
    # blocks out first (and stashing them) avoids that entirely.
    code_blocks: list[str] = []

    def _stash_code_block(match: "re.Match[str]") -> str:
        code = match.group(1)
        code_blocks.append(f"\n\033[90m{'-' * 40}\n{code}\n{'-' * 40}\033[0m")
        return f"\x00CODEBLOCK{len(code_blocks) - 1}\x00"

    message = re.sub(r"```(.*?)```", _stash_code_block, message, flags=re.DOTALL)

    # Bold: **text**
    message = re.sub(
        r"\*\*(.*?)\*\*",
        r"\033[1m\1\033[0m",
        message
    )

    # Italic: *text*
    message = re.sub(
        r"(?<!\*)\*(.*?)\*(?!\*)",
        r"\033[3m\1\033[0m",
        message
    )

    # Headers (#, ##, ###)
    message = re.sub(
        r"^### (.+)$",
        r"\n\033[1m→ \1\033[0m",
        message,
        flags=re.MULTILINE
    )

    message = re.sub(
        r"^## (.+)$",
        r"\n\033[1m▶ \1\033[0m",
        message,
        flags=re.MULTILINE
    )

    message = re.sub(
        r"^# (.+)$",
        r"\n\033[1m◆ \1\033[0m",
        message,
        flags=re.MULTILINE
    )

    # Convert markdown bullet points
    message = re.sub(
        r"^- ",
        "• ",
        message,
        flags=re.MULTILINE
    )

    # Inline code: `code` (safe now — real code-block backticks were
    # already pulled out above)
    message = re.sub(
        r"`(.*?)`",
        r"\033[96m\1\033[0m",
        message
    )

    # Restore stashed code blocks
    for i, block in enumerate(code_blocks):
        message = message.replace(f"\x00CODEBLOCK{i}\x00", block)

    return message
