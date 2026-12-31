"""Daily routine: tells the person what changed in Grana IR. It only reads, and says each thing once.
What was seen is saved after the message goes out: if sending fails, the next run tries again."""
import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import grana_kit

HERE = Path(__file__).resolve().parent
FILE = grana_kit.app(__file__).data / "alerts.json"
UNPAID = ("to_pay", "pending", "expired", "canceled")
NAMES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
SOON = 3      # days before the due date for the only reminder


def plugin():
    """This folder as a package, as Hermes loads it: a routine runs outside the plugin."""
    name = "grana_ir_routine"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / "__init__.py", submodule_search_locations=[str(HERE)])
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


def reais(v) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "x").replace(".", ",").replace("x", ".")


def label(month: str) -> str:
    return f"{NAMES[int(month[5:7]) - 1]} de {month[:4]}"


def look(ir, old: dict, today: dt.date) -> tuple[dict, list[str]]:
    """(what was seen, texts). A read that failed keeps what was known, so it never looks like a change."""
    P = plugin()
    new = {"b3": old.get("b3"), "months": dict(old.get("months") or {}), "years": dict(old.get("years") or {}), "reminded": list(old.get("reminded") or [])}
    texts = []

    try:
        expired = P.ir_app.obj(ir.api.call("GET", "/api/engine/statuses")).get("b3iAuthorized") is False
        if expired and not old.get("b3"):
            texts.append("A permissão da B3 no Grana IR venceu, e a sua carteira parou de atualizar. Para renovar, abra Apps → Grana IR → Vincular a B3.")
        new["b3"] = expired
    except P.NotConnected:
        raise
    except P.IrError:
        pass

    taxes = ir.taxes()
    to_pay, paid = [], []
    for m in taxes.get("months") or [] if not taxes.get("error") else []:
        key, state, darf = m["month"], m["state"], m.get("darf") or {}
        before = new["months"].get(key)
        if state == "unknown":
            continue
        new["months"][key] = state
        if state == "paid" and before in UNPAID:
            paid.append(label(key))
        if state not in UNPAID or darf.get("accumulated_in"):
            continue
        due = dt.date.fromisoformat(darf["due"]) if darf.get("due") else None
        left = (due - today).days if due else None
        near = left is not None and 0 <= left <= SOON and key not in new["reminded"]
        if before not in UNPAID or near:
            when = "" if left is None or left < 0 else ", vence hoje" if left == 0 else f", vence em {due:%d/%m}"
            to_pay.append(f"• {label(key)}: {reais(darf.get('value') or m.get('total') or 0)}{when}")
        if near:
            new["reminded"].append(key)
    if to_pay:
        texts.append("Você tem DARF para pagar no Grana IR:\n" + "\n".join(to_pay) + "\n\nPara pagar, ou informar que já pagou, abra Apps → Grana IR → IR Mensal.")
    if paid:
        texts.append("O Grana IR confirmou o pagamento do DARF de " + ", ".join(paid) + ".")

    back = ir.tax_return()
    for y in [back.get("current") or {}, *(back.get("previous") or [])] if not back.get("error") else []:
        key, asked = str(y.get("year") or ""), y.get("asked")
        if not key or asked is None:
            continue
        if asked and new["years"].get(key) is False:
            texts.append(f"O relatório da declaração {key} está pronto e foi para o seu e-mail. A senha está em Apps → Grana IR → Declaração.")
        new["years"][key] = asked
    return new, texts


def main() -> None:
    P = plugin()
    try:
        old = json.loads(FILE.read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        old = {}
    try:
        new, texts = look(P.IR, old, dt.datetime.now(P.ir_app.BR).date())
    except P.NotConnected:
        FILE.unlink(missing_ok=True)      # the next account starts from zero
        return
    except P.IrError:
        return
    if texts:
        grana_kit.app(__file__).say("\n\n".join(texts), notify=True)
    if new != old:
        grana_kit.write_private(FILE, json.dumps(new).encode())


if __name__ == "__main__":
    main()
