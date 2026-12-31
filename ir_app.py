"""What the pages and the bot read, built from the Grana IR API. The tax itself always comes ready from the API; here there are
only the sums and labels its own screens show."""
from __future__ import annotations

import datetime as dt
import math
import re
import urllib.parse
from zoneinfo import ZoneInfo

from .ir_api import OFFICE, OFFICE_CODE, OID, SETUP, Api, IrError, Unreachable, month as valid_month

LIMIT = 20000            # monthly stock sales under which swing trade profit is exempt
MIN_DARF = 10            # the smallest DARF the tax authority takes
TOLERANCE = 1            # paid and calculated amounts closer than this are the same
POINTS = 160             # enough for a chart; the whole history can have thousands of days
PERIODS = ("max", "last24Months", "last12Months", "yearToDate", "last30Days")
METHODS = ("pix", "bank-slip", "credit-card")      # only a card already saved in Grana IR: its number never passes through here
METRICS = ("performance", "volatility", "drawdown")
TYPES = {"acao": "Ação", "fii": "FII", "bdr": "BDR", "etf": "ETF", "opcao": "Opção"}
ADDRESS = {"zip": "zipCode", "street": "street", "number": "number", "extra": "complement", "district": "district", "city": "city", "state": "state"}
BR = ZoneInfo("America/Sao_Paulo")
STOPS = {None: {"title": "Falta vincular a B3", "text": "A sua conta do Grana IR ainda não está ligada à B3. Vincule para o Grana IR importar os seus investimentos.",
                "button": "Vincular a B3", "go": "b3", "icon": "link"},
         "loading": {"title": "Sincronizando…", "text": "O Grana IR está buscando os seus dados na B3. Isso pode levar alguns minutos.", "icon": "atualizar"},
         "failed": {"title": "A B3 não respondeu ao Grana IR", "text": "Tente de novo mais tarde em web.grana.capital.", "icon": "erro"}}
NOTICES = {"b3_expired": {"tone": "warning", "text": "A permissão da B3 venceu e os números podem estar velhos.", "button": "Renovar a permissão", "go": "b3"},
           "setup_incomplete": {"tone": "warning", "title": "Configuração de Carteira", "text": "Ainda falta um passo para você ter a sua Carteira totalmente configurada.",
                                "button": "Continuar configuração", "go": "configurar"},
           "b3_late": {"tone": "info", "text": "Instabilidade na B3: dados serão atualizados assim que normalizar."}}


def cents(v: float) -> float:
    return math.floor(v * 100 + .5) / 100


def num(v) -> float:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def obj(v) -> dict:
    return v if isinstance(v, dict) else {}


def rows(v) -> list[dict]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def this_month() -> str:
    return dt.datetime.now(BR).strftime("%Y-%m")


def day(v) -> str | None:
    """AAAA-MM-DD of an API date, or None."""
    v = str(v or "")[:10]
    try:
        return dt.date.fromisoformat(v).isoformat()
    except ValueError:
        return None


# -- monthly tax -------------------------------------------------------------------------------------------
def state_of(m: dict, invoice: str | None, current: bool) -> str:
    """What the month needs from the person, in the order the Grana IR screen decides it."""
    charge, total = obj(m.get("charge")), num(m.get("total"))
    status, has_invoice = charge.get("status"), bool(charge.get("invoiceId"))
    if status == "informed":
        return "informed"
    if invoice == "paid":
        return "paid"
    if current:
        return "open"
    if status == "requested":
        return "requested"
    if status == "commit_failed":
        return "failed"
    if has_invoice:
        return {"pending": "pending", "expired": "expired", "canceled": "canceled"}.get(invoice or "", "unknown")
    if m.get("validationPeriodBlockReleaseDate"):
        return "checking"
    if charge.get("isChargeEnabled"):
        return "to_pay"
    if total == 0:
        return "exempt"
    if 0 < total < MIN_DARF:
        return "accumulates"
    return "to_pay" if total >= MIN_DARF else "none"


