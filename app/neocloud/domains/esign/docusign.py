"""A small DocuSign eSignature client: JWT login, create an envelope, read it, download, void, resend.

Sandbox ("demo") talks to account-d.docusign.com; production to account.docusign.com. The account's own API
base URI comes from ``/oauth/userinfo``.
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass

import httpx
from jose import jwt

from neocloud.core.logging import get_logger

logger = get_logger(__name__)

OAUTH_HOST = {"demo": "account-d.docusign.com", "production": "account.docusign.com"}
CONSENT_REDIRECT = "https://developers.docusign.com/platform/auth/consent"
SCOPES = "signature impersonation"
ROLE_NUMBER = {"tensorbay": 1, "counterparty": 2, "escrow_agent": 3}


class DocuSignError(Exception):
    """A DocuSign problem, in words the user can act on."""

    def __init__(self, message: str, *, consent_required: bool = False) -> None:
        super().__init__(message)
        self.consent_required = consent_required


def consent_url(environment: str, integration_key: str) -> str:
    return (f"https://{OAUTH_HOST[environment]}/oauth/auth?response_type=code&scope={SCOPES.replace(' ', '%20')}"
            f"&client_id={integration_key}&redirect_uri={CONSENT_REDIRECT}")


@dataclass
class Signer:
    role: str
    name: str
    email: str


def _tabs(role: str) -> dict:
    n = ROLE_NUMBER[role]
    common = {"anchorUnits": "pixels", "anchorIgnoreIfNotPresent": "true", "anchorCaseSensitive": "true"}
    return {
        "signHereTabs": [{**common, "anchorString": f"/sn{n}/", "anchorXOffset": "70", "anchorYOffset": "12", "scaleValue": "0.7"}],
        "dateSignedTabs": [{**common, "anchorString": f"/dt{n}/", "anchorXOffset": "60", "anchorYOffset": "1"}],
        # Initials at the foot of every page, side by side: the anchors are in each page's footer.
        "initialHereTabs": [{**common, "anchorString": f"/in{n}/", "anchorXOffset": str(-62 + 62 * (n - 1)), "anchorYOffset": "8",
                             "scaleValue": "0.6"}],
    }


def build_envelope(*, subject: str, message: str, file_name: str, docx: bytes, signers: list[Signer], webhook_url: str,
                   status: str = "sent") -> dict:
    """The envelope request: one DOCX, every signer at once (no signing order). ``status="created"`` keeps it a draft."""
    return {
        "emailSubject": subject[:100],
        "emailBlurb": message,
        "status": status,
        "documents": [{"documentBase64": base64.b64encode(docx).decode(), "name": file_name, "fileExtension": "docx", "documentId": "1"}],
        "recipients": {"signers": [
            {"recipientId": str(ROLE_NUMBER[s.role]), "routingOrder": "1", "name": s.name, "email": s.email, "tabs": _tabs(s.role)}
            for s in signers]},
        "eventNotification": {
            "url": webhook_url, "loggingEnabled": "true", "requireAcknowledgment": "true",
            "envelopeEvents": [{"envelopeEventStatusCode": c} for c in ("sent", "delivered", "completed", "declined", "voided")],
            "recipientEvents": [{"recipientEventStatusCode": c} for c in ("Completed", "Declined")],
        },
    }


class DocuSign:
    def __init__(self, *, environment: str, integration_key: str, user_id: str, account_id: str, private_key: str) -> None:
        self.environment = environment if environment in OAUTH_HOST else "demo"
        self.integration_key, self.user_id, self.account_id, self.private_key = integration_key, user_id, account_id, private_key
        self._token: tuple[str, float] | None = None
        self._base: str | None = None

    # --- login ------------------------------------------------------------
    async def _login(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        host = OAUTH_HOST[self.environment]
        now = int(time.time())
        assertion = jwt.encode({"iss": self.integration_key, "sub": self.user_id, "aud": host, "iat": now, "exp": now + 3600,
                                "scope": SCOPES}, self.private_key, algorithm="RS256")
        async with httpx.AsyncClient(timeout=30) as http:
            r = await http.post(f"https://{host}/oauth/token",
                                data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
            if r.status_code != 200:
                body = r.text[:300]
                if "consent_required" in body:
                    raise DocuSignError("DocuSign needs the user's consent for this integration key. Open the consent link, "
                                        "sign in and accept, then test again.", consent_required=True)
                raise DocuSignError(f"DocuSign login failed ({r.status_code}): {body}")
            token = r.json()["access_token"]
            self._token = (token, time.time() + int(r.json().get("expires_in", 3600)))
            info = await http.get(f"https://{host}/oauth/userinfo", headers={"Authorization": f"Bearer {token}"})
        if info.status_code != 200:
            raise DocuSignError(f"DocuSign could not read the account ({info.status_code}).")
        accounts = info.json().get("accounts") or []
        account = next((a for a in accounts if a.get("account_id") == self.account_id), None)
        if account is None:
            raise DocuSignError("The account id is not one of the accounts this DocuSign user can use.")
        self._base = f"{account['base_uri']}/restapi/v2.1/accounts/{self.account_id}"
        return token

    async def _call(self, method: str, path: str, *, json: dict | None = None, params: dict | None = None) -> httpx.Response:
        token = await self._login()
        async with httpx.AsyncClient(timeout=60) as http:
            r = await http.request(method, f"{self._base}{path}", json=json, params=params, headers={"Authorization": f"Bearer {token}"})
        if r.status_code >= 400:
            detail = r.text[:400]
            try:
                detail = r.json().get("message") or r.json().get("errorCode") or detail
            except Exception:  # noqa: BLE001
                pass
            raise DocuSignError(f"DocuSign said: {detail}")
        return r

    # --- API --------------------------------------------------------------
    async def check(self) -> str:
        """Log in and read the account; returns its name."""
        await self._login()
        r = await self._call("GET", "")
        return r.json().get("accountName") or self.account_id

    async def create_envelope(self, body: dict) -> str:
        r = await self._call("POST", "/envelopes", json=body)
        return r.json()["envelopeId"]

    async def tab_list(self, envelope_id: str, recipient_id: str) -> dict[str, list[dict]]:
        """One signer's fields with their ids and pages: ``{"initialHereTabs": [{"tabId", "pageNumber"}], ...}``."""
        return (await self._call("GET", f"/envelopes/{envelope_id}/recipients/{recipient_id}/tabs")).json()

    async def delete_initials(self, envelope_id: str, recipient_id: str, tab_ids: list[str]) -> None:
        if tab_ids:
            await self._call("DELETE", f"/envelopes/{envelope_id}/recipients/{recipient_id}/tabs",
                             json={"initialHereTabs": [{"tabId": t} for t in tab_ids]})

    async def send_draft(self, envelope_id: str) -> None:
        await self._call("PUT", f"/envelopes/{envelope_id}", json={"status": "sent"})

    async def discard(self, envelope_id: str) -> None:
        """Throw a draft away (it goes to the account's recycle bin)."""
        await self._call("PUT", "/folders/recyclebin", json={"envelopeIds": [envelope_id]})

    async def get_envelope(self, envelope_id: str) -> dict:
        """The envelope with its signers: ``{"status", "declinedReason"?, "signers": [{"recipientId", "status", "signedDateTime"}]}``."""
        env = (await self._call("GET", f"/envelopes/{envelope_id}")).json()
        rec = (await self._call("GET", f"/envelopes/{envelope_id}/recipients")).json()
        return {"status": env.get("status", ""), "declinedReason": env.get("voidedReason") or env.get("declinedReason"),
                "completedDateTime": env.get("completedDateTime"), "signers": rec.get("signers", [])}

    async def tabs(self, envelope_id: str) -> list[dict]:
        """Where DocuSign placed each field: ``[{"recipientId", "name", "tabs": {"signHereTabs": [{"pageNumber", "xPosition", "yPosition"}]}}]``."""
        rec = (await self._call("GET", f"/envelopes/{envelope_id}/recipients", params={"include_tabs": "true"})).json()
        out = []
        for signer in rec.get("signers", []):
            kinds = {}
            for kind, items in (signer.get("tabs") or {}).items():
                kinds[kind] = [{"pageNumber": int(t.get("pageNumber", 0)), "xPosition": t.get("xPosition"), "yPosition": t.get("yPosition")}
                               for t in items]
            out.append({"recipientId": signer.get("recipientId"), "name": signer.get("name"), "tabs": kinds})
        return out

    async def download(self, envelope_id: str, which: str = "combined") -> bytes:
        return (await self._call("GET", f"/envelopes/{envelope_id}/documents/{which}")).content

    async def void(self, envelope_id: str, reason: str) -> None:
        await self._call("PUT", f"/envelopes/{envelope_id}", json={"status": "voided", "voidedReason": reason[:200]})

    async def resend(self, envelope_id: str, signers: list[dict]) -> None:
        """Send the signing email again to the signers who have not signed (``[{"recipientId", "name", "email"}]``)."""
        await self._call("PUT", f"/envelopes/{envelope_id}/recipients", params={"resend_envelope": "true"}, json={"signers": signers})
