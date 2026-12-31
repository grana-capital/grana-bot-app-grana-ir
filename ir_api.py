"""Grana IR API: login, session and calls. Never logs, prints or returns the password or the token.

The password is used once, to log in, and is not kept. The token is kept like a password: encrypted, in
app-data/grana-ir/account/, a folder Grana Bot always deletes when the app is removed.

Only the routes in READ and WRITE can be called. None of them creates a charge or spends a tax return credit.
"""
from __future__ import annotations

import http.client
import json
import re
import secrets
import shutil
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from grana_kit import write_private

API = "https://api.grana.capital"
RENEW_AFTER = 30 * 86400
MONTH = r"20\d{2}-(?:0[1-9]|1[0-2])"
READ = [("GET", r"/api/v1/user"), ("GET", r"/onboarding/status"), ("GET", r"/api/engine/statuses"), ("GET", r"/v2/portfolio"),
        ("GET", r"/api/engine/portfolio/positions/current"), ("GET", r"/api/engine/portfolio/provisions/summary"),
        ("GET", rf"/api/engine/portfolio/provisions/received/{MONTH}"), ("GET", r"/bff/income-tax/monthly"),
        ("GET", rf"/bff/income-tax/events/{MONTH}"), ("GET", r"/tax-return"), ("GET", r"/tax-returns"),
        ("POST", r"/invoice/list")]      # a POST that only reads
WRITE = [("POST", r"/income-tax/charge/informed-payment"), ("DELETE", rf"/income-tax/charge/informed-payment/{MONTH}")]


class IrError(Exception):
    """code for the log and the bot; message for the person."""

    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code, self.message = code, message

    def view(self) -> dict:
        return {"code": self.code, "message": self.message}


class Unreachable(IrError):
    """No usable answer: a write may or may not have taken effect."""

    def __init__(self):
        super().__init__("unreachable", "O Grana IR não respondeu agora. Tente de novo em instantes.")


