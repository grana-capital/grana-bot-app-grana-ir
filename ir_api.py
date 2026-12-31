"""Grana IR API. The person authorizes the access on Grana IR's own screen, and Grana Bot keeps it: this plugin never sees a
password or a token. It asks Grana Bot for a route and gets the answer.

Only the routes in READ and WRITE are used, and Grana Bot has its own list. Creating a charge happens only from the page, after the
person confirms: no tool of the bot reaches it. None of them spends a tax return credit.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import grana_kit

APP_ID = "grana-ir"
MONTH = r"20\d{2}-(?:0[1-9]|1[0-2])"
YEAR = r"20\d{2}"
SETUP = "/api/engine/portfolio/selectable-year-initial-setup"
OFFICE, OFFICE_CODE = "/api/external-manager-link", r"[A-Fa-f0-9]{6,12}"
OID = r"[0-9a-f]{24}"
READ = [("GET", r"/onboarding/status"), ("GET", r"/api/engine/statuses"), ("GET", r"/v2/portfolio"),
        ("GET", r"/api/engine/portfolio/positions/current"), ("GET", r"/api/engine/portfolio/provisions/summary"),
        ("GET", rf"/api/engine/portfolio/provisions/received/{MONTH}"), ("GET", r"/bff/income-tax/monthly"),
        ("GET", rf"/bff/income-tax/events/{MONTH}"), ("GET", r"/tax-return"), ("GET", r"/tax-returns"),
        ("POST", r"/invoice/list"),      # a POST that only reads, like the two B3 checks below
        ("POST", r"/api/engine/onboarding-web-eligibility-check"), ("POST", r"/api/engine/b3/authorization-check"),
        ("GET", SETUP), ("GET", rf"{SETUP}/(?:positions-snapshot|loss|intermediate-positions)\?year={YEAR}"),
        ("GET", rf"/bff/income-tax/portfolio-cutoff-history\?year={YEAR}"),
        ("GET", rf"/invoice/{OID}"), ("GET", r"/payment-info"), ("GET", rf"/darf-receipt/{OID}"),
        ("GET", r"/user"), ("GET", rf"/tax-return/requirements\?submissionYears={YEAR}(?:,{YEAR}){{0,9}}"), ("GET", r"/tax-return/report-password"),
        ("GET", r"/bff/subscriptions/actions/(?:customer|lead)"), ("GET", rf"{OFFICE}/status"), ("GET", rf"{OFFICE}/lookup\?code={OFFICE_CODE}"),
        ("GET", r"/notifications\?limit=20(?:&status=(?:unread|read))?(?:&cursor=[A-Za-z0-9_%.-]{1,300})?")]
# Grana Bot holds what changes the account until the person confirms on its own screen
WRITE = [("POST", SETUP), ("POST", rf"{SETUP}/(?:positions-snapshot|loss|intermediate-positions)"),
         ("POST", r"/bff/trigger-web-onboarding"), ("POST", r"/api/engine/portfolio/reconciliation/request-review"),
         ("POST", r"/income-tax/charge/informed-payment"), ("DELETE", rf"/income-tax/charge/informed-payment/{MONTH}"),
         ("GET", rf"/darf-receipt/request/{OID}"),      # a GET that writes
         ("POST", r"/income-tax/charge"), ("POST", r"/income-tax/charge/request"), ("POST", r"/income-tax/optimization"),
         ("POST", r"/tax-return/report"), ("POST", r"/tax-return/report/charge"),
         ("POST", r"/subscriptions/(?:subscribe|renew|upgrade|test-drive)"), ("POST", r"/unsubscribe"), ("POST", r"/resubscribe"),
         ("POST", r"/payment-info/(?:update|set-preferred-payment-method|remove-credit-card)"),
         ("POST", rf"{OFFICE}/link\?code={OFFICE_CODE}"), ("DELETE", rf"{OFFICE}/unlink/{OFFICE_CODE}"),
         ("PATCH", rf"/notifications/{OID}/(?:read|unread)"), ("POST", r"/notifications/read-all"), ("DELETE", rf"/notifications/{OID}")]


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


class NotConnected(IrError):
    def __init__(self):
        super().__init__("not_connected", "A conta do Grana IR não está conectada. Abra Apps → Grana IR e autorize o acesso.")


def month(value) -> str:
    value = str(value or "")
    if not re.fullmatch(MONTH, value):
        raise IrError("month", "Escolha um mês no formato AAAA-MM.")
    return value


class Api:
    @staticmethod
    def _ask(body: dict) -> tuple[int, dict]:
        try:
            st, r = grana_kit.post("apps_oauth", {"app": APP_ID, **body}, timeout=80)
        except (OSError, ValueError):
            raise Unreachable() from None
        return st, r if isinstance(r, dict) else {}

    def connected(self) -> bool:
        st, r = self._ask({"estado": True})
        if st != 200:
            raise Unreachable()
        return r.get("conectada") is True

    def call(self, method: str, route: str, body=None):
        """The JSON of an allowed route. Never repeats a write."""
        if not any(m == method and re.fullmatch(r, route) for m, r in READ + WRITE):
            raise IrError("not_allowed", "Este app não faz isso no Grana IR.")
        st, r = self._ask({"metodo": method, "rota": route, **({} if body is None else {"corpo": body})})
        if r.get("code") == "not_connected":
            raise NotConnected()
        if r.get("code") == "needs_confirmation":
            raise IrError("needs_confirmation", "Falta você confirmar na tela.")
        if st != 200 or not isinstance(r.get("http"), int):
            raise Unreachable()
        st, j = r["http"], r.get("dados")
        if st == 403 and isinstance(j, dict) and j.get("code") == "account_inactivated":
            raise IrError("inactive", "Esta conta está inativa no Grana IR. Confira em web.grana.capital.")
        if st == 429 or st >= 500:
            raise Unreachable()
        if st >= 300:
            said = (j.get("message") or j.get("error")) if isinstance(j, dict) else None      # the API explains its refusals to the person
            raise IrError("refused", said[:300] if isinstance(said, str) and said and method != "GET" else "O Grana IR não aceitou esse pedido.")
        return j

    def many(self, **routes) -> dict:
        """Several reads at once: {name: {"data": ...} | {"error": {...}}}. One failing does not hide the others."""
        def one(route):
            try:
                return {"data": self.call(*route) if isinstance(route, tuple) else self.call("GET", route)}
            except NotConnected:
                raise
            except IrError as e:
                return {"error": e.view()}
        with ThreadPoolExecutor(max_workers=len(routes)) as pool:
            jobs = {k: pool.submit(one, r) for k, r in routes.items()}
            return {k: f.result() for k, f in jobs.items()}
