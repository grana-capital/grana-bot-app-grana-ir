"""Grana IR app: the bot's tools, which only read, and the services the pages call.
The account belongs to Grana Bot: it shows the authorization screen, keeps the access and cancels it."""
import grana_kit

from .ir_api import Api, IrError, NotConnected  # noqa: F401  the routine uses the errors
from .ir_app import Ir, this_month

app = grana_kit.app(__file__)
IR = Ir(Api())
SITE = "https://web.grana.capital"

# what the pages call, with the same name here and in ir_app.py
for _name in ("portfolio", "taxes", "tax_return", "tax_events", "inform_payment", "remove_informed_payment", "setup", "b3_check", "b3_link", "save_loss",
              "confirm_setup", "request_review", "open_charge", "payment_options", "pay", "receipt", "request_receipt", "request_report",
              "report_password", "credit_options", "buy_credit", "account", "invoice", "buy_plan", "auto_renew", "save_billing", "card", "office",
              "optimize", "notices", "notice"):
    app.service(_name)(getattr(IR, _name))
app.service("provisions_month")(IR.dividends_month)


@app.service("save_positions")
def save_positions(year, items):
    return IR.save_prices(year, items)


@app.service("save_later_positions")
def save_later_positions(year, items):
    return IR.save_prices(year, items, later=True)


# -- the bot's tools: none of them changes anything ---------------------------------------------------------
@app.tool("ir_status", "Se a conta do Grana IR está conectada. Chame primeiro. Traz as regras do app: siga-as. A conta se conecta em "
          "Apps → Grana IR, não em Conexões.", emoji="🔌", rules=True)
def status():
    return {"connected": IR.api.connected(), "this_month": this_month(), "site": SITE}


@app.tool("ir_tax_month", "Imposto de renda mensal sobre investimentos: sem mês, a situação de todos; com mês, o cálculo e as operações dele.", emoji="🧮",
          month="AAAA-MM; vazio para ver todos os meses")
def tax_month(month=""):
    d = IR.taxes()
    if d.get("error"):
        return d
    months = d.pop("months")
    if not month:         # the overview: every month in one line
        return {**d, "months": [{k: m[k] for k in ("month", "state", "total", "current", "pay_from") if m.get(k) is not None}
                                | ({"darf_value": m["darf"]["value"], "due": m["darf"]["due"]} if m.get("darf") else {}) for m in months]}
    events = IR.tax_events(month)
    return {**d, "month": next((m for m in months if m["month"] == month), None), "operations": events}


@app.tool("ir_portfolio", "Carteira de investimentos no Grana IR: ativos, preço médio, lucro, rentabilidade, volatilidade e queda máxima.", emoji="💼")
def portfolio():
    d = IR.portfolio()
    d.pop("dividends", None)
    d["periods"] = {p: {m: {k: v[k] for k in ("user", "ibov", "above")} for m, v in ms.items()} for p, ms in d.get("periods", {}).items()}
    return d


@app.tool("ir_dividends", "Proventos: totais, por mês, por ano e os futuros. Com mês, o detalhe do que foi recebido nele.", emoji="💵",
          month="AAAA-MM; vazio para o resumo")
def dividends(month=""):
    if month:
        return IR.dividends_month(month)
    d = IR.portfolio()
    return {**(d.get("dividends") or {}), "error_reading": "dividends" in d["errors"]}


@app.tool("ir_tax_return", "Situação da declaração anual no Grana IR: ano atual, anos anteriores, créditos e pendências.", emoji="📄")
def tax_return():
    return IR.tax_return()


register = app.register