def month_view(key: str, m: dict, invoices: dict | None, now: str) -> dict:
    if "notAllowedCTAMessage" in m:
        cta = obj(m["notAllowedCTAMessage"])
        return {"month": key, "current": key == now, "state": "blocked",
                "blocked": {"title": str(cta.get("title") or ""), "perks": [str(p) for p in cta.get("perks") or []]}}
    charge, balance = obj(m.get("charge")), obj(m.get("balance"))
    loss, tax, held = (obj(balance.get(k)) for k in ("accumulatedLoss", "tax", "withholding"))
    informed, sales = obj(charge.get("informedPayment")), num(m.get("swingTradeStockTotalSales"))
    current = key == now
    view = {
        "month": key, "current": current, "total": num(m.get("total")), "reconciled": m.get("isMonthReconciled") is not False,
        "state": state_of(m, (invoices or {}).get(charge.get("invoiceId")), current),
        "pay_from": day(m.get("validationPeriodBlockReleaseDate")), "stock_sales": sales,
        "exemption": "over" if sales > LIMIT else "likely" if current else "exempt",
        "loss": {"swing": num(loss.get("swingTrade")), "day": num(loss.get("dayTrade")), "fii": num(loss.get("reit"))},
        "tax": {"swing": num(tax.get("swingTrade")), "day": num(tax.get("dayTrade")), "fii": num(tax.get("reit"))},
        "withheld": {"swing_day": num(held.get("swingAndDayTrade")), "fii": num(held.get("reit"))},
    }
    if charge:
        view["darf"] = {
            "value": num(charge.get("value")), "due": day(charge.get("dueDate")), "late": str(charge.get("latePaymentMessage") or ""),
            "items": [{"text": str(i.get("description") or ""), "value": cents(num(i.get("price")) * (num(i.get("quantity")) or 1))}
                      for i in rows(charge.get("items"))],
            "calculated": charge.get("calculatedAmount"), "accumulated_in": charge.get("accumulatedIn"),
            "can_inform": charge.get("canInformPayment") is True and charge.get("calculatedAmount") is not None,
            "open_invoice": bool(charge.get("openInvoice")), "automatic": charge.get("canChargeAutomatically") is True,
            "methods": [k for k in METHODS if k in (charge.get("paymentMethodsAvailable") or [])], "fees_until": charge.get("latePaymentFeesValidUntil"),
            "receipt": "ready" if charge.get("hasReceiptFile") is True else "waiting" if charge.get("darfReceiptPending") is True else "ask" if charge.get("id") else ""}
    if opt := obj(m.get("optimization")):
        view["optimization"] = {"status": opt.get("status"), "tax": num(opt.get("totalIncomeTax")), "target": max(num(opt.get("target")), 0),
                                "deadline": day(opt.get("deadline")), "started": day(opt.get("startedDate")),
                                "sell": [{"symbol": str(o.get("symbol") or ""), "quantity": num(o.get("quantity"))} for o in rows(opt.get("operations"))]}
    if informed:
        view["informed"] = {"amount": num(informed.get("amount")), "at": day(informed.get("informedAt")),
                            "by": {"user": "por você", "manager": f"por {informed.get('sourceName') or 'seu escritório'}"}.get(
                                informed.get("source"), "pelo Grana"),
                            "divergence": informed.get("divergence"), "corrected": bool(informed.get("correctionConfirmedAt"))}
    return view


# -- operations of a month ---------------------------------------------------------------------------------
def is_stock(e: dict) -> bool:
    """Swing trade in a stock, the only thing the monthly limit exempts. The API separates units; without it, the asset type."""
    if e.get("swingTradeStock") is not None:
        return bool(e["swingTradeStock"])
    return e.get("positionType") == "Comum" and e.get("assetType") == "acao"


def breakdown(events: list[dict]) -> dict:
    def total(test):
        return cents(sum(num(e.get("result")) for e in events if test(e.get("positionType"))))
    d, f = total(lambda t: t == "Day trade"), total(lambda t: t == "FII")
    s = total(lambda t: t not in ("Day trade", "FII"))
    return {"total": cents(s + d + f), "swing": s, "day": d, "fii": f}


def line_view(e: dict, date: str, likely_exempt: bool) -> dict:
    result, price, avg, qty = (e.get(k) for k in ("result", "price", "averagePrice", "quantity"))
    buy = e.get("operationType") == "Compra"
    predicted = likely_exempt and is_stock(e) and not e.get("exempt")
    exempt = bool(e.get("exempt")) or predicted
    reverted = exempt and num(result) >= 0         # exemption reverts tax on profit, never the credit of a loss
    gross = cents(price * qty) if price is not None and qty is not None else None
    fees = None
    if None not in (price, avg, qty, result):
        fees = abs(cents((avg - price if buy else price - avg) * qty - result))
    return {"date": date, "symbol": str(e.get("symbol") or ""), "operation": "Recompra" if buy else "Venda", "quantity": qty,
            "type": "Day trade" if e.get("positionType") == "Day trade" else TYPES.get(e.get("assetType"), "Ação"),
            "price": price, "average_price": avg, "gross": gross, "fees": fees,
            "net": None if gross is None or fees is None else cents(gross + fees if buy else gross - fees),
            "result": result, "rate": 0 if reverted else e.get("taxRate"), "tax": 0 if reverted else e.get("taxAmount"),
            "situation": "loss" if num(result) < 0 else "exempt" if exempt else "taxable", "predicted": predicted}


def events_view(key: str, data: dict, stock_sales: float | None, current: bool) -> dict:
    """The sums use what the API settled; only the label of each line anticipates the exemption of the month still open."""
    days = obj(data.get("events"))
    flat = [(d, e) for d in sorted(days, reverse=True) for e in rows(days[d])]
    events = [e for _, e in flat]
    if events and all(e.get("result") is None for e in events):
        return {"month": key, "blocked": True, "lines": []}
    stocks = cents(sum(num(e.get("result")) for e in events if not e.get("exempt") and is_stock(e)))
    likely = current and stock_sales is not None and stock_sales <= LIMIT and stocks >= 0
    return {"month": key, "blocked": False, "taxable": breakdown([e for e in events if not e.get("exempt")]),
            "exempt": breakdown([e for e in events if e.get("exempt")]), "lines": [line_view(e, d, likely) for d, e in flat]}


# -- portfolio ---------------------------------------------------------------------------------------------
def thin(points: list[dict]) -> list[dict]:
    """At most POINTS of them, always keeping the first and the last."""
    if len(points) <= POINTS:
        return points
    step = (len(points) - 1) / (POINTS - 1)
    return [points[round(i * step)] for i in range(POINTS)]


