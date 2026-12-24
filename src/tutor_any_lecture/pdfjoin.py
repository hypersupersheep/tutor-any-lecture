"""Several slide PDFs as one: ``slides --pdf A.pdf B.pdf`` reads the file that this module joins from them."""

from __future__ import annotations

import hashlib
import io
import os
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .transcript import AcquireError

# The last line of every joined file. Readers of PDF pass over it, and a program that saves the file anew
# drops it or writes behind it: a file that ends with it holds nothing that the learner made.
_LAST_LINE = b"%tutor-any-lecture: joined slides\n"


@dataclass(frozen=True)
class JoinedPart:
    """One of the files given, and its pages in the joined file."""

    name: str
    first: int
    last: int
    sha256: str


def is_joined(data: bytes) -> bool:
    """Whether ``data`` is a file that this module wrote, unchanged since."""
    return data.endswith(_LAST_LINE)


def _check_names(pdfs: list[Path]) -> None:
    """The checks that read no file: each is there, none is given twice and no two have one name."""
    for pdf in pdfs:
        if not pdf.is_file():
            raise FileNotFoundError(f"PDF not found: {pdf}")
    for i, pdf in enumerate(pdfs):
        if any(pdf.samefile(before) for before in pdfs[:i]):  # also by a link, or in another letter case
            raise ValueError(f"the same PDF is given twice: {pdf.name}")
        if any(pdf.name == before.name for before in pdfs[:i]):
            raise ValueError(f"two PDFs have the name {pdf.name}; rename one of them")


def _check_target(target: Path, pdfs: list[Path]) -> None:
    """Whether ``target`` may be written: it is not there, or a joined file that is not itself among ``pdfs``."""
    if not target.exists():
        return
    if not target.is_file() or not is_joined(target.read_bytes()):
        raise ValueError(f"{target} is not a file that slides --pdf has joined, and it would be replaced: "
                         "rename it, then run the command again")
    if any(target.samefile(pdf) for pdf in pdfs):
        raise ValueError(f"{target} would be replaced: give the PDFs it was joined from, not the joined file")


def join_pdfs(pdfs: list[Path], target: Path) -> tuple[bytes, list[JoinedPart]]:
    """The pages of ``pdfs``, in the order given, as the bytes of one PDF, and where each file stands in it.

    Nothing is written; ``target`` is where ``write_joined`` will put the file. A missing file, one given twice, two
    of one name, one that cannot be read, and a file at ``target`` that must stay raise an error that names it.
    """
    import pypdfium2  # it comes with pdfplumber

    _check_names(pdfs)
    _check_target(target, pdfs)
    parts: list[JoinedPart] = []
    with closing(pypdfium2.PdfDocument.new()) as joined:
        for pdf in pdfs:
            data = pdf.read_bytes()
            try:
                with closing(pypdfium2.PdfDocument(data)) as deck:
                    joined.import_pages(deck)
            except pypdfium2.PdfiumError as e:  # no PDF, damaged, or locked with a password
                raise AcquireError(f"{pdf.name} is not a readable PDF") from e
            first = parts[-1].last + 1 if parts else 1
            if len(joined) < first:
                raise AcquireError(f"{pdf.name} has no pages")
            parts.append(JoinedPart(pdf.name, first, len(joined), hashlib.sha256(data).hexdigest()))
        out = io.BytesIO()
        joined.save(out)
    return out.getvalue() + _LAST_LINE, parts


def write_joined(target: Path, data: bytes) -> None:
    """Write the bytes that ``join_pdfs`` gave to ``target``, whole or not at all."""
    partial = target.with_name(target.name + ".partial")
    partial.write_bytes(data)
    os.replace(partial, target)
