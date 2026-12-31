"""Get a DOCX ready for DocuSign: find who signs, and mark where.

The templates differ (two-column signature tables, a three-party escrow block, a multilateral NDA, AI drafts
with none at all), so every send reads the document:

* A *signature block* is a table cell with a ``Signature:`` or ``By:`` line. Its party comes from the cell (or the
  header of its column): ``tensorbay``, ``escrow_agent`` or, for anybody else, ``counterparty``. Blocks of parties
  left blank in the form ("PARTY C: ____", a financing party) are not signed.
* The document gets invisible anchor text (white, 1 pt) that DocuSign finds: ``/sn<N>/`` before each Signature
  line, ``/dt<N>/`` before each separate Date line, and ``/in<N>/`` in the footer of every section, so the
  signer's initials land on every page. ``<N>`` is 1 for TensorBay, 2 for the counterparty, 3 for the escrow agent.
* A document with no signature block (a proposal, an acceptance notice) gets a signature page appended.

The stored template and the generated document are never changed: only the copy sent to DocuSign is.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from neocloud.domains.documents import render

ROLE_NUMBER = {"tensorbay": 1, "counterparty": 2, "escrow_agent": 3}
ROLE_LABEL = {"tensorbay": "TensorBay", "counterparty": "Counterparty", "escrow_agent": "Escrow Agent"}

_SIGN_LINE = re.compile(r"(^|\n)\s*(Signature|By)\s*:", re.I)
_UNUSED_PARTY = re.compile(r"(PARTY\s+[A-Z]|JOINING PARTY)\s*:\s*_{3,}", re.I)
_OPTIONAL_PARTY = re.compile(r"financing party|collateral agent", re.I)


@dataclass
class Prepared:
    data: bytes
    roles: list[str]
    blocks: int = 0
    appended_signature_page: bool = False
    notes: list[str] = field(default_factory=list)
    placeholders: list[str] = field(default_factory=list)  # "[company form]" and the like, still blank in the text
    stale_signatory: bool = False  # the text still names the previous TensorBay signatory (generated before the change)


def _role_of(text: str) -> str | None:
    """Party of a signature block from its own text and its column header; None = nobody signs there."""
    t = text.lower()
    if _UNUSED_PARTY.search(text) or _OPTIONAL_PARTY.search(t):
        return None
    if "tensorbay" in t:
        return "tensorbay"
    if "escrow agent" in t:
        return "escrow_agent"
    return "counterparty"


def _hidden_run(paragraph, text: str, *, first: bool):
    """White 1 pt text (invisible on the page, still found by DocuSign) at the start or end of a paragraph."""
    run = paragraph.add_run(text)
    run.font.size = Pt(1)
    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    if first and paragraph.runs[:-1]:
        paragraph.runs[0]._r.addprevious(run._r)
    return run


def _column_header(table, row_index: int, col_index: int) -> str:
    """Text of the nearest cell above in the same column that has no signature line (a party heading)."""
    for r in range(row_index - 1, -1, -1):
        cells = table.rows[r].cells
        if col_index < len(cells) and not _SIGN_LINE.search(cells[col_index].text):
            return cells[col_index].text
    return ""


def _heading(cell) -> str:
    """The party named above the signature line (not the name, title or email filled in below it)."""
    parts: list[str] = []
    for par in cell.paragraphs:
        m = _SIGN_LINE.search(par.text)
        if m:
            parts.append(par.text[: m.start()])
            break
        parts.append(par.text)
    return "\n".join(parts)


def _scan(document) -> list[tuple[object, str]]:
    """(cell, role) for every signature block that is signed. A row that has a party left blank in the form
    ("JOINING PARTY: ____") is skipped as a whole: nobody signs it, and nobody accepts it for TensorBay."""
    found: list[tuple[object, str]] = []
    seen: list[object] = []  # the cell elements themselves: ids of short-lived proxies could repeat
    for table in document.tables:
        for ri, row in enumerate(table.rows):
            cells = list(row.cells)
            if any(_UNUSED_PARTY.search(_heading(c)) for c in cells):
                continue
            for ci, cell in enumerate(cells):
                if any(cell._tc is e for e in seen) or not _SIGN_LINE.search(cell.text):
                    continue
                seen.append(cell._tc)
                role = _role_of(f"{_heading(cell)}\n{_column_header(table, ri, ci)}")
                if role:
                    found.append((cell, role))
    return found


def _append_signature_page(document) -> None:
    document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    document.add_heading("Signature page", level=2)
    table = document.add_table(rows=2, cols=2)
    for ci, party in enumerate(("TENSORBAY TECHNOLOGY, LLC", "COUNTERPARTY")):
        table.rows[0].cells[ci].text = f"For and on behalf of\n{party}"
        table.rows[1].cells[ci].text = "Signature:  ________________________\nName:  ________________________\nTitle:  ________________________\nDate:  ________________________"
    # One paragraph per line, like the real forms, so each line can carry its own anchor.
    for cell in table.rows[1].cells:
        lines = cell.text.split("\n")
        for p in cell.paragraphs[1:]:
            p._p.getparent().remove(p._p)
        cell.paragraphs[0].text = lines[0]
        for line in lines[1:]:
            cell.add_paragraph(line)


_PLACEHOLDER = re.compile(r"\[[^\]\n]{1,60}\]")


def placeholders_in(document) -> list[str]:
    """Bracketed fields nobody filled in (``[address]``): worth a look before sending."""
    texts = [p.text for p in document.paragraphs]
    texts += [c.text for t in document.tables for r in t.rows for c in r.cells]
    seen: dict[str, None] = {}
    for text in texts:
        for m in _PLACEHOLDER.findall(text):
            seen.setdefault(m, None)
    return list(seen)


def _fill_signer_lines(cell, signer: dict[str, str]) -> None:
    """The form leaves the other party's Name/Email lines blank: put in who signs (what the sender typed)."""
    render.fill_blank(cell.paragraphs, "Name:", signer.get("name", "").strip()) if signer.get("name") else None
    render.fill_blank(cell.paragraphs, "Email:", signer.get("email", "").strip()) if signer.get("email") else None