def metric_view(m: dict) -> dict:
    user, hist = m.get("userMetric"), rows(m.get("histogram"))
    everyone = sum(num(p.get("count")) for p in hist)
    ibov = {day(p.get("date")): p.get("value") for p in rows(m.get("ibovHistory"))}
    return {"user": user, "ibov": m.get("ibovMetric"),
            "above": None if user is None or not everyone else
            sum(num(p.get("count")) for p in hist if num(p.get("lowerBoundary")) < user) / everyone,
            "histogram": [[num(p.get("lowerBoundary")), num(p.get("count"))] for p in hist],
            "history": [[day(p.get("date")), num(p.get("value")), ibov.get(day(p.get("date")))] for p in thin(rows(m.get("userHistory")))]}


def position_view(p: dict) -> dict:
    review = bool(p.get("pendingReview"))
    return {"ticker": str(p.get("ticker") or ""), "company": str(p.get("companyName") or ""), "type": str(p.get("equityType") or ""),
            "shares": num(p.get("shares")), "value": num(p.get("value")), "close": p.get("closePrice"), "review": review,
            "average": None if review else p.get("averagePrice"), "profit": None if review else p.get("grossUnrealizedProfit")}


def dividend_view(p: dict) -> dict:
    return {"ticker": str(p.get("equitySymbol") or ""), "type": str(p.get("typeLabel") or ""), "pay": day(p.get("paymentDate")),
            "ex": day(p.get("exDate")), "quantity": num(p.get("equitiesQuantity")), "unit": num(p.get("amountPerEquities")),
            "amount": num(p.get("amount"))}


def dividends_view(d: dict, now: str) -> dict:
    months = sorted(({"month": str(m.get("key") or "")[:7], "received": num(m.get("totalReceived")), "to_receive": num(m.get("totalToReceive"))}
                     for m in rows(d.get("months"))), key=lambda m: m["month"])
    years: dict[str, list[float]] = {}
    for m in months:
        years.setdefault(m["month"][:4], [0.0] * 12)[int(m["month"][5:7]) - 1] += m["received"]
    totals, closed = [], int(now[5:7]) - 1
    for i, (y, v) in enumerate(sorted(years.items())):
        before, change = years.get(str(int(y) - 1)), None
        cut = closed if y == now[:4] else 12       # the current year is compared over closed months only
        if before and sum(before[:cut]):
            change = (sum(v[:cut]) - sum(before[:cut])) / sum(before[:cut])
        totals.append({"year": y, "total": cents(sum(v)), "months": v, "change": change, "first": i == 0, "current": y == now[:4]})
    ever = d.get("totalReceivedAllTime")
    return {"year": num(d.get("totalReceivedYtd")), "last12": num(d.get("totalReceivedLast12Months")),
            "ever": cents(sum(m["received"] for m in months)) if ever is None else ever, "months": months, "years": totals,
            "future": [dividend_view(p) for p in rows(d.get("futureProvisions"))],
            "updating": d.get("provisionsUpdateStatus") == "updating", "as_of": day(d.get("b3FutureProvisionsReferenceDate"))}


LOSSES = {"swing": "swing_trade_loss", "day": "day_trade_loss", "fii": "reit_loss"}
SUBSCRIPTION = re.compile(r"\w{4}(1|2|12)", re.I)      # the only papers whose price can be zero


def valid_cpf(v) -> str:
    d = re.sub(r"\D", "", v if isinstance(v, str) else "")
    if len(d) == 11 and len(set(d)) > 1 and all(int(d[n]) == sum(int(x) * (n + 1 - i) for i, x in enumerate(d[:n])) * 10 % 11 % 10 for n in (9, 10)):
        return d
    raise IrError("cpf", "Confira o CPF.")


def valid_year(v) -> int:
    if re.fullmatch(r"20\d{2}", str(v)):
        return int(v)
    raise IrError("year", "Escolha o ano de início.")


