"""A fake Grana IR with invented data, in the shape of the real answers. Nothing here belongs to a real person."""
import datetime as dt
import html
import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

NOW = dt.datetime.now(ZoneInfo("America/Sao_Paulo"))


def back(n: int) -> str:
    """AAAA-MM, n months ago."""
    k = NOW.year * 12 + NOW.month - 1 - n
    return f"{k // 12}-{k % 12 + 1:02d}"


PAID, OPEN, NEW = "a" * 24, "b" * 24, "c" * 24
CARD, PDF = "d" * 24, b"%PDF-1.4\n%teste\n%%EOF\n"
ZERO = {"swingTrade": 0, "dayTrade": 0, "reit": 0}


def tax(total, sales=0, charge=None, **more):
    return {"total": total, "isMonthReconciled": True, "swingTradeStockTotalSales": sales, **({"charge": charge} if charge else {}),
            "balance": {"accumulatedLoss": {**ZERO, "dayTrade": -320.5}, "tax": {**ZERO, "swingTrade": total},
                        "withholding": {"swingAndDayTrade": 1.35, "reit": 0}}, **more}


def charge(value, status="pending", **more):
    return {"value": value, "status": status, "canChargeAutomatically": True, "paymentMethodsAvailable": ["pix", "credit-card"], "hasReceiptFile": False,
            "creditCardFeeDetails": {"feeRate": .03, "feeValue": round(value * .03, 2), "amountChargedWithFee": round(value * 1.03, 2)},
            "dueDate": f"{back(0)}-28T00:00:00.000Z", "createdAt": f"{back(0)}-01T00:00:00.000Z", "calculatedAmount": value,
            "items": [{"description": "Imposto de renda", "price": value, "quantity": 1}], **more}


def event(symbol, result, **more):
    return {"symbol": symbol, "result": result, "taxAmount": round(max(result, 0) * .15, 2), "quantity": 100, "positionType": "Comum",
            "assetType": "acao", "operationType": "Venda", "taxRate": .15, "price": 30.0, "averagePrice": 25.0, "exempt": False, **more}


