"""A read-only Gmail connection to one inbox: the address your applications are sent with.

You allow it on Google's own page, so no password is seen here.
"""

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
from roleradar.mail.alerts import CONFIRMATIONS, SENDERS, is_genuine
from roleradar.mail.updates import QUERY as UPDATES_QUERY
from roleradar.sources.http import SourceError

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"  # Google refuses any change made with this.
SIGN_IN_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
CONNECT_TRIES = 7  # With growing waits, about 30 seconds in all. A Mac that just woke up is not online at once.
MAX_ALERTS = 50
MAX_UPDATES = 1000
ALERTS_QUERY = f"from:({' OR '.join(SENDERS)}) -from:{CONFIRMATIONS} newer_than:14d"


class Gmail:
    def __init__(self, folder: Path, transport: httpx2.BaseTransport | None = None) -> None:
        self._token_file = folder / "gmail_token.json"
        self._client_file = folder / "google_client.json"
        transport = transport or httpx2.HTTPTransport(retries=CONNECT_TRIES)
        self._http = httpx2.Client(transport=transport, timeout=30, follow_redirects=False)
        self._pending: dict[str, str] | None = None

    @property
    def configured(self) -> bool:
        return self._client() is not None

    @property
    def connected(self) -> bool:
        return self._token_file.exists()

    @property
    def address(self) -> str | None:
        """The inbox you allowed."""
        try:
            return json.loads(self._token_file.read_text(encoding="utf-8")).get("address")
        except (OSError, ValueError):
            return None

    def save_client(self, content: bytes) -> None:
        """Keep the file that Google gives you for a desktop app."""
        try:
            client = json.loads(content)["installed"]
            kept = {"client_id": client["client_id"], "client_secret": client["client_secret"]}
        except (ValueError, KeyError, TypeError) as error:
            raise ConfigError(
                "This is not the file Google gives for a desktop app. Create a client of the type Desktop app, and choose"
                " Download JSON."
            ) from error
        _write_private(self._client_file, kept)

    def sign_in_url(self, redirect: str, address: str) -> str:
        """Google's page that asks for your permission. It sends you back to `redirect` with a one-use code."""
        client = self._client()
        if client is None:
            raise ConfigError("Google needs a one-time setup first. Follow the steps in Settings, under Email.")
        verifier = secrets.token_urlsafe(48)
        self._pending = {
            "state": secrets.token_urlsafe(24), "verifier": verifier, "redirect": redirect, "address": address,
        }  # fmt: skip
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return f"{SIGN_IN_URL}?" + urlencode(
            {
                "client_id": client["client_id"],
                "login_hint": address,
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
        try:
            address = self._get(PROFILE_URL, {"Authorization": f"Bearer {reply['access_token']}"}, {})["emailAddress"]
        except SourceError as error:
            self._revoke(reply["refresh_token"])
            raise ConfigError(str(error)) from error
        if _inbox(address) != _inbox(pending["address"]):
            self._revoke(reply["refresh_token"])
            raise ConfigError(
                f"You chose {address}, but the agent asked for {pending['address']}. No email was read. Try again with that"
                " account, or change your email under Your details."
            )
        _write_private(self._token_file, {"refresh_token": reply["refresh_token"], "address": address})

    def disconnect(self) -> bool:
        """Forget the access. Returns False if Google could not be told, so you can remove it there."""
        if not self.connected:
            return True
        try:
            token = self._refresh_token()
        except ConfigError:  # Damaged, so there is nothing to tell Google.
            token = None
        self._token_file.unlink()
        return token is not None and self._revoke(token)

    def _revoke(self, token: str) -> bool:
        try:
            return self._http.post(REVOKE_URL, data={"token": token}).status_code == 200
        except httpx2.HTTPError:
            return False

    def alerts(self, seen: set[str]) -> Iterator[tuple[str, bytes | None]]:
        """Recent emails from job alert senders, without the ones already read. None if Gmail did not verify the sender."""
        for email_id, message in self._search(ALERTS_QUERY, MAX_ALERTS, seen):
            yield email_id, message if is_genuine(message) else None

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
        client = self._client()
        if client is None:
            raise ConfigError("The Google setup is missing. Follow the steps in Settings, under Email.")
        try:
            response = self._http.post(TOKEN_URL, data=fields | client)
        except httpx2.HTTPError as error:
            raise ConfigError("Google could not be reached. Try again later.") from error
        if response.status_code == 200:
            return response.json()
        if "invalid_grant" in response.text:
            if fields["grant_type"] == "refresh_token":
                self._token_file.unlink(missing_ok=True)  # It will never work again, so you are asked again.
            raise ConfigError("Google has ended the permission to read your email. Allow it again to go on.")
        if "invalid_client" in response.text:
            raise ConfigError("Google does not accept the file from your one-time setup. Create a new client and add its file.")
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
            return json.loads(self._token_file.read_text(encoding="utf-8"))["refresh_token"]
        except FileNotFoundError as error:  # It ended while this work was waiting for its turn.
            raise ConfigError("There is no permission to read your email. Allow it again to go on.") from error
        except (OSError, ValueError, KeyError) as error:
            raise ConfigError("The saved Gmail connection is damaged. Disconnect it in Settings, then allow it again.") from error

    def _client(self) -> dict[str, str] | None:
        """What tells Google which app is asking: from .env, or from the file you added in Settings."""
        names = ("client_id", "client_secret")
        found = {name: os.environ.get(f"ROLERADAR_GOOGLE_{name.upper()}", "") for name in names}
        if all(found.values()):
            return found
        try:
            return json.loads(self._client_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None


def _inbox(address: str) -> str:
    """Gmail ignores capitals, dots, and anything after a plus sign."""
    name, _, host = address.strip().lower().partition("@")
    if host in ("gmail.com", "googlemail.com"):
        return name.split("+")[0].replace(".", "") + "@gmail.com"
    return f"{name}@{host}"


def _write_private(path: Path, content: dict[str, str]) -> None:
    path.unlink(missing_ok=True)
    # Created readable by you only, before anything is written to it.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(content, file)