def money(v, message: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < 1e9:
        raise IrError("amount", message)
    return cents(v)


def setup_row(p: dict) -> dict:
    price, hint, close = p.get("price"), p.get("calculated_average_price"), p.get("last_closing_price")
    return {"id": p.get("equity_id"), "broker": p.get("broker_id"), "broker_name": p.get("broker_name") or "", "shares": p.get("shares"),
            "price": price, "hint": hint, "close": close, "date": day(p.get("date"))}


class Ir:
    def __init__(self, api: Api):
        self.api = api

    def _ready(self, data: dict, needs_setup: bool = True) -> dict:
        """What every page needs to know first: is the brokerage data of this person already in Grana IR?
        stop: there is nothing to show yet. notice: one at a time, the most serious first."""
        on, st = obj(obj(data.get("onboarding")).get("data")), obj(obj(data.get("statuses")).get("data"))
        setup = obj(st.get("portfolioConfiguration"))      # the answer also has the CPF: it stops here
        out = {"b3": on.get("status") if "data" in obj(data.get("onboarding")) else "unknown", "b3_expired": st.get("b3iAuthorized") is False,
               "b3_late": st.get("b3LoadDelayed") is True, "setup_incomplete": needs_setup and setup.get("isIncomplete") is True}
        stop = STOPS.get(out["b3"])
        notice = next((v for k, v in NOTICES.items() if out[k]), None)
        return {**out, **({"stop": stop} if stop else {}), **({"notice": notice} if notice else {})}

    def taxes(self) -> dict:
        got = self.api.many(monthly="/bff/income-tax/monthly", onboarding="/onboarding/status", statuses="/api/engine/statuses")
        out = {"connected": True, **self._ready(got), "months": []}
        if "error" in got["monthly"]:
            return {**out, "error": got["monthly"]["error"]}
        d = obj(got["monthly"]["data"])
        months = {k: obj(v) for k, v in obj(d.get("monthlyIncomeTax")).items()}
        ids = sorted({c["invoiceId"] for m in months.values() if (c := obj(m.get("charge"))).get("invoiceId")})
        invoices = None
        if ids:
            try:
                invoices = {i.get("_id"): i.get("status") for i in rows(self.api.call("POST", "/invoice/list", {"ids": ids}))}
            except IrError:
                pass         # those months say "could not check", never "to pay"
        now = this_month()
        out = {"connected": True, **self._ready(got, bool(d.get("portfolioIncomplete")))}
        return {**out, "updated": day(d.get("lastIntegration")),
                "months": [month_view(k[:7], months[k], invoices, now) for k in sorted(months)]}

    def tax_events(self, month: str) -> dict:
        month, now = valid_month(month), this_month()
        reads = {"events": f"/bff/income-tax/events/{month}", **({"monthly": "/bff/income-tax/monthly"} if month == now else {})}
        got = self.api.many(**reads)
        if "error" in got["events"]:
            return {"month": month, "error": got["events"]["error"]}
        cur = obj(obj(obj(obj(got.get("monthly")).get("data")).get("monthlyIncomeTax")).get(month))
        return events_view(month, obj(got["events"]["data"]), cur.get("swingTradeStockTotalSales"), month == now)

    def portfolio(self) -> dict:
        got = self.api.many(metrics="/v2/portfolio", positions="/api/engine/portfolio/positions/current",
                            dividends="/api/engine/portfolio/provisions/summary", onboarding="/onboarding/status", statuses="/api/engine/statuses")
        out = {"connected": True, **self._ready(got), "errors": [k for k in ("metrics", "positions", "dividends") if "error" in got[k]]}
        if "data" in got["metrics"]:
            periods = obj(obj(got["metrics"]["data"]).get("periods"))
            out["periods"] = {p: {m: metric_view(obj(periods[p].get(m))) for m in METRICS} for p in PERIODS if obj(periods.get(p))}
        if "data" in got["positions"]:
            d = obj(got["positions"]["data"])
            out["positions"] = sorted((position_view(p) for p in rows(d.get("positions"))), key=lambda p: -p["value"])
            out["positions_at"] = day(d.get("date"))
        if "data" in got["dividends"]:
            out["dividends"] = dividends_view(obj(got["dividends"]["data"]), this_month())
        return out

    def dividends_month(self, month: str) -> dict:
        month = valid_month(month)
        return {"month": month, "items": [dividend_view(p) for p in rows(self.api.call("GET", f"/api/engine/portfolio/provisions/received/{month}"))]}

    def tax_return(self) -> dict:
        got = self.api.many(years="/tax-returns", now="/tax-return", onboarding="/onboarding/status", statuses="/api/engine/statuses")
        out = {"connected": True, **self._ready(got)}
        if "error" in got["years"]:
            return {**out, "error": got["years"]["error"]}
        ask = self._report_needs(obj(got["years"]["data"]))
        d, need = obj(got["years"]["data"]), obj(obj(obj(got["now"]).get("data")).get("requirements"))

        def year(y: dict) -> dict:
            kinds = y.get("availableTypes") or []
            return {"year": y.get("reportSubmissionYear"), "title": str(y.get("title") or ""), "subtitle": str(y.get("subtitle") or ""),
                    "status": y.get("status"), "copy_paste": "COPY_AND_PASTE" in kinds, "prefilled": "PRE_FILLED" in kinds,
                    **ask.get(y.get("reportSubmissionYear"), {"ready": None, "free": None, "asked": None})}      # None: could not check
        return {**out, "credits": obj(d.get("credits")).get("balance"), "current": year(obj(d.get("current"))),
                "previous": [year(y) for y in rows(d.get("previous"))], "pending": {
                    "setup": d.get("portfolioConfiguration") is False or need.get("configuration") is False,
                    "review": need.get("reconciliation") is False}}

    def _report_needs(self, d: dict) -> dict:
        """{year: ready (nothing pending), free (uses no credit), asked (already sent)}. Empty when Grana IR does not say."""
        years = [y for x in (obj(d.get("current")), *rows(d.get("previous"))) if isinstance(y := x.get("reportSubmissionYear"), int)]
        if not years:
            return {}
        try:
            r = obj(self.api.call("GET", "/tax-return/requirements?submissionYears=" + ",".join(map(str, years[:10]))))
        except IrError:
            return {}
        return {y.get("submissionYear"): {"ready": r.get("portfolioConfiguration") is True and y.get("reconciliation") is True,
                                          "free": y.get("alreadyHasAccessForYear") is True, "asked": obj(obj(y.get("progress")).get("copiaCola")).get("enviado") is True}
                for y in rows(r.get("years"))}

    def request_report(self, year) -> dict:
        """Sends the report by e-mail; a year not released yet uses one credit. What would be refused is explained before asking."""
        year = valid_year(year)
        d = obj(self.api.call("GET", "/tax-returns"))
        item = next((y for y in (obj(d.get("current")), *rows(d.get("previous"))) if y.get("reportSubmissionYear") == year), None)
        need = self._report_needs(d).get(year)
        if not item or item.get("status") == "unavailable":
            raise IrError("year", "A declaração deste ano ainda não está liberada.")
        if not need:
            raise Unreachable()
        if not need["ready"]:
            raise IrError("pending", "Há pendências na carteira. Resolva antes de pedir o relatório.")
        if not need["free"] and num(obj(d.get("credits")).get("balance")) < 1:
            raise IrError("credit", "Você não tem crédito para este ano.")
        return self._write("POST", "/tax-return/report", {"reportSubmissionYear": year})

    def report_password(self) -> dict:
        return {"password": str(obj(self.api.call("GET", "/tax-return/report-password")).get("password") or "")}

    def _open_credit(self, d: dict) -> dict:
        id = str(d.get("lastCreditChargeInvoiceId") or "")
        return self._invoice(id) if re.fullmatch(OID, id) else {}

    def credit_options(self) -> dict:
        """One tax return credit: whether it can be bought, for how much, how, and the charge still open, if any."""
        got = self.api.many(user="/user", actions="/bff/subscriptions/actions/customer", info="/payment-info", years="/tax-returns")
        for g in got.values():
            if "error" in g:
                return {"error": g["error"]}
        info, price = obj(got["info"]["data"]), obj(obj(obj(obj(got["user"]["data"]).get("subscription")).get("plan")).get("properties")).get("taxReturnCreditPrice")
        last = self._open_credit(obj(got["years"]["data"]))
        return {"allowed": obj(got["actions"]["data"]).get("isIndividualReportBuyingAllowed") is True and num(price) > 0, "price": price, "billing": self._billing(info),
                "cards": self._cards(info), "open": last if last.get("status") == "pending" and last["method"] != "credit-card" else None}

    def buy_credit(self, method: str, card: str = "") -> dict:
        o = self.credit_options()
        if "error" in o:
            return o
        if o["open"]:      # a second charge while this one can still be paid would be paying twice
            return {"ok": True, **o["open"]}
        if not o["allowed"]:
            raise IrError("not_for_sale", "O seu plano não permite comprar um crédito avulso agora.")
        if method not in ("pix", "credit-card"):
            raise IrError("method", "Escolha Pix ou cartão.")
        if not o["billing"]:
            raise IrError("payment_info", "Faltam o seu nome e endereço de cobrança no Grana IR.")
        if method == "credit-card" and card not in [c["id"] for c in o["cards"]]:
            raise IrError("card", "Escolha um dos seus cartões salvos.")
        return self._write("POST", "/tax-return/report/charge", {"paymentMethod": method, **({"creditCardId": card} if method == "credit-card" else {})})

    # -- account: plan, billing data and accountant ------------------------------------------------------------
    @staticmethod
    def _plan(p: dict, price=None, full=None) -> dict:
        show, props = obj(p.get("display")), obj(p.get("properties"))
        return {"id": str(p.get("_id") or ""), "name": str(show.get("shortName") or ""), "pitch": str(show.get("salesPitch") or ""), "price": p.get("price") if price is None else price,
                "full": full, "cycle": p.get("payCycle"), "installments": int(num(props.get("maxInstallments")) or 1), "report": props.get("taxReturnReportAccess") == "unlimited",
                "perks": [{"text": str(x.get("description") or ""), "note": str(x.get("subdescription") or ""), "no": x.get("negative") is True} for x in rows(show.get("perks"))]}

    def _offers(self, user: dict) -> dict:
        """What this person can buy here, by kind. A plan paid through a store or B3 is managed there, so nothing is offered."""
        if user.get("subscriptionManagementSource") != "INTERNAL":
            return {}
        if obj(obj(obj(user.get("subscription")).get("plan")).get("properties")).get("subscriptionBased") is not True:
            return {"subscribe": [self._plan(p) for p in rows(obj(self.api.call("GET", "/bff/subscriptions/actions/lead")).get("subscribe"))]}
        d, out = obj(self.api.call("GET", "/bff/subscriptions/actions/customer")), {}
        renew, up = obj(d.get("renew")), obj(d.get("upsell"))
        if num(renew.get("price")) > 0 and renew.get("plan"):
            out["renew"] = [self._plan(obj(renew["plan"]), renew["price"], renew.get("fullPrice"))]
        kind = {"UPGRADE": "upgrade", "TEST_DRIVE": "test-drive"}.get(up.get("type"))
        if kind and num(up.get("price")) > 0:
            out[kind] = [{**self._plan(obj(up.get("plan")), up["price"], up.get("fullPrice")), **({"installments": 1} if kind == "test-drive" else {})}]
        return out

    def account(self) -> dict:
        got = self.api.many(user="/user", info="/payment-info", office=f"{OFFICE}/status", now="/tax-return")
        if "error" in got["user"]:
            return {"connected": True, "error": got["user"]["error"]}
        u, info = obj(got["user"]["data"]), obj(got["info"].get("data"))
        sub, now = obj(u.get("subscription")), obj(got["now"].get("data"))
        try:
            offers = self._offers(u)
        except Unreachable:
            offers = None      # None: could not check
        address, best = obj(info.get("address")), obj(info.get("preferredPaymentMethod"))
        return {"connected": True, "name": str(u.get("name") or ""), "email": str(u.get("email") or ""), "source": u.get("subscriptionManagementSource"), "auto_renew": u.get("autoRenew") is True,
                "plan": {**self._plan(obj(sub.get("plan"))), "paid": obj(obj(sub.get("plan")).get("properties")).get("subscriptionBased") is True, "until": day(sub.get("expirationDate")), "overdue": sub.get("onRenewalPeriod") is True},
                "offers": offers, "in_review": obj(now.get("requirements")).get("reconciliation") is False and not obj(now.get("credits")).get("balance"),
                "billing": None if "error" in got["info"] else {"ready": self._billing(info), "name": str(info.get("fullName") or ""), **{k: str(address.get(v) or "") for k, v in ADDRESS.items()}},
                "cards": [{**c, "best": best.get("method") == "credit_card" and best.get("creditCardId") == c["id"]} for c in self._cards(info)],
                "offices": None if "error" in got["office"] else [{"name": str(x.get("officeName") or ""), "code": str(x.get("officeCode") or ""), "since": day(x.get("sharedAt"))} for x in rows(obj(got["office"]["data"]).get("consentData"))]}

    def buy_plan(self, kind, plan, method, card="", installments=1) -> dict:
        user, info = obj(self.api.call("GET", "/user")), obj(self.api.call("GET", "/payment-info"))
        offer = next((p for p in self._offers(user).get(str(kind), []) if p["id"] == plan), None)
        if not offer:
            raise IrError("offer", "Esta oferta não está mais disponível. Atualize a página.")
        if not self._billing(info):
            raise IrError("payment_info", "Preencha os dados de cobrança antes de pagar.")
        if method not in ("pix", "credit-card"):
            raise IrError("method", "Escolha Pix ou cartão.")
        by_card = method == "credit-card"
        if by_card and card not in [c["id"] for c in self._cards(info)]:
            raise IrError("card", "Escolha um dos seus cartões salvos.")
        if isinstance(installments, bool) or not isinstance(installments, int) or not 1 <= installments <= (offer["installments"] if by_card else 1):
            raise IrError("installments", "Escolha o número de parcelas.")
        return self._write("POST", f"/subscriptions/{kind}", {**({} if kind == "renew" else {"planId": plan}), **({} if kind == "test-drive" else {"installments": installments}),
                                                              **({"creditCardId": card} if by_card else {})})

    def invoice(self, id) -> dict:
        if not re.fullmatch(OID, str(id or "")):
            raise IrError("invoice", "Cobrança não encontrada.")
        return self._invoice(id)

    def auto_renew(self, on) -> dict:
        user = obj(self.api.call("GET", "/user"))
        if user.get("subscriptionManagementSource") != "INTERNAL":
            raise IrError("managed", "A sua assinatura é gerenciada fora do Grana IR.")
        if (user.get("autoRenew") is True) is (on is True):
            return {"ok": True}
        return self._write("POST", "/resubscribe" if on is True else "/unsubscribe")

    def save_billing(self, data) -> dict:
        data = {k: " ".join(str(v or "").split()) for k, v in obj(data).items()}
        data["zip"] = re.sub(r"\D", "", data.get("zip", ""))
        if len(data["zip"]) != 8:
            raise IrError("zip", "Confira o CEP: são 8 números.")
        if any(not data.get(k) for k in ("name", *ADDRESS) if k != "extra"):
            raise IrError("empty", "Preencha todos os campos. Só o complemento pode ficar vazio.")
        if any(len(data.get(k, "")) > 80 or re.search(r"[<>]", data.get(k, "")) for k in ("name", *ADDRESS)):
            raise IrError("text", "Use até 80 letras em cada campo, sem os sinais < e >.")
        return self._write("POST", "/payment-info/update", {"fullName": data["name"], "address": {v: data[k] for k, v in ADDRESS.items() if data.get(k)}})

    def card(self, action, id) -> dict:
        if action not in ("prefer", "remove") or id not in [c["id"] for c in self._cards(obj(self.api.call("GET", "/payment-info")))]:
            raise IrError("card", "Cartão não encontrado.")
        if action == "remove":
            return self._write("POST", "/payment-info/remove-credit-card", {"creditCardId": id})
        return self._write("POST", "/payment-info/set-preferred-payment-method", {"method": "credit_card", "creditCardId": id})

    def office(self, action, code) -> dict:
        code = str(code or "").strip().upper()
        if not re.fullmatch(OFFICE_CODE, code) or action not in ("link", "unlink"):
            raise IrError("code", "Confira o código do escritório.")
        if action == "unlink":
            return self._write("DELETE", f"{OFFICE}/unlink/{code}")
        try:
            self.api.call("GET", f"{OFFICE}/lookup?code={code}")
        except Unreachable:
            raise
        except IrError as e:
            raise IrError("code", "Não encontrei um escritório ativo com este código.") if e.code == "refused" else e
        return self._write("POST", f"{OFFICE}/link?code={code}")

    # -- brokerage link, by the same path as Grana IR on the web -----------------------------------------------
    def b3_check(self, cpf) -> dict:
        """Can this CPF go on here? A link older than the account only goes on in the Grana IR app."""
        got = obj(self.api.call("POST", "/api/engine/onboarding-web-eligibility-check", {"cpf": valid_cpf(cpf)}))
        if not isinstance(got.get("eligible"), bool):
            raise Unreachable()
        return {"eligible": got["eligible"]}

    def b3_link(self, cpf) -> dict:
        """After the person authorizes on B3's own site: checks there, and only then asks to start the import."""
        cpf = valid_cpf(cpf)
        got = obj(self.api.call("POST", "/api/engine/b3/authorization-check", {"cpf": cpf}))
        if got.get("status") == "unauthorized":
            return {"authorized": False}
        if got.get("status") != "authorized":
            raise Unreachable()
        return self._write("POST", "/bff/trigger-web-onboarding", {"cpf": cpf})

    # -- portfolio setup ---------------------------------------------------------------------------------------
    def setup(self, year=None) -> dict:
        got = self.api.many(years=SETUP, onboarding="/onboarding/status", statuses="/api/engine/statuses")
        out = {"connected": True, **self._ready(got)}
        for k in ("statuses", "years"):
            if "error" in got[k]:
                return {**out, "error": got[k]["error"]}
        st = obj(got["statuses"]["data"])
        years = sorted(({"year": y["reference_year"], "tag": y.get("tag")} for y in rows(got["years"]["data"]) if isinstance(y.get("reference_year"), int)),
                       key=lambda y: y["year"])
        locked = st.get("initialSetupLocked") is True
        out.update(years=years, locked=locked, locked_year=st.get("initialSetupYear"), recalculation=st.get("setupRecalculationStatus"),
                   divergent=st.get("reconciliationStatus") == "divergent", review_requested=st.get("reconciliationReviewRequested") is True)
        year = st.get("initialSetupYear") if locked else year
        if year is None:
            return out
        q = f"?year={valid_year(year)}"
        got = self.api.many(positions=f"{SETUP}/positions-snapshot{q}", loss=f"{SETUP}/loss{q}", later=f"{SETUP}/intermediate-positions{q}",
                            history=f"/bff/income-tax/portfolio-cutoff-history{q}")
        for k in ("positions", "loss", "later"):
            if "error" in got[k]:
                return {**out, "error": got[k]["error"]}
        loss = obj(got["loss"]["data"])
        out["setup"] = {"year": int(year), "positions": [setup_row(p) for p in rows(got["positions"]["data"])],
                        "later": [setup_row(p) for p in rows(got["later"]["data"])], "loss": {k: loss.get(v) for k, v in LOSSES.items()},
                        "impacts": None if "error" in got["history"] else
                        [str(t) for t in obj(got["history"]["data"]).get("impacts") or []]}      # None: could not check
        return out

    def save_loss(self, year, loss) -> dict:
        loss = obj(loss)
        return self._write("POST", f"{SETUP}/loss", {"reference_year": valid_year(year), "loss": {v: money(loss.get(k), "Confira os prejuízos.") for k, v in LOSSES.items()}})

    def save_prices(self, year, items, later=False) -> dict:
        """Average price per share. Grana IR owns the quantities: only the price goes."""
        out = []
        for p in rows(items):
            one = {"equity_id": str(p.get("id") or ""), "broker_id": p.get("broker"), "price": money(p.get("price"), "Confira os preços.")}
            if one["price"] == 0 and not SUBSCRIPTION.fullmatch(one["equity_id"]):
                raise IrError("amount", "O preço não pode ser zero, a não ser em direito de subscrição.")
            out.append({**one, "date": str(p.get("date") or "")[:10]} if later else one)
        if not out:
            raise IrError("empty", "Preencha pelo menos um preço.")
        return self._write("POST", f"{SETUP}/{'intermediate-positions' if later else 'positions-snapshot'}", {"reference_year": valid_year(year), "positions": out})

    def confirm_setup(self, year) -> dict:
        return self._write("POST", SETUP, {"portfolio_start_year": valid_year(year)})

    def request_review(self) -> dict:
        return self._write("POST", "/api/engine/portfolio/reconciliation/request-review")

    # -- paying: the page asks, the person confirms, and the request goes out once ------------------------------
    def _month(self, month: str) -> dict:
        d = obj(self.api.call("GET", "/bff/income-tax/monthly"))
        return obj(obj(d.get("monthlyIncomeTax")).get(valid_month(month)))

    def open_charge(self, month: str) -> dict:
        """How to pay the charge this month already has. Creates nothing."""
        invoice = obj(self._month(month).get("charge")).get("invoiceId")
        if not re.fullmatch(OID, str(invoice or "")):
            raise IrError("no_charge", "Este mês ainda não tem cobrança gerada.")
        return {"month": month, **self._invoice(invoice)}

    def _invoice(self, id: str) -> dict:
        i = obj(self.api.call("GET", f"/invoice/{id}"))
        pix, slip, items = obj(i.get("pix")), obj(i.get("bankSlip")), rows(i.get("items"))
        value = cents(sum(num(x.get("price")) * (num(x.get("quantity")) or 1) for x in items)) if items else None
        return {"method": str(i.get("paymentMethod") or "").replace("_", "-"), "code": str(pix.get("qrCodeText") or slip.get("code") or ""),
                "qr": str(pix.get("qrCode") or ""), "value": value, "status": i.get("status")}

    def payment_options(self, month: str) -> dict:
        """The ways to pay this month, with the value of each. Of a saved card, only brand and last digits leave here."""
        charge, info = obj(self._month(month).get("charge")), obj(self.api.call("GET", "/payment-info"))
        fee = obj(charge.get("creditCardFeeDetails"))
        return {"month": month, "automatic": charge.get("canChargeAutomatically") is True, "value": num(charge.get("value")),
                "methods": [k for k in METHODS if k in (charge.get("paymentMethodsAvailable") or [])],
                "card_value": fee.get("amountChargedWithFee"), "card_fee": fee.get("feeValue"), "billing": self._billing(info),
                "cards": self._cards(info)}

    @staticmethod
    def _cards(info: dict) -> list:
        return [{"id": str(c.get("_id") or ""), "brand": str(c.get("brand") or ""), "last": str(c.get("lastDigits") or "")} for c in rows(info.get("creditCards"))]

    @staticmethod
    def _billing(info: dict) -> bool:
        address = obj(info.get("address"))
        return bool(info.get("fullName") and address.get("zipCode") and address.get("number"))

    def pay(self, month: str, method: str, card: str = "") -> dict:
        """Asks for the charge once. An invoice already open is shown again; Grana Bot reads the value and waits for the person."""
        month = valid_month(month)
        charge = obj(self._month(month).get("charge"))
        if charge.get("status") in ("informed", "paid", "requested", "committing"):
            raise IrError("settled", "Este mês já está pago ou em análise. Atualize a página.")
        if charge.get("invoiceId"):
            now = self.open_charge(month)
            if now["status"] == "paid":
                raise IrError("settled", "Este DARF já está pago.")
            if now["status"] == "pending" and now["method"] == method:
                return {"ok": True, **now}
        if charge.get("canChargeAutomatically") is not True:
            return {**self._write("POST", "/income-tax/charge/request", {"referenceMonth": month}), "requested": True}
        if method not in METHODS or method not in (charge.get("paymentMethodsAvailable") or []):
            raise IrError("method", "Esta forma de pagamento não está disponível para este mês.")
        info = obj(self.api.call("GET", "/payment-info"))
        if not self._billing(info):
            raise IrError("payment_info", "Faltam o seu nome e endereço de cobrança no Grana IR.")
        body = {"referenceMonth": month, "paymentMethod": method}
        if method == "credit-card":
            if card not in [c.get("_id") for c in rows(info.get("creditCards"))]:
                raise IrError("card", "Escolha um dos seus cartões salvos.")
            body["creditCardId"] = card
        return self._write("POST", "/income-tax/charge", body)

    def _charge_id(self, month: str) -> tuple[str, dict]:
        charge = obj(self._month(month).get("charge"))
        if not re.fullmatch(OID, str(charge.get("id") or "")):
            raise IrError("no_charge", "Este mês não tem pagamento feito pelo Grana IR.")
        return charge["id"], charge

    def receipt(self, month: str) -> dict:
        id, charge = self._charge_id(month)
        if charge.get("hasReceiptFile") is not True:
            raise IrError("no_receipt", "O comprovante ainda não está disponível.")
        got = obj(self.api.call("GET", f"/darf-receipt/{id}"))
        if got.get("tipo") != "application/pdf":
            raise Unreachable()
        return {"name": f"comprovante-darf-{month}.pdf", "data": got["arquivo"]}

    def request_receipt(self, month: str) -> dict:
        return self._write("GET", f"/darf-receipt/request/{self._charge_id(month)[0]}")

    def optimize(self, month: str, action: str) -> dict:
        if action not in ("start", "complete", "cancel"):
            raise IrError("action", "Ação desconhecida no Otimizador.")
        return self._write("POST", "/income-tax/optimization", {"action": action, "referenceMonth": valid_month(month)})

    # -- notices ------------------------------------------------------------------------------------------------
    def notices(self, status: str = "", cursor: str = "") -> dict:
        q = "/notifications?limit=20" + (f"&status={status}" if status in ("unread", "read") else "")
        d = obj(self.api.call("GET", q + (f"&cursor={urllib.parse.quote(str(cursor), safe='')}" if cursor else "")))
        return {"connected": True, "unread": num(d.get("unreadCount")), "next": d.get("nextCursor"), "items": [
            {"id": str(n.get("id") or ""), "title": str(n.get("title") or ""), "body": str(n.get("body") or ""),
             "read": n.get("status") == "read", "at": n.get("receivedAt")} for n in rows(d.get("items"))]}

    def notice(self, action: str, id: str = "") -> dict:
        if action == "read_all":
            return self._write("POST", "/notifications/read-all")
        if not re.fullmatch(OID, str(id or "")) or action not in ("read", "unread", "delete"):
            raise IrError("notice", "Aviso não encontrado.")
        return self._write("DELETE", f"/notifications/{id}") if action == "delete" else self._write("PATCH", f"/notifications/{id}/{action}", {"source": "center"} if action == "read" else {})

    # -- writes: only from the page, after the person confirms, and never repeated ------------------------------
    def _write(self, *call) -> dict:
        try:
            self.api.call(*call)
        except Unreachable:
            raise IrError("unsure", "O Grana IR não respondeu, e não sei se a mudança ficou salva. Confira o mês antes de tentar de novo.") from None
        return {"ok": True}

    def inform_payment(self, month: str, amount=None) -> dict:
        payment = {"referenceMonth": valid_month(month)}
        if amount is not None:
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 < amount < 1e9:
                raise IrError("amount", "Confira o valor pago.")
            payment["amount"] = cents(amount)
        return self._write("POST", "/income-tax/charge/informed-payment", {"payments": [payment]})

    def remove_informed_payment(self, month: str) -> dict:
        return self._write("DELETE", f"/income-tax/charge/informed-payment/{valid_month(month)}")
