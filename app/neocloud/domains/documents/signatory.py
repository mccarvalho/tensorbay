"""Who signs for TensorBay: always the CEO. The standard forms still print the previous signatory, so every
filled form is corrected here (the stored templates are not touched)."""

from __future__ import annotations

import re

from neocloud.domains.documents import render

NAME = "Mauricio Cesar de Carvalho"
TITLE = "Chief Executive Officer"
EMAIL = "mcarvalho@tensorbay.io"

_OLD_NAME = "Bruno da Cruz Ramos"
_OLD_TITLE = "Chief Operating Officer"
_OLD_EMAILS = ("tensorbay@tensorbay.io", "crm@tensorbay.io")
_SIGN_LINE = re.compile(r"(^|\n)\s*(Signature|By)\s*:", re.I)


def apply(doc) -> None:  # noqa: ANN001
    """Name and title wherever the old signatory is printed; the email only on TensorBay's own signature block
    (crm@tensorbay.io elsewhere, e.g. where the Registration is received, stays)."""
    render.replace_everywhere(doc, [(_OLD_NAME, NAME), (_OLD_TITLE, TITLE)])
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                text = cell.text
                if not (_SIGN_LINE.search(text) and "tensorbay" in text.lower()):
                    continue
                for par in cell.paragraphs:  # one line per paragraph, or several lines in one (line breaks)
                    for old in _OLD_EMAILS:
                        if re.search(r"(^|\n)\s*Email\s*:\s*" + re.escape(old), par.text, re.I):
                            render.replace_in_paragraph(par, old, EMAIL)
