"""One user-selected document root. Refuse links, alternate streams and overwrites."""

import hashlib
import os
import re
import shutil
from itertools import islice
from pathlib import Path
from zipfile import ZipFile

from .extensions import expose

ROOT = Path(os.getenv("SEVEN_DOCUMENT_ROOT", Path.home() / ".seven" / "workspace"))
FORMATS = {
    ".pdf",
    ".docx",
    ".xlsx",
    ".txt",
    ".md",
    ".csv",
    ".zip",
    ".png",
    ".jpg",
    ".jpeg",
}


def _path(name, folder=False):
    parts = name.split("/")
    if not ROOT.is_absolute() or ROOT.drive.startswith("\\\\"):
        raise ValueError("Local absolute root required")
    p = ROOT
    for part in parts:
        if (
            not re.fullmatch(r"[\w][\w .()-]{0,120}", part)
            or part.endswith((" ", "."))
            or re.match(
                r"^(?:con|prn|aux|nul|com[0-9]|lpt[0-9]) *(?:\.|$)", part, re.IGNORECASE
            )
        ):
            raise ValueError("Use plain relative names")
        if p.is_symlink() or p.is_junction():
            raise ValueError("Links unsupported")
        p = p / part
    if (
        p.is_symlink()
        or p.is_junction()
        or not p.resolve().is_relative_to(ROOT.resolve())
    ):
        raise ValueError("Outside document root")
    if folder and "." in parts[-1]:
        raise ValueError("Use a plain folder name")
    if not folder and p.suffix.lower() not in FORMATS:
        raise ValueError("Unsupported format")
    if p.exists() and (p.stat().st_nlink > 1 or p.stat().st_size > 16000000):
        raise ValueError("Linked or oversized")
    return p


def _files():
    for p in islice(ROOT.glob("*"), 500):
        try:
            if _path(p.name).is_file():
                yield p
        except (ValueError, OSError):
            continue


@expose("find|files|documents|downloads")
def search_files(query: str):
    """Find document filenames in the configured document root."""
    return [p.name for p in _files() if query.casefold() in p.name.casefold()][:40]


@expose("contains|content|search files")
def search_file_content(query: str):
    """Find text in the first 128 KB of plain text documents."""
    found = []
    for p in _files():
        if p.suffix.lower() in (".txt", ".md", ".csv"):
            with p.open("rb") as f:
                if (
                    query.casefold()
                    in f.read(131072).decode(errors="replace").casefold()
                ):
                    found.append(p.name)
    return found[:40]


@expose("metadata|file size|modified")
def get_file_metadata(filename: str):
    """Read document size and modification timestamp."""
    s = _path(filename).stat()
    return {"bytes": s.st_size, "modified_unix": s.st_mtime}


def _check_zip(p):
    with ZipFile(p) as z:
        if len(z.infolist()) > 500 or sum(i.file_size for i in z.infolist()) > 32000000:
            raise ValueError("Archive exceeds limits")


@expose("pdf")
def read_pdf(filename: str, page: int = 1):
    """Read a PDF page numbered from one."""
    from pypdf import PdfReader

    if page < 1:
        raise ValueError("Invalid page")
    pages = PdfReader(_path(filename)).pages
    if page > len(pages):
        raise ValueError("Invalid page")
    return pages[page - 1].extract_text()[:1300]


@expose("word|docx")
def read_docx(filename: str, offset: int = 0):
    """Read Word paragraphs at a character offset."""
    from docx import Document

    p = _path(filename)
    _check_zip(p)
    return "\n".join(r.text for r in Document(p).paragraphs)[offset : offset + 1300]


@expose("xlsx|excel|spreadsheet")
def read_excel(filename: str, row: int = 1):
    """Read up to ten rows of cached values from the active worksheet."""
    from openpyxl import load_workbook

    p = _path(filename)
    _check_zip(p)
    book = load_workbook(p, read_only=True, data_only=True, keep_links=False)
    try:
        return list(
            book.active.iter_rows(
                min_row=row, max_row=row + 9, max_col=10, values_only=True
            )
        )
    finally:
        book.close()