class State:
    def __init__(self):
        self.calls, self.down, self.token, self.n = [], set(), "", 0
        self.refresh, self.code = "", ""        # what the authorization gave to the app
        self.invoices = {PAID: "paid", OPEN: "pending"}
        self.info = {"fullName": "Ana Teste", "address": {"zipCode": "20000-000", "number": "1"}, "creditCards": [{"_id": CARD, "brand": "Visa", "lastDigits": "4242"}]}
        self.methods, self.receipt_asked = {}, []
        self.source, self.auto, self.paid, self.offices = "INTERNAL", True, True, []
        self.plan = {"_id": "ir-anual", "price": 199.9, "payCycle": "ANNUAL", "display": {"shortName": "Grana IR", "salesPitch": "Imposto do mês", "perks": [{"description": "IR mensal", "icon": "check"}]},
                     "properties": {"taxReturnCreditPrice": 99.9, "subscriptionBased": True, "maxInstallments": 12, "taxReturnReportAccess": "none"}}
        self.better = {**self.plan, "_id": "mais-anual", "price": 399.9, "display": {"shortName": "Mais Grana", "perks": [{"description": "Declaração automática", "icon": "check"}]},
                       "properties": {**self.plan["properties"], "taxReturnReportAccess": "unlimited"}}
        self.credits, self.reconciled, self.reports, self.credit_invoice, self.buyable = 1, False, [], None, False
        self.notes = [{"id": f"{i:024x}", "title": f"Aviso {i}", "body": "Texto <b>do</b> aviso", "category": "x", "source": "radar", "link": None,
                       "status": "unread" if i < 3 else "read", "readAt": None, "receivedAt": NOW.isoformat(), "expiresAt": NOW.isoformat()} for i in range(25)]
        self.months = {
            back(6): {"notAllowedCTAMessage": {"title": "Assine para ver este mês", "perks": ["Todos os meses liberados"]}},
            back(5): tax(0, 12000), back(4): tax(6.4, 25000), back(3): tax(210.15, 31000, charge(210.15, id=PAID, invoiceId=PAID, isChargeEnabled=True)),
            back(2): tax(95.2, 28000, charge(97.11, invoiceId=OPEN, isChargeEnabled=True)),
            back(1): tax(480, 43000, charge(480, isChargeEnabled=True, canInformPayment=True)), back(0): tax(75, 8000, optimization={
                "status": "ready", "totalIncomeTax": 75, "target": 20, "deadline": (NOW + dt.timedelta(days=2)).strftime("%Y-%m-%dT00:00:00.000Z"),
                "operations": [{"type": "sell", "quantity": 40, "symbol": "MGLU3"}]})}
        self.events = {back(1): {"result": {}, "events": {
            f"{back(1)}-10": [event("PETR4", 497.0), event("XPML11", -80.0, positionType="FII", assetType="fii")],
            f"{back(1)}-21": [event("VALE3", 1200.0, exempt=True)]}},
            back(0): {"result": {}, "events": {f"{back(0)}-02": [event("ITUB4", 500.0), event("BOVA11", 60.0, assetType="etf")]}}}
        self.onboarding = {"status": "completed", "processes": [], "documentNumber": "11122233344"}
        self.b3 = {"eligible": True, "status": "unauthorized"}
        self.years = [{"reference_year": 2023, "tag": "reconciled"}, {"reference_year": 2022, "tag": "divergent"}]
        self.loss, self.locked = {}, False
        self.opening = [{"equity_id": "petr4", "broker_id": "b1", "broker_name": "Corretora A", "shares": 100, "price": None, "calculated_average_price": 21.5, "last_closing_price": 30.0},
                        {"equity_id": "xpml11", "broker_id": None, "shares": 10, "price": None}]
        self.later = [{"equity_id": "vale3", "broker_id": "b1", "date": "2024-03-09", "shares": 5, "price": None, "last_closing_price": 60.0}]
        self.statuses = {"b3iAuthorized": True, "b3LoadDelayed": False, "portfolioConfiguration": {"isIncomplete": False}}

    def metrics(self):
        days = [(NOW.date() - dt.timedelta(days=i)).isoformat() + "T00:00:00.000Z" for i in range(400, -1, -1)]
        hist = [{"lowerBoundary": round(-.3 + i * .05, 2), "count": c} for i, c in enumerate([2, 5, 12, 30, 60, 90, 70, 40, 20, 8, 3])]
        one = {"userMetric": .1234, "ibovMetric": .08, "histogram": hist,
               "userHistory": [{"date": d, "value": i * .0003} for i, d in enumerate(days)],
               "ibovHistory": [{"date": d, "value": i * .0002} for i, d in enumerate(days)]}
        return {"periods": {p: {"performance": one, "volatility": {**one, "userMetric": .21}, "drawdown": {**one, "userMetric": .12}}
                            for p in ("max", "last12Months", "last30Days")}}

    def positions(self):
        p = lambda t, n, k, q, v, **m: {"ticker": t, "companyName": n, "equityType": k, "shares": q, "closePrice": v / q, "value": v,
                                        "averagePrice": v / q * .9, "grossUnrealizedProfit": v * .1, **m}
        return {"date": NOW.date().isoformat(), "positions": [
            p("PETR4", "Petrobras", "Ação", 300, 9600), p("BOVA11", "iShares Ibovespa", "ETF", 100, 13200),
            p("XPML11", "XP Malls", "FII", 40, 4400), p("AAPL34", "Apple", "BDR", 60, 3300, pendingReview=True),
            p("<b>X</b>", "Nome <img src=x onerror=alert(1)>", "Ação", 10, 100)]}

    def dividends(self):
        d = lambda t, a, day: {"equitySymbol": t, "amount": a, "amountPerEquities": a / 100, "equitiesQuantity": 100, "typeLabel": "Dividendo",
                               "paymentDate": day, "exDate": f"{back(1)}-05"}
        return {"totalReceivedYtd": 900.0, "totalReceivedLast12Months": 1450.5, "provisionsUpdateStatus": "updated",
                "months": [{"key": back(i), "totalReceived": 50.0 + i * 5, "totalToReceive": 30 if i == 0 else 0} for i in range(20)],
                "futureProvisions": [d("PETR4", 120.0, f"{back(-1)}-15"), d("XPML11", 36.8, None)]}