class SessionExpired(IrError):
    def __init__(self):
        super().__init__("not_connected", "A conta do Grana IR não está conectada. Abra Apps → Grana IR e entre de novo.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):      # the token must not follow a redirect to another host
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def month(value) -> str:
    value = str(value or "")
    if not re.fullmatch(MONTH, value):
        raise IrError("month", "Escolha um mês no formato AAAA-MM.")
    return value


class Api:
    def __init__(self, base: Path, api: str = API):
        self.account, self.api = Path(base) / "account", api.rstrip("/")
        self._cache: tuple | None = None

    # -- session --------------------------------------------------------------------------------------
    def _save(self, token: str, name: str, email: str) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        key, nonce = secrets.token_bytes(32), secrets.token_bytes(12)
        body = json.dumps({"t": token, "n": name, "e": email, "at": time.time()}).encode()
        write_private(self.account / "key", key)
        write_private(self.account / "session", nonce + AESGCM(key).encrypt(nonce, body, b"grana-ir"))

    def session(self) -> dict | None:
        """{t: token, n: name, e: email, at} or None. Reads the disk every time: another process may have disconnected."""
        try:
            raw, key = (self.account / "session").read_bytes(), (self.account / "key").read_bytes()
        except OSError:
            return None
        if self._cache and self._cache[0] == raw:
            return self._cache[1]
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            d = json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], b"grana-ir"))
        except (InvalidTag, ValueError):
            return None
        self._cache = (raw, d)
        return d

    def forget(self) -> None:
        self._cache = None
        shutil.rmtree(self.account, ignore_errors=True)

    # -- calls ----------------------------------------------------------------------------------------
    def _send(self, method: str, route: str, body=None, token: str = "", timeout: float = 40) -> tuple[int, object]:
        # Not a browser: never send an Origin header.
        headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif method == "POST":
            data = b""
        req = urllib.request.Request(self.api + route, data=data, headers=headers, method=method)
        try:
            with _OPENER.open(req, timeout=timeout) as r:
                st, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            try:
                st, raw = e.code, e.read()
            except (OSError, http.client.HTTPException):
                raise Unreachable() from None
        except (OSError, http.client.HTTPException):
            raise Unreachable() from None
        try:
            return st, json.loads(raw) if raw else {}
        except ValueError:
            if st < 300:         # a page instead of data must not look like an empty portfolio
                raise Unreachable() from None
            return st, {}

    def call(self, method: str, route: str, body=None):
        """The JSON of an allowed route. Never repeats a write. A 401 ends the session."""
        if not any(m == method and re.fullmatch(r, route) for m, r in READ + WRITE):
            raise IrError("not_allowed", "Este app não faz isso no Grana IR.")
        s = self.session()
        if not s:
            raise SessionExpired()
        st, j = self._send(method, route, body, s["t"])
        if st == 401 and method == "GET":        # one stray 401 must not disconnect the person
            time.sleep(.5)
            st, j = self._send(method, route, body, s["t"])
        code = j.get("code") if isinstance(j, dict) else None
        if st == 401 or st == 403 and code == "account_inactivated":
            if (self.session() or {}).get("t") == s["t"]:
                self.forget()
            raise SessionExpired()
        if st == 429 or st >= 500:
            raise Unreachable()
        if st >= 300:
            said = j.get("message") if isinstance(j, dict) else None      # the API explains its refusals to the person
            raise IrError("refused", said[:300] if isinstance(said, str) and said and method != "GET" else "O Grana IR não aceitou esse pedido.")
        return j

    def many(self, **routes) -> dict:
        """Several reads at once: {name: {"data": ...} | {"error": {...}}}. One failing does not hide the others."""
        def one(route):
            try:
                return {"data": self.call(*route) if isinstance(route, tuple) else self.call("GET", route)}
            except SessionExpired:
                raise
            except IrError as e:
                return {"error": e.view()}
        with ThreadPoolExecutor(max_workers=len(routes)) as pool:
            jobs = {k: pool.submit(one, r) for k, r in routes.items()}
            return {k: f.result() for k, f in jobs.items()}

    # -- login ----------------------------------------------------------------------------------------
    def enter(self, email: str, password: str) -> None:
        email = email.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise IrError("email", "Confira o e-mail.")
        if not password:
            raise IrError("password", "Digite a senha.")
        st, j = self._send("POST", "/api/v1/login", {"email": email, "password": password}, timeout=30)
        j = j if isinstance(j, dict) else {}
        if st == 429 and j.get("code") == "too_many_attempts":
            raise IrError("wait", "Foram muitas tentativas. Espere alguns minutos e tente de novo.")
        if st == 429 or st >= 500:
            raise Unreachable()
        if st == 403:
            raise IrError("other_account", "Essa conta não entra por aqui. Confira no site do Grana IR.")
        if st == 401:
            raise IrError("password", "E-mail ou senha não conferem. Use os mesmos do Grana IR.")
        token = j.get("auth_token")
        if st >= 300 or not isinstance(token, str) or not token:
            raise IrError("refused", "O Grana IR não aceitou a entrada. Tente de novo em instantes.")
        user = j.get("user") if isinstance(j.get("user"), dict) else {}
        self._save(token, str(user.get("name") or ""), str(user.get("email") or email))

    def renew(self) -> None:
        """A new token once a month. Failing here changes nothing: the current one still works."""
        s = self.session()
        if not s or time.time() - s.get("at", 0) < RENEW_AFTER:
            return
        try:
            st, j = self._send("POST", "/api/v1/refresh_token", token=s["t"], timeout=20)
        except IrError:
            return
        token = j.get("auth_token") if st == 200 and isinstance(j, dict) else None
        if isinstance(token, str) and token and (self.session() or {}).get("t") == s["t"]:
            self._save(token, s["n"], s["e"])