@expose("summary|summarize|summarise|document")
def summarize_document(filename: str):
    """Extract representative sentences from PDF, Word or plain text."""
    p = _path(filename)
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        text = " ".join(
            page.extract_text()[:4000] for page in islice(PdfReader(p).pages, 25)
        )
    elif p.suffix.lower() == ".docx":
        _check_zip(p)
        from docx import Document

        text = " ".join(r.text for r in Document(p).paragraphs)
    else:
        text = p.read_text("utf8")
    from collections import Counter

    sentences = re.split(r"(?<=[.!?।])\s+|\n+", text[:100000])
    words = Counter(re.findall(r"\w{5,}", text[:100000].lower()))

    def score(i):
        tokens = sentences[i].lower().split()
        return sum(words[t] for t in set(tokens)) / max(1, len(tokens)) ** 0.5

    best = sorted(range(len(sentences)), key=score, reverse=True)[:5]
    return " ".join(sentences[i][:250] for i in sorted(best))


@expose("folder|directory", "change")
def create_folder(name: str):
    """Create a document subfolder."""
    _path(name, True).mkdir(parents=True)
    return "Created"


def _pair(source, destination):
    a, b = _path(source), _path(destination)
    if not a.is_file() or b.exists() or a.suffix.lower() != b.suffix.lower():
        raise ValueError("Require file and unused destination with same extension")
    return a, b


@expose("copy|duplicate", "change")
def copy_file(source: str, destination: str):
    """Copy document without overwrite."""
    a, b = _pair(source, destination)
    with a.open("rb") as src, b.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    return "Copied"


@expose("move", "change")
def move_file(source: str, destination: str):
    """Move document to an unused relative path."""
    a, b = _pair(source, destination)
    if os.name == "nt":
        a.rename(b)
    else:
        os.link(a, b)
        a.unlink()
    return "Moved"


@expose("rename", "change")
def rename_file(source: str, destination: str):
    """Rename document without changing type."""
    return move_file(source, destination)


@expose("compress|zip", "change")
def compress_files(filenames: str, archive: str):
    """Create ZIP from comma-separated relative filenames."""
    import tempfile

    files, target = _archive_inputs(filenames, archive)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / "payload.zip"
        with ZipFile(staged, "x", compression=8) as z:
            for p in files:
                z.write(p, p.name)
        # Publish the finished archive atomically without replacing an existing file.
        os.link(staged, target)
    return "Compressed"


def _archive_inputs(filenames, archive):
    files = [_path(s.strip()) for s in filenames.split(",")]
    target = _path(archive)
    if (
        target.exists()
        or target.suffix.lower() != ".zip"
        or len(files) > 500
        or len({p.name.casefold() for p in files}) != len(files)
        or not all(p.is_file() for p in files)
        or sum(p.stat().st_size for p in files) > 15000000
    ):
        raise ValueError("Require distinct regular files and a new ZIP")
    return files, target


@expose("extract|unzip", "change")
def extract_archive(archive: str, folder: str):
    """Extract flat ZIP documents into a new folder."""
    p = _path(archive)
    _check_zip(p)
    with ZipFile(p) as z:
        targets = [_path(folder + "/" + n) for n in z.namelist()]
        if any("/" in n for n in z.namelist()) or len(set(targets)) != len(targets):
            raise ValueError("Flat unique names only")
        create_folder(folder)
        for item, target in zip(z.infolist(), targets):
            with z.open(item) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    return "Extracted"


@expose("duplicate|duplicates")
def find_duplicate_files():
    """Group identical documents by SHA-256, scanning up to 64 MB."""
    groups = {}
    remaining = 64000000
    for p in _files():
        remaining -= p.stat().st_size
        if remaining < 0:
            break
        groups.setdefault(hashlib.sha256(p.read_bytes()).digest(), []).append(p.name)
    return [names for names in groups.values() if len(names) > 1]
