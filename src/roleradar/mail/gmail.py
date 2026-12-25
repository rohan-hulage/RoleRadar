"""A read-only Gmail connection. You sign in on Google's own page, so no password is seen here."""

import base64
import hashlib
import json
import os
import secrets
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlencode

import httpx2

from roleradar.config import ConfigError
from roleradar.mail.alerts import SENDERS, is_genuine
from roleradar.mail.updates import QUERY as UPDATES_QUERY
from roleradar.sources.http import SourceError

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"  # Google refuses any change made with this.
SIGN_IN_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
MAX_ALERTS = 50
MAX_UPDATES = 1000
ALERTS_QUERY = f"from:({' OR '.join(SENDERS)}) newer_than:14d"


class Gmail:
    def __init__(self, folder: Path, transport: httpx2.BaseTransport | None = None) -> None:
        self._token_file = folder / "gmail_token.json"
        self._http = httpx2.Client(transport=transport, timeout=30, follow_redirects=False)
        self._pending: dict[str, str] | None = None

    @property
    def configured(self) -> bool:
        return bool(os.environ.get("ROLERADAR_GOOGLE_CLIENT_ID") and os.environ.get("ROLERADAR_GOOGLE_CLIENT_SECRET"))

    @property
    def connected(self) -> bool:
        return self._token_file.exists()

    def sign_in_url(self, redirect: str) -> str:
        """Google's sign-in page. It sends you back to `redirect` with a one-use code."""
        if not self.configured:
            raise ConfigError("Add your Google client ID and secret to .env first. See docs/EMAIL.md.")
        verifier = secrets.token_urlsafe(48)
        self._pending = {"state": secrets.token_urlsafe(24), "verifier": verifier, "redirect": redirect}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return f"{SIGN_IN_URL}?" + urlencode(
            {
                "client_id": os.environ["ROLERADAR_GOOGLE_CLIENT_ID"],
                "redirect_uri": redirect,
                "response_type": "code",
                "scope": SCOPE,
                "state": self._pending["state"],
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent",
            }
        )

    def finish_sign_in(self, state: str, code: str | None) -> None:
        pending, self._pending = self._pending, None
        if not pending or not secrets.compare_digest(state.encode(), pending["state"].encode()):
            raise ConfigError("That sign-in was not started here, or it is out of date. Try again.")
        if not code:
            raise ConfigError("Gmail was not connected, because access was not allowed.")
        reply = self._token(
            grant_type="authorization_code",
            code=code,
            code_verifier=pending["verifier"],
            redirect_uri=pending["redirect"],
        )
        if SCOPE not in reply.get("scope", "").split() or not reply.get("refresh_token"):
            raise ConfigError("Gmail was not connected, because reading email was not allowed.")
        self._save(reply["refresh_token"])

    def disconnect(self) -> bool:
        """Forget the access. Returns False if Google could not be told, so you can remove it there."""
        if not self.connected:
            return True
        token = self._refresh_token()
        self._token_file.unlink()
        try:
            return self._http.post(REVOKE_URL, data={"token": token}).status_code == 200
        except httpx2.HTTPError:
            return False

    def alerts(self) -> list[bytes]:
        """Recent job alert emails whose sender Gmail has verified."""
        return [message for _, message in self._search(ALERTS_QUERY, MAX_ALERTS, set()) if is_genuine(message)]

    def updates(self, seen: set[str]) -> Iterator[tuple[str, bytes]]:
        """Emails that may be about an application, oldest first, without the ones already read."""
        return self._search(UPDATES_QUERY, MAX_UPDATES, seen)

    def _search(self, query: str, limit: int, seen: set[str]) -> Iterator[tuple[str, bytes]]:
        try:
            access = self._token(grant_type="refresh_token", refresh_token=self._refresh_token())["access_token"]
        except ConfigError as error:
            raise SourceError(str(error)) from error
        headers = {"Authorization": f"Bearer {access}"}
        ids, page = [], {}
        while len(ids) < limit:
            listed = self._get(MESSAGES_URL, headers, {"q": query, "maxResults": min(limit, 500)} | page)
            ids += [item["id"] for item in listed.get("messages", [])]
            if not listed.get("nextPageToken"):
                break
            page = {"pageToken": listed["nextPageToken"]}
        for message_id in reversed(ids[:limit]):  # Gmail lists the newest first.
            if message_id not in seen:
                raw = self._get(f"{MESSAGES_URL}/{message_id}", headers, {"format": "raw"})["raw"]
                yield message_id, base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))

    # ----- Requests -----

    def _token(self, **fields: str) -> dict:
        if not self.configured:
            raise ConfigError("the Google client ID and secret are missing from .env. See docs/EMAIL.md.")
        fields |= {
            "client_id": os.environ["ROLERADAR_GOOGLE_CLIENT_ID"],
            "client_secret": os.environ["ROLERADAR_GOOGLE_CLIENT_SECRET"],
        }
        try:
            response = self._http.post(TOKEN_URL, data=fields)
        except httpx2.HTTPError as error:
            raise ConfigError("Google could not be reached. Try again later.") from error
        if response.status_code == 200:
            return response.json()
        if "invalid_grant" in response.text:
            raise ConfigError("Google has ended the connection. Disconnect and connect Gmail again in Settings.")
        if "invalid_client" in response.text:
            raise ConfigError("Google does not accept the client ID and secret in .env.")
        raise ConfigError(f"Google refused the request (HTTP {response.status_code}).")

    def _get(self, url: str, headers: dict[str, str], params: dict) -> dict:
        try:
            response = self._http.get(url, headers=headers, params=params)
        except httpx2.HTTPError as error:
            raise SourceError("Gmail could not be reached. Try again later.") from error
        if response.status_code == 403:
            raise SourceError("Gmail refused access. Check that the Gmail API is turned on. See docs/EMAIL.md.")
        if response.status_code != 200:
            raise SourceError(f"Gmail refused the request (HTTP {response.status_code}).")
        return response.json()

    def _refresh_token(self) -> str:
        try:
            return json.loads(self._token_file.read_text())["refresh_token"]
        except (OSError, ValueError, KeyError) as error:
            raise ConfigError("the saved Gmail connection is damaged. Connect again in Settings.") from error

    def _save(self, refresh_token: str) -> None:
        self._token_file.unlink(missing_ok=True)
        # Created readable by you only, before anything is written to it.
        descriptor = os.open(self._token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as file:
            json.dump({"refresh_token": refresh_token}, file)
