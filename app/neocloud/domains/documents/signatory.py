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
    for par in render._all_paragraphs(doc):  # noqa: SLF001
        for old, new in ((_OLD_NAME, NAME), (_OLD_TITLE, TITLE)):
            while old in par.text and render.replace_in_paragraph(par, old, new, bold=False):
                pass
    from neocloud.domains.esign import prepare  # the same reading of the signature blocks as at sending

    for cell, role in prepare._scan(doc):  # noqa: SLF001
        if role != "tensorbay":
            continue
        for par in cell.paragraphs:  # one line per paragraph, or several lines in one (line breaks)
            for old in _OLD_EMAILS:
                if re.search(r"(^|\n)\s*Email\s*:\s*" + re.escape(old), par.text, re.I):
                    render.replace_in_paragraph(par, old, EMAIL, bold=False)
        # Lines the form leaves blank for TensorBay's own block.
        for label, value in (("Name and title:", f"{NAME}, {TITLE}"), ("Name/title:", f"{NAME}, {TITLE}"),
                             ("Name:", NAME), ("Title:", TITLE), ("Email:", EMAIL)):
            render.fill_blank(cell.paragraphs, label, value)
