"""Grana IR app: the bot's tools, which only read, and RPC, which Grana Bot calls for the pages.
The account belongs to Grana Bot: it shows the authorization screen, keeps the access and cancels it."""
import json
import logging
from pathlib import Path

from .ir_api import Api, IrError, NotConnected
from .ir_app import Ir, this_month

logger = logging.getLogger(__name__)
HERE = Path(__file__).parent
IR = Ir(Api())
SITE = "https://web.grana.capital"


def _safe(fn):
    """IrError becomes an answer that says what to do."""
    try:
        return fn()
    except NotConnected as e:
        return {"connected": False, "error": e.view()}
    except IrError as e:
        logger.info("grana_ir_error %s", e.code)
        return {"error": e.view()}


RPC = {
    "portfolio": lambda p: IR.portfolio(),
    "taxes": lambda p: IR.taxes(),
    "tax_return": lambda p: IR.tax_return(),
    "provisions_month": lambda p: IR.dividends_month(p.get("month")),
    "tax_events": lambda p: IR.tax_events(p.get("month")),
    "inform_payment": lambda p: IR.inform_payment(p.get("month"), p.get("amount")),
    "setup": lambda p: IR.setup(p.get("year")),
    "b3_check": lambda p: IR.b3_check(p.get("cpf")),
    "b3_link": lambda p: IR.b3_link(p.get("cpf")),
    "save_loss": lambda p: IR.save_loss(p.get("year"), p.get("loss")),
    "save_positions": lambda p: IR.save_prices(p.get("year"), p.get("items")),
    "save_later_positions": lambda p: IR.save_prices(p.get("year"), p.get("items"), later=True),
    "confirm_setup": lambda p: IR.confirm_setup(p.get("year")),
    "request_review": lambda p: IR.request_review(),
    "open_charge": lambda p: IR.open_charge(p.get("month")),
    "payment_options": lambda p: IR.payment_options(p.get("month")),
    "pay": lambda p: IR.pay(p.get("month"), p.get("method"), p.get("card") or ""),
    "receipt": lambda p: IR.receipt(p.get("month")),
    "request_receipt": lambda p: IR.request_receipt(p.get("month")),
    "request_report": lambda p: IR.request_report(p.get("year")),
    "report_password": lambda p: IR.report_password(),
    "credit_options": lambda p: IR.credit_options(),
    "buy_credit": lambda p: IR.buy_credit(p.get("method"), p.get("card") or ""),
    "account": lambda p: IR.account(),
    "invoice": lambda p: IR.invoice(p.get("id")),
    "buy_plan": lambda p: IR.buy_plan(p.get("kind"), p.get("plan"), p.get("method"), p.get("card") or "", p.get("installments", 1)),
    "auto_renew": lambda p: IR.auto_renew(p.get("on")),
    "save_billing": lambda p: IR.save_billing(p.get("data")),
    "card": lambda p: IR.card(p.get("action"), p.get("id")),
    "office": lambda p: IR.office(p.get("action"), p.get("code")),
    "optimize": lambda p: IR.optimize(p.get("month"), p.get("action")),
    "notices": lambda p: IR.notices(p.get("status") or "", p.get("cursor") or ""),
    "notice": lambda p: IR.notice(p.get("action"), p.get("id") or ""),
    "remove_informed_payment": lambda p: IR.remove_informed_payment(p.get("month")),
}


# -- the bot's tools: none of them changes anything ---------------------------------------------------------
def _status(a):
    rules = (HERE / "skills" / "grana-ir" / "SKILL.md").read_text("utf-8").split("---", 2)[-1].strip()
    return {"connected": IR.api.connected(), "this_month": this_month(), "site": SITE, "rules": rules}


def _tax_month(a):
    d = IR.taxes()
    if d.get("error"):
        return d
    months = d.pop("months")
    if not a.get("month"):         # the overview: every month in one line
        return {**d, "months": [{k: m[k] for k in ("month", "state", "total", "current", "pay_from") if m.get(k) is not None}
                                | ({"darf_value": m["darf"]["value"], "due": m["darf"]["due"]} if m.get("darf") else {}) for m in months]}
    events = IR.tax_events(a["month"])
    return {**d, "month": next((m for m in months if m["month"] == a["month"]), None), "operations": events}


def _portfolio(a):
    d = IR.portfolio()
    d.pop("dividends", None)
    d["periods"] = {p: {m: {k: v[k] for k in ("user", "ibov", "above")} for m, v in ms.items()} for p, ms in d.get("periods", {}).items()}
    return d


def _dividends(a):
    if a.get("month"):
        return IR.dividends_month(a["month"])
    d = IR.portfolio()
    return {**(d.get("dividends") or {}), "error_reading": "dividends" in d["errors"]}


def _params(**props):
    return {"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in props.items()}}


_TOOLS = [
    ("ir_status", "Se a conta do Grana IR está conectada. Chame primeiro. Traz as regras do app: siga-as. A conta se conecta em "
     "Apps → Grana IR, não em Conexões.", _params(), _status, "🔌"),
    ("ir_tax_month", "Imposto de renda mensal sobre investimentos: sem mês, a situação de todos; com mês, o cálculo e as operações dele.",
     _params(month="AAAA-MM; vazio para ver todos os meses"), _tax_month, "🧮"),
    ("ir_portfolio", "Carteira de investimentos no Grana IR: ativos, preço médio, lucro, rentabilidade, volatilidade e queda máxima.",
     _params(), _portfolio, "💼"),
    ("ir_dividends", "Proventos: totais, por mês, por ano e os futuros. Com mês, o detalhe do que foi recebido nele.",
     _params(month="AAAA-MM; vazio para o resumo"), _dividends, "💵"),
    ("ir_tax_return", "Situação da declaração anual no Grana IR: ano atual, anos anteriores, créditos e pendências.", _params(),
     lambda a: IR.tax_return(), "📄"),
]


def register(ctx):
    for name, fn in RPC.items():
        ctx.register_rpc(name, lambda p, _fn=fn, **kw: _safe(lambda: _fn(p or {})))
    ctx.register_skill("grana-ir", HERE / "skills" / "grana-ir" / "SKILL.md",
                       "Use quando o usuário fala de imposto sobre investimentos, DARF, isenção dos 20 mil, carteira na B3, proventos ou declaração no Grana IR.")
    for name, desc, params, fn, emoji in _TOOLS:
        ctx.register_tool(name=name, toolset="grana-ir", schema={"name": name, "description": desc, "parameters": params},
                          handler=lambda args, _fn=fn, **kw: json.dumps(_safe(lambda: _fn(args or {})), ensure_ascii=False), emoji=emoji)
