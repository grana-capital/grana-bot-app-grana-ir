"""Grana IR app: the bot's tools, which only read, and RPC, which Grana Bot calls for the pages and the account."""
import json
import logging
import os
from pathlib import Path

import grana_kit
from .ir_api import API, Api, IrError, SessionExpired
from .ir_app import Ir, this_month

logger = logging.getLogger(__name__)
HERE = Path(__file__).parent
APP = grana_kit.app(__file__)
IR = Ir(Api(APP.data, os.environ.get("GRANA_IR_API", API)))
SITE = "https://web.grana.capital"


def _safe(fn):
    """IrError becomes an answer that says what to do."""
    try:
        return fn()
    except SessionExpired as e:
        return {"connected": False, "error": e.view()}
    except IrError as e:
        logger.info("grana_ir_error %s", e.code)
        return {"error": e.view()}


# -- account: Grana Bot draws the fields and sends them straight here; the chat never sees them ------------
def _account(p: dict) -> dict:
    if s := IR.api.session():
        return {"connected": True, "text": f"Conectada{' como ' + s['n'] if s.get('n') else ''}. Para tirar o acesso, desconecte aqui."}
    return {"connected": False, "text": "Use o e-mail e a senha do Grana IR. A senha serve só para entrar e não fica guardada.",
            "fields": [{"key": "email", "label": "E-mail", "type": "email", "example": "nome@exemplo.com"},
                       {"key": "password", "label": "Senha do Grana IR", "type": "password", "max": 200}],
            "button": "Entrar"}


def _connect(p: dict) -> dict:
    f = p.get("fields") if isinstance(p.get("fields"), dict) else {}
    try:
        if not IR.api.session():
            IR.api.enter(str(f.get("email") or ""), str(f.get("password") or ""))
    except IrError as e:
        logger.info("grana_ir_login_refused %s", e.code)
        return {"error": e.message, **({"field": e.code} if e.code in ("email", "password") else {})}
    return {"ok": True}


def _disconnect(p: dict) -> dict:
    IR.api.forget()
    return {"ok": True}


def _open(fn):
    """A page being opened: renew the access when it is old, then read."""
    def run(p):
        IR.api.renew()
        return fn()
    return run


RPC = {
    "portfolio": _open(IR.portfolio),
    "taxes": _open(IR.taxes),
    "tax_return": _open(IR.tax_return),
    "provisions_month": lambda p: IR.dividends_month(p.get("month")),
    "tax_events": lambda p: IR.tax_events(p.get("month")),
    "inform_payment": lambda p: IR.inform_payment(p.get("month"), p.get("amount")),
    "remove_informed_payment": lambda p: IR.remove_informed_payment(p.get("month")),
    "grana.account": _account,
    "grana.account_connect": _connect,
    "grana.account_disconnect": _disconnect,
}


# -- the bot's tools: none of them changes anything ---------------------------------------------------------
def _status(a):
    rules = (HERE / "skills" / "grana-ir" / "SKILL.md").read_text("utf-8").split("---", 2)[-1].strip()
    return {"connected": bool(IR.api.session()), "this_month": this_month(), "site": SITE, "rules": rules}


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