def prepare(data: bytes, signers: dict[str, dict[str, str]] | None = None) -> Prepared:
    document = docx.Document(io.BytesIO(data))
    blank = placeholders_in(document)
    stale = "Bruno da Cruz Ramos" in "\n".join(
        [p.text for p in document.paragraphs] + [c.text for t in document.tables for r in t.rows for c in r.cells])
    blocks = _scan(document)
    appended = False
    if not blocks:
        _append_signature_page(document)
        blocks = _scan(document)
        appended = True

    roles: list[str] = []
    for cell, role in blocks:
        if role not in roles:
            roles.append(role)
        n = ROLE_NUMBER[role]
        if signers and role != "tensorbay" and signers.get(role):
            _fill_signer_lines(cell, signers[role])
        for par in cell.paragraphs:
            first_line = par.text.strip()
            if _SIGN_LINE.match(first_line):
                _hidden_run(par, f"/sn{n}/", first=True)
            elif re.match(r"^Date\s*:", first_line, re.I):
                _hidden_run(par, f"/dt{n}/", first=True)
    roles.sort(key=lambda r: ROLE_NUMBER[r])

    # Initials on every page: anchors in the footer of each section (and its first-page footer, if different).
    anchors = "   ".join(f"/in{ROLE_NUMBER[r]}/" for r in roles)
    for section in document.sections:
        footers = [section.footer]
        if section.different_first_page_header_footer:
            footers.append(section.first_page_footer)
        for footer in footers:
            footer.is_linked_to_previous = False
            # Its own centred line: the footer's own text sits left and right (page numbers), so anchors appended
            # to it would push the second signer's initials off the edge of the page.
            par = footer.paragraphs[0] if len(footer.paragraphs) == 1 and not footer.paragraphs[0].text.strip() else footer.add_paragraph()
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            par.paragraph_format.space_before = Pt(0)
            par.paragraph_format.space_after = Pt(0)
            _hidden_run(par, anchors, first=False)

    out = io.BytesIO()
    document.save(out)
    return Prepared(data=out.getvalue(), roles=roles, blocks=len(blocks), appended_signature_page=appended, placeholders=blank, stale_signatory=stale)