def serve(state: State):
    class H(BaseHTTPRequestHandler):
        def _answer(self, st, body=None):
            b = b"" if body is None else json.dumps(body).encode()
            self.send_response(st)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _page(self, text):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode())

        def _do(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            form = "urlencoded" in self.headers.get("Content-Type", "")
            body = dict(urllib.parse.parse_qsl(raw.decode())) if form else json.loads(raw or b"null")
            s, call = state, (self.command, self.path)
            s.calls.append((*call, body, dict(self.headers)))
            if self.path in s.down:
                return self._answer(503)
            if self.path.startswith("/autorizar?"):
                q = dict(urllib.parse.parse_qsl(self.path.split("?", 1)[1]))
                s.code = "codigo-1"
                back_to = q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": s.code, "state": q["state"]})
                deny = q["redirect_uri"] + "?" + urllib.parse.urlencode({"error": "access_denied", "state": q["state"]})
                return self._page(f"<h1>Autorizar?</h1><a id=sim href='{html.escape(back_to)}'>Autorizar</a> <a id=nao href='{html.escape(deny)}'>Recusar</a>")
            if call == ("POST", "/api/oauth/token"):
                if (body.get("client_id"), body.get("client_secret")) != ("app-de-teste", "segredo-do-app"):
                    return self._answer(401, {"error": "invalid_client"})
                first = body["grant_type"] == "authorization_code"
                if not (s.code and body.get("code") == s.code) if first else not (s.refresh and body.get("refresh_token") == s.refresh):
                    return self._answer(400, {"error": "invalid_grant"})
                s.n += 1
                s.token, s.code = f"acesso-{s.n}", ""
                s.refresh = s.refresh if not first else f"renovacao-{s.n}"
                return self._answer(200, {"access_token": s.token, "token_type": "Bearer", "expires_in": 3600, "refresh_token": s.refresh})
            if call == ("POST", "/api/oauth/revoke"):
                if body.get("token") == s.refresh:
                    s.refresh = s.token = ""
                return self._answer(200)
            if not s.token or self.headers.get("Authorization") != f"Bearer {s.token}":
                return self._answer(401, {})
            if call == ("POST", "/invoice/list"):
                return self._answer(200, [{"_id": i, "status": s.invoices[i]} for i in body["ids"]])
            if m := re.fullmatch(r"/invoice/([0-9a-f]{24})", self.path):
                return self._answer(200, {"_id": m[1], "status": s.invoices[m[1]], "paymentMethod": s.methods.get(m[1], "pix"), "items": [
                    {"description": "IR", "price": 480, "quantity": 1}, {"description": "Multa", "price": 9.5, "quantity": 1}],
                    "pix": {"qrCodeText": "00020126PIXDETESTE", "qrCode": "iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAAAAACMfPpKAAAAGklEQVR4nGP4z8CAibAIgUWxAVxqR02gvwkAQjH0DNFUjqUAAAAASUVORK5CYII="}})
            if m := re.fullmatch(r"/subscriptions/(subscribe|renew|upgrade|test-drive)", self.path):
                s.invoices[NEW], s.methods[NEW] = "paid" if body.get("creditCardId") else "pending", "credit_card" if body.get("creditCardId") else "pix"
                return self._answer(200, {"invoiceId": NEW, "qrCodeText": "x"})
            if call in (("POST", "/unsubscribe"), ("POST", "/resubscribe")):
                s.auto = call[1] == "/resubscribe"
                return self._answer(200)
            if call == ("POST", "/payment-info/update"):
                s.info.update(body)
                return self._answer(200, s.info)
            if call == ("POST", "/payment-info/set-preferred-payment-method"):
                s.info["preferredPaymentMethod"] = body
                return self._answer(200, s.info)
            if call == ("POST", "/payment-info/remove-credit-card"):
                s.info["creditCards"] = [c for c in s.info["creditCards"] if c["_id"] != body["creditCardId"]]
                return self._answer(200)
            if m := re.fullmatch(r"/api/external-manager-link/(lookup|link)\?code=(\w+)", self.path):
                if m[2] != "ABC12345":
                    return self._answer(404, {"error": "Código não encontrado"})
                office = {"officeName": "Escritório Teste", "officeCode": m[2], "category": None}
                if m[1] == "link":
                    s.offices = [{**office, "sharedAt": NOW.isoformat()}]
                return self._answer(200, office)
            if self.command == "DELETE" and self.path == "/api/external-manager-link/unlink/ABC12345":
                s.offices = []
                return self._answer(204)
            if call == ("POST", "/tax-return/report"):
                y = int(body["reportSubmissionYear"])
                if y == NOW.year and y not in s.reports:
                    s.credits -= 1
                s.reports.append(y)
                return self._answer(200, {"success": True})
            if call == ("POST", "/tax-return/report/charge"):
                card = body["paymentMethod"] == "credit-card"
                s.invoices[NEW], s.methods[NEW], s.credit_invoice = "paid" if card else "pending", body["paymentMethod"].replace("-", "_"), NEW
                s.credits += card
                return self._answer(200, {"status": "sent", "invoiceId": NEW})
            if self.command == "GET" and self.path.startswith("/tax-return/requirements?submissionYears="):
                return self._answer(200, {"portfolioConfiguration": True, "creditBalance": s.credits, "years": [
                    {"submissionYear": y, "reconciliation": s.reconciled or y < NOW.year, "alreadyHasAccessForYear": y < NOW.year or y in s.reports,
                     "progress": {"copiaCola": {"gerado": y in s.reports, "enviado": y in s.reports}}} for y in map(int, self.path.split("=")[1].split(","))]})
            if m := re.fullmatch(r"/darf-receipt/request/([0-9a-f]{24})", self.path):
                s.receipt_asked.append(m[1])
                next(c for x in s.months.values() if (c := x.get("charge", {})).get("id") == m[1])["darfReceiptPending"] = True
                return self._answer(200, {})
            if re.fullmatch(r"/darf-receipt/[0-9a-f]{24}", self.path):
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(PDF)))
                self.end_headers()
                return self.wfile.write(PDF)
            if call == ("GET", "/payment-info"):
                return self._answer(200, s.info)
            if call == ("POST", "/income-tax/charge"):
                card = body["paymentMethod"] == "credit-card"
                if card and body.get("creditCardId") != CARD:
                    return self._answer(400, {"message": "Cartão não encontrado."})
                s.invoices[NEW], s.methods[NEW] = "paid" if card else "pending", body["paymentMethod"]
                s.months[body["referenceMonth"]]["charge"].update(status="committed", invoiceId=NEW)
                return self._answer(200, {"invoiceId": NEW, "paymentMethod": body["paymentMethod"]})
            if call == ("POST", "/income-tax/charge/request"):
                s.months[body["referenceMonth"]]["charge"]["status"] = "requested"
                return self._answer(200, {"status": "requested"})
            if call == ("POST", "/income-tax/optimization"):
                o = s.months[body["referenceMonth"]]["optimization"]
                o.update(status="in_progress" if body["action"] == "start" else "ready", startedDate=NOW.isoformat())
                return self._answer(200, {})
            if self.path.startswith("/notifications"):
                u = urllib.parse.urlsplit(self.path)
                q, unread = dict(urllib.parse.parse_qsl(u.query)), lambda: sum(n["status"] == "unread" for n in s.notes)
                if self.command == "GET":
                    a, v = int(q.get("cursor", 0)), [n for n in s.notes if q.get("status") in (None, n["status"])]
                    return self._answer(200, {"items": v[a:a + 20], "nextCursor": str(a + 20) if len(v) > a + 20 else None, "unreadCount": unread()})
                for n in s.notes:
                    if u.path.endswith("/read-all") or n["id"] in u.path:
                        n["status"] = "unread" if u.path.endswith("/unread") else "read"
                if self.command == "DELETE":
                    s.notes = [n for n in s.notes if n["id"] not in u.path]
                return self._answer(200, {"unreadCount": unread()})
            if call == ("POST", "/income-tax/charge/informed-payment"):
                p = body["payments"][0]
                c = s.months[p["referenceMonth"]]["charge"]
                if not c.get("canInformPayment"):
                    return self._answer(409, {"message": "Este mês já foi pago."})
                a = p.get("amount", c["calculatedAmount"])
                c.update(status="informed", canInformPayment=False, informedPayment={
                    "source": "user", "amount": a, "informedAt": NOW.isoformat(), "calculatedAmountWithFees": c["calculatedAmount"],
                    "divergence": "lower" if a < c["calculatedAmount"] - 1 else None})
                return self._answer(200, {})
            if m := re.fullmatch(r"/income-tax/charge/informed-payment/(.{7})", self.path):
                c = s.months[m[1]]["charge"]
                c.pop("informedPayment")
                c.update(status="pending", canInformPayment=True)
                return self._answer(204)
            if m := re.fullmatch(r"/bff/income-tax/events/(.{7})", self.path):
                return self._answer(200, s.events.get(m[1], {"result": None, "events": {}}))
            if re.fullmatch(r"/api/engine/portfolio/provisions/received/.{7}", self.path):
                return self._answer(200, s.dividends()["futureProvisions"][:1])
            base, _, query = self.path.partition("?")
            setup = "/api/engine/portfolio/selectable-year-initial-setup"
            if call == ("POST", "/api/engine/onboarding-web-eligibility-check"):
                return self._answer(200, {"eligible": s.b3["eligible"]})
            if call == ("POST", "/api/engine/b3/authorization-check"):
                return self._answer(200, {"status": s.b3["status"]})
            if call == ("POST", "/bff/trigger-web-onboarding"):
                s.onboarding["status"] = "loading"
                return self._answer(200, {"triggered": True})
            if call == ("POST", "/api/engine/portfolio/reconciliation/request-review"):
                if s.statuses.get("reconciliationStatus") != "divergent":
                    return self._answer(422, {"message": "reconciliation is not divergent"})
                s.statuses["reconciliationReviewRequested"] = True
                return self._answer(200, {})
            if self.command == "GET" and base == "/bff/income-tax/portfolio-cutoff-history":
                return self._answer(200, {"impacts": ["Impostos apurados serão recalculados."] if query == "year=2022" else []})
            if base.startswith(setup):
                part, lists = base[len(setup):], {"/positions-snapshot": s.opening, "/intermediate-positions": s.later}
                if self.command == "GET":
                    return self._answer(200, s.years if not part else s.loss if part == "/loss" else lists[part])
                if part == "/loss":
                    s.loss = body["loss"]
                    return self._answer(200, s.loss)
                if part in lists:
                    for new in body["positions"]:
                        for old in lists[part]:
                            if all(old.get(k) == new.get(k) for k in ("equity_id", "broker_id", *(["date"] if "date" in new else []))):
                                old["price"] = new["price"]
                    return self._answer(200, lists[part])
                if not s.loss or any(p["price"] is None for p in s.opening):
                    return self._answer(422, {"error": "Todos os preços médios e prejuízos acumulados precisam estar preenchidos para confirmar."})
                s.statuses.update(initialSetupLocked=True, initialSetupYear=body["portfolio_start_year"], setupRecalculationStatus="in_progress")
                return self._answer(200, {"locked": True})
            year = lambda y, st, kinds: {"reportSubmissionYear": y, "title": f"Declaração {y}", "subtitle": f"Ano-base {y - 1}", "status": st,
                                         "availableTypes": kinds, "reconciliation": True}
            got = {"/bff/income-tax/monthly": lambda: {"portfolioIncomplete": False, "lastIntegration": NOW.isoformat(), "monthlyIncomeTax": s.months},
                   "/onboarding/status": lambda: s.onboarding, "/api/engine/statuses": lambda: s.statuses, "/v2/portfolio": s.metrics,
                   "/api/engine/portfolio/positions/current": s.positions, "/api/engine/portfolio/provisions/summary": s.dividends,
                   "/user": lambda: {"_id": "u1", "email": "ana@exemplo.com", "name": "Ana Teste", "phoneNumber": "5500000000000",
                                     "subscriptionManagementSource": s.source, "autoRenew": s.auto, "subscription": {
                                         "plan": s.plan if s.paid else {**s.plan, "_id": "free", "price": 0, "display": {"shortName": "Gratuito"}, "properties": {**s.plan["properties"], "subscriptionBased": False}},
                                         "expirationDate": "2027-06-11T00:00:00.000Z"}},
                   "/bff/subscriptions/actions/lead": lambda: {"subscribe": [s.plan, s.better, {**s.plan, "_id": "ir-mensal", "price": 24.9, "payCycle": "MONTHLY", "properties": {**s.plan["properties"], "maxInstallments": 1}}]},
                   "/api/external-manager-link/status": lambda: {"consentData": s.offices},
                   "/tax-return/report-password": lambda: {"password": "aB3xYz"},
                   "/bff/subscriptions/actions/customer": lambda: {"isIndividualReportBuyingAllowed": s.buyable, "renew": {"type": "RENEW", "price": 179.9, "fullPrice": 199.9, "plan": s.plan},
                                                                    "upsell": {"type": "UPGRADE", "price": 250.0, "fullPrice": 399.9, "plan": s.better}},
                   "/tax-return": lambda: {"reportSubmissionYear": str(NOW.year), "requirements": {"reconciliation": s.reconciled, "configuration": True}},
                   "/tax-returns": lambda: {"portfolioConfiguration": True, "credits": {"balance": s.credits}, "lastCreditChargeInvoiceId": s.credit_invoice, "current": year(NOW.year, "locked", ["COPY_AND_PASTE", "PRE_FILLED"]),
                                            "previous": [year(NOW.year - 1, "unlocked", ["COPY_AND_PASTE"])]}}.get(self.path)
            return self._answer(200, got()) if got and self.command == "GET" else self._answer(404, {})

        do_GET = do_POST = do_DELETE = do_PATCH = _do

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}"
