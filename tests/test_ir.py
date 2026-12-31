"""No network: the app against a fake Grana IR. python3 tests/test_ir.py"""
import base64
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix="grana-ir-")
os.environ["HERMES_HOME"] = HOME
import fake  # noqa: E402
S = fake.State()
URL = fake.serve(S)
import load  # noqa: E402
P = load.plugin()
ASKED, SAID = [], []
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "grana_app", "oauth.json"), encoding="utf-8") as _f:
    _o = json.load(_f)
ROUTES = [("GET", r) for r in _o["read"]] + [tuple(x) for x in _o["free"]] + [(c["method"], c["path"]) for c in _o["confirm"]]


def post(route, body, timeout=60):
    """Grana Bot's side, reduced: it has the token and gives back only the answer."""
    if route == "conversa":
        if ROUTER.get("mute"):
            return 500, {}
        SAID.append(body)
        return 200, {"id": "c1", "notified": "sent"}
    ASKED.append((route, body))
    if ROUTER["down"]:
        raise OSError("fora do ar")
    if "estado" in body:
        return 200, {"conectada": bool(S.token)}
    if not S.token:
        return 409, {"code": "not_connected"}
    if not any(m == body["metodo"] and re.fullmatch(r, body["rota"]) for m, r in ROUTES):
        return 403, {"code": "not_allowed"}
    data = json.dumps(body["corpo"]).encode() if "corpo" in body else None
    req = urllib.request.Request(URL + body["rota"], data=data, method=body["metodo"], headers={"Authorization": f"Bearer {S.token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            if r.headers.get_content_type() == "application/pdf":
                return 200, {"http": r.status, "dados": {"arquivo": base64.b64encode(raw).decode(), "tipo": "application/pdf"}}
            return 200, {"http": r.status, "dados": json.loads(raw or b"{}")}
    except urllib.error.HTTPError as e:
        return 200, {"http": e.code, "dados": json.loads(e.read() or b"{}")}


ROUTER = {"down": False}
P.ir_api.grana_kit.post = post
N = 0


def ok(what, cond, got=""):
    global N
    N += 1
    if not cond:
        sys.exit(f"FALHOU: {what} {got}")
    print("ok", what)


RPC, TOOLS = {}, {}


class Ctx:
    def register_rpc(self, name, fn): RPC[name] = lambda p=None: fn(p, session_id=None)
    def register_skill(self, name, path, desc): ok("skill existe", Path(path).is_file())
    def register_tool(self, name, handler, **k): TOOLS[name] = lambda **a: json.loads(handler(a))


P.register(Ctx())
api, back = P.IR.api, fake.back
manifest = json.loads(Path(load.ROOT, "grana_app/app.json").read_text())
ok("tudo o que o manifesto declara existe", {x["name"] if isinstance(x, dict) else x for x in manifest["services"] + manifest["actions"]} <= set(RPC))
ok("ferramentas iguais às do plugin.yaml", all(f"- {t}\n" in Path(load.ROOT, "plugin.yaml").read_text() for t in TOOLS))

print("1) conta")
ok("sem conta, a página recebe o aviso", RPC["taxes"]()["connected"] is False and not S.calls)
ok("o bot também", TOOLS["ir_status"]()["connected"] is False and TOOLS["ir_tax_month"]()["connected"] is False)
ok("o app não tem tela de conta nem pede senha", not [n for n in RPC if n.startswith("grana.")])
S.token = "acesso-de-teste"

print("2) imposto")
t = RPC["taxes"]()
by = {m["month"]: m for m in t["months"]}
want = {6: "blocked", 5: "exempt", 4: "accumulates", 3: "paid", 2: "pending", 1: "to_pay", 0: "open"}
ok("situação de cada mês", {k: by[back(k)]["state"] for k in want} == want, {k: by[back(k)]["state"] for k in want})
ok("CPF não sai do plugin", "11122233344" not in json.dumps(t))
ok("isenção: passou, isento e previsão", [by[back(i)]["exemption"] for i in (1, 5, 0)] == ["over", "exempt", "likely"])
S.down.add("/invoice/list")
u = {m["month"]: m["state"] for m in RPC["taxes"]()["months"]}
ok("fatura não conferida não vira 'a pagar' nem 'pago'", u[back(3)] == u[back(2)] == "unknown" and u[back(1)] == "to_pay")
S.down.clear()
S.down.add("/bff/income-tax/monthly")
ok("erro de leitura não vira lista vazia calada", RPC["taxes"]().get("error", {}).get("code") == "unreachable")
S.down.clear()
e = RPC["tax_events"]({"month": back(1)})
ok("somas do mês", (e["taxable"], e["exempt"]["swing"]) == ({"total": 417.0, "swing": 497.0, "day": 0, "fii": -80.0}, 1200.0), e)
line = {x["symbol"]: x for x in e["lines"]}
ok("taxas e líquido", (line["PETR4"]["fees"], line["PETR4"]["net"]) == (3.0, 2997.0), line["PETR4"])
ok("lucro isento sem imposto; prejuízo a compensar", line["VALE3"]["tax"] == 0 and line["XPML11"]["situation"] == "loss")
cur = {x["symbol"]: x for x in RPC["tax_events"]({"month": back(0)})["lines"]}
ok("mês aberto prevê isenção só da ação", cur["ITUB4"]["predicted"] and cur["BOVA11"]["situation"] == "taxable")
n = len(S.calls)
ok("mês inventado é recusado sem sair", RPC["tax_events"]({"month": "2026-13/../x"})["error"]["code"] == "month" and len(S.calls) == n)

print("3) carteira e proventos")
c = RPC["portfolio"]()
m = c["periods"]["max"]["performance"]
ok("histórico reduzido, com as pontas", len(m["history"]) == 160 and m["history"][-1][0] == fake.NOW.date().isoformat())
ok("parte dos investidores abaixo", abs(m["above"] - 329 / 340) < 1e-9, m["above"])
ok("maior posição primeiro; em revisão sem preço", c["positions"][0]["ticker"] == "BOVA11" and next(p for p in c["positions"] if p["review"])["average"] is None)
ok("cabe na tela", len(json.dumps(c)) < 400_000)
ok("proventos", c["dividends"]["ever"] == sum(50 + i * 5 for i in range(20)) and c["dividends"]["years"][0]["first"])
S.down.add("/v2/portfolio")
c = RPC["portfolio"]()
ok("uma leitura falha, as outras aparecem", c["errors"] == ["metrics"] and len(c["positions"]) == 5)
S.down.clear()
ok("mês de proventos", RPC["provisions_month"]({"month": back(1)})["items"][0]["ticker"] == "PETR4")
r = RPC["tax_return"]()
ok("declaração", r["pending"] == {"setup": False, "review": True} and r["current"]["prefilled"] and r["previous"][0]["status"] == "unlocked")

print("4) as duas gravações")
ok("informar outro valor", RPC["inform_payment"]({"month": back(1), "amount": 300}) == {"ok": True})
i = {m["month"]: m for m in RPC["taxes"]()["months"]}[back(1)]
ok("aparece como informado, menor", i["state"] == "informed" and i["informed"]["divergence"] == "lower")
ok("a recusa traz a explicação do Grana IR", "já foi pago" in RPC["inform_payment"]({"month": back(1)})["error"]["message"])
ok("desfazer", RPC["remove_informed_payment"]({"month": back(1)}) == {"ok": True})
ok("valor torto nem sai", all(RPC["inform_payment"]({"month": back(1), "amount": a})["error"]["code"] == "amount" for a in (-1, 0, True, "10", float("nan"))))
S.down.add("/income-tax/charge/informed-payment")
n = len(S.calls)
ok("sem resposta: diz que não sabe e não repete", RPC["inform_payment"]({"month": back(1)})["error"]["code"] == "unsure" and len(S.calls) == n + 1)
S.down.clear()
for route in (("POST", "/tax-return/pre-filled"), ("DELETE", "/tax-return/pre-filled"), ("GET", "/darf-receipt/request/1"), ("POST", "/payment-info/add-credit-card"),
              ("POST", "/subscriptions/conciliation-consent"), ("DELETE", "/notifications")):
    n = len(S.calls)
    try:
        api.call(*route)
        code = ""
    except P.IrError as x:
        code = x.code
    ok(f"fora do oauth.json: {route[1]}", code == "not_allowed" and len(S.calls) == n)

print("4b) pagar, com cobrança inventada")
posts = lambda: [c[1] for c in S.calls if c[0] == "POST" and c[1].startswith("/income-tax/charge")]
n = len(posts())
ok("forma não liberada nem sai", all(RPC["pay"]({"month": back(1), "method": k})["error"]["code"] == c for k, c in (("bank-slip", "method"), ("x", "method"), ("", "method"), (None, "missing"))) and len(posts()) == n)
ok("cartão que não é da pessoa nem sai", all(RPC["pay"]({"month": back(1), "method": "credit-card", "card": k})["error"]["code"] == "card" for k in ("", "e" * 24)) and len(posts()) == n)
o = RPC["payment_options"]({"month": back(1)})
ok("formas com o valor de cada uma, e do cartão só marca e final", o["methods"] == ["pix", "credit-card"] and (o["value"], o["card_value"]) == (480, 494.4) and o["cards"] == [{"id": fake.CARD, "brand": "Visa", "last": "4242"}] and "20000-000" not in json.dumps(o), o)
ok("mês pago não gera outra", RPC["pay"]({"month": back(3), "method": "pix"}).get("error", {}).get("code") == "settled" and len(posts()) == n)
ok("cobrança já aberta é reaberta, não criada", RPC["pay"]({"month": back(2), "method": "pix"})["code"].startswith("0002") and len(posts()) == n)
name, S.info["fullName"] = S.info["fullName"], ""
ok("sem dados de cobrança: explica e não cria", RPC["pay"]({"month": back(1), "method": "pix"})["error"]["code"] == "payment_info" and len(posts()) == n)
S.info["fullName"] = name
S.down.add("/income-tax/charge")
ok("sem resposta: não sabe e não repete", RPC["pay"]({"month": back(1), "method": "pix"})["error"]["code"] == "unsure" and len(posts()) == n + 1)
S.down.clear()
c1 = S.months[back(1)]["charge"]
c1["canChargeAutomatically"] = False
ok("fora do automático: vira pedido de análise", RPC["pay"]({"month": back(1), "method": "pix"}).get("requested") and posts()[-1].endswith("/request"))
c1.update(canChargeAutomatically=True, status="pending")
ok("gerar só diz que foi", RPC["pay"]({"month": back(1), "method": "pix"}) == {"ok": True} and posts()[-1] == "/income-tax/charge")
p = RPC["open_charge"]({"month": back(1)})
ok("o valor é o da fatura, com multa", (p["value"], p["code"], p["method"]) == (489.5, "00020126PIXDETESTE", "pix"), p)
ok("nenhum dado de cobrança vai para a página", "20000-000" not in json.dumps(p) and "Ana Teste" not in json.dumps(p))

c3 = S.months[back(3)]["charge"]
ok("comprovante ainda não saiu: diz e não baixa", RPC["receipt"]({"month": back(3)})["error"]["code"] == "no_receipt")
ok("pedir o comprovante", RPC["request_receipt"]({"month": back(3)}) == {"ok": True} and S.receipt_asked == [fake.PAID] and c3["darfReceiptPending"] is True)
c3["hasReceiptFile"] = True
r = RPC["receipt"]({"month": back(3)})
ok("comprovante em PDF", base64.b64decode(r["data"]) == fake.PDF and r["name"] == f"comprovante-darf-{back(3)}.pdf")
ok("mês sem cobrança não tem comprovante", RPC["receipt"]({"month": back(5)})["error"]["code"] == "no_charge")

print("4c) otimizador e avisos")
o = {m["month"]: m for m in RPC["taxes"]()["months"]}[back(0)]["optimization"]
ok("sugestão do mês", (o["status"], o["target"], o["sell"][0]["symbol"]) == ("ready", 20, "MGLU3"), o)
ok("começar", RPC["optimize"]({"month": back(0), "action": "start"}) == {"ok": True} and RPC["optimize"]({"month": back(0), "action": "x"})["error"]["code"] == "action")
a = RPC["notices"]()
b = RPC["notices"]({"cursor": a["next"]})
ok("avisos em duas partes", (len(a["items"]), len(b["items"]), a["unread"], b["next"]) == (20, 5, 3, None))
i = a["items"][0]["id"]
ok("ler e apagar um", RPC["notice"]({"action": "read", "id": i}) == {"ok": True} and RPC["notices"]()["unread"] == 2 and RPC["notice"]({"action": "delete", "id": i}) == {"ok": True} and len(S.notes) == 24)
ok("id torto não sai", RPC["notice"]({"action": "delete", "id": "../x"})["error"]["code"] == "notice" and len(S.notes) == 24)
ok("ler todos", RPC["notice"]({"action": "read_all"}) == {"ok": True} and RPC["notices"]({"status": "unread"})["items"] == [])

print("4d) relatório da declaração e crédito")
Y, err0 = fake.NOW.year, lambda r: r.get("error", {}).get("code")
sent = lambda: [c for c in S.calls if c[0] == "POST" and c[1].startswith("/tax-return/")]
ok("com pendência: explica e não pede", err0(RPC["request_report"]({"year": Y})) == "pending" and not sent())
S.reconciled, S.credits = True, 0
ok("sem crédito: explica e não pede", err0(RPC["request_report"]({"year": Y})) == "credit" and not sent())
ok("ano fora da lista ou torto não sai", [err0(RPC["request_report"]({"year": y})) for y in (Y - 9, "x")][0] == "year" and not sent())
ok("ano já liberado não precisa de crédito", RPC["request_report"]({"year": Y - 1}) == {"ok": True} and sent()[-1][2] == {"reportSubmissionYear": Y - 1})
S.credits = 1
ok("com crédito, pede uma vez", RPC["request_report"]({"year": Y}) == {"ok": True} and len(sent()) == 2 and S.credits == 0)
r = RPC["tax_return"]()
ok("a lista diz o que já foi pedido", r["current"]["asked"] and r["current"]["free"] and r["previous"][0]["asked"])
ok("senha só quando a página pede", RPC["report_password"]() == {"password": "aB3xYz"} and "aB3xYz" not in json.dumps(TOOLS["ir_tax_return"]()))
n = len(sent())
ok("plano que não vende avulso", err0(RPC["buy_credit"]({"method": "pix"})) == "not_for_sale" and len(sent()) == n)
S.buyable = True
o = RPC["credit_options"]()
ok("preço e cartões, sem dado pessoal", (o["price"], o["open"], o["cards"][0]["last"]) == (99.9, None, "4242") and not re.search("exemplo.com|Ana Teste|20000", json.dumps(o)), o)
ok("cartão de outra pessoa e boleto não saem", [err0(RPC["buy_credit"](p)) for p in ({"method": "credit-card", "card": "e" * 24}, {"method": "bank-slip"})] == ["card", "method"] and len(sent()) == n)
ok("Pix do crédito", RPC["buy_credit"]({"method": "pix"}) == {"ok": True} and len(sent()) == n + 1 and RPC["credit_options"]()["open"]["code"].startswith("0002"))
ok("com um Pix aberto, nem o cartão cria outra cobrança", RPC["buy_credit"]({"method": "credit-card", "card": fake.CARD})["method"] == "pix" and len(sent()) == n + 1)
S.reconciled, S.credits, S.reports, S.credit_invoice, S.buyable = False, 1, [], None, False

print("4e) conta: plano, cobrança e contador")
wrote = lambda: [c for c in S.calls if c[0] != "GET" and re.match("/subscriptions|/unsub|/resub|/payment-info|/api/external", c[1])]
a = RPC["account"]()
ok("plano, ofertas e cartões", (a["plan"]["name"], a["plan"]["until"], a["offers"]["renew"][0]["price"], a["offers"]["upgrade"][0]["price"], a["cards"][0]["last"], a["offices"]) == ("Grana IR", "2027-06-11", 179.9, 250.0, "4242", []), a)
buy = lambda **k: RPC["buy_plan"]({"kind": "upgrade", "plan": "mais-anual", "method": "pix", **k})
n = len(wrote())
ok("oferta, forma, cartão e parcela que não valem nem saem", [err0(buy(**k)) for k in ({"plan": "x"}, {"kind": "subscribe"}, {"method": "bank-slip"}, {"method": "credit-card", "card": "e" * 24}, {"installments": 2}, {"method": "credit-card", "card": fake.CARD, "installments": 13}, {"installments": True})]
   == ["offer", "offer", "method", "card", "installments", "installments", "installments"] and len(wrote()) == n)
ok("upgrade no Pix", buy() == {"ok": True} and tuple(wrote()[-1][1:3]) == ("/subscriptions/upgrade", {"planId": "mais-anual", "installments": 1}), wrote()[-1])
ok("renovar no cartão, em 3 vezes", buy(kind="renew", plan="ir-anual", method="credit-card", card=fake.CARD, installments=3) == {"ok": True} and wrote()[-1][2] == {"installments": 3, "creditCardId": fake.CARD})
S.source = "APPLE"
n = len(wrote())
ok("assinatura de loja: nada é vendido nem cancelado aqui", RPC["account"]()["offers"] == {} and err0(buy()) == "offer" and err0(RPC["auto_renew"]({"on": False})) == "managed" and len(wrote()) == n)
S.source, S.paid = "INTERNAL", False
ok("sem assinatura: os planos à venda", [p["id"] for p in RPC["account"]()["offers"]["subscribe"]] == ["ir-anual", "mais-anual", "ir-mensal"])
S.paid = True
ok("cancelar uma vez; pedir de novo não envia", RPC["auto_renew"]({"on": False}) == {"ok": True} and RPC["auto_renew"]({"on": False}) == {"ok": True} and len(wrote()) == n + 1 and S.auto is False)
B = {"name": "Ana  Teste", "zip": "20000-001", "street": "Rua A", "number": "10", "extra": "", "district": "Centro", "city": "Rio", "state": "RJ"}
n = len(wrote())
ok("cobrança torta não sai", [err0(RPC["save_billing"]({"data": {**B, **k}})) for k in ({"zip": "123"}, {"street": " "}, {"city": "<b>"}, {"name": "a" * 81})] == ["zip", "empty", "text", "text"] and len(wrote()) == n)
ok("cobrança salva, sem complemento vazio", RPC["save_billing"]({"data": B}) == {"ok": True} and wrote()[-1][2]["address"] == {"zipCode": "20000001", "street": "Rua A", "number": "10", "district": "Centro", "city": "Rio", "state": "RJ"})
ok("cartão preferido", RPC["card"]({"action": "prefer", "id": fake.CARD}) == {"ok": True} and RPC["account"]()["cards"][0]["best"] and err0(RPC["card"]({"action": "remove", "id": "e" * 24})) == "card")
n = len(wrote())
ok("código de escritório errado não vincula", [err0(RPC["office"]({"action": "link", "code": c})) for c in ("zz", "", "ABC99999")] == ["code"] * 3 and len(wrote()) == n)
ok("vincular e parar", RPC["office"]({"action": "link", "code": "abc12345"}) == {"ok": True} and RPC["account"]()["offices"][0]["name"] == "Escritório Teste" and RPC["office"]({"action": "unlink", "code": "ABC12345"}) == {"ok": True} and S.offices == [])
ok("nome, e-mail e endereço não chegam ao bot", not re.search("Ana Teste|exemplo.com|Rua A", json.dumps([TOOLS[t]() for t in TOOLS])))

print("5) ferramentas do bot")
ok("nenhuma grava nem paga", set(TOOLS) == {"ir_status", "ir_tax_month", "ir_portfolio", "ir_dividends", "ir_tax_return"})
ok("situação traz as regras", TOOLS["ir_status"]()["connected"] and "DARF" in TOOLS["ir_status"]()["rules"])
ok("resumo dos meses", len(TOOLS["ir_tax_month"]()["months"]) == 7)
ok("um mês, com operações", len(TOOLS["ir_tax_month"](month=back(1))["operations"]["lines"]) == 3)
ok("carteira sem os pontos do gráfico", "history" not in json.dumps(TOOLS["ir_portfolio"]()))
ok("proventos e declaração", TOOLS["ir_dividends"]()["year"] == 900 and TOOLS["ir_tax_return"]()["credits"] == 1)

print("etapa 1) B3 e configuração da carteira")
CPF = "123.456.789-09"
err = lambda r: r.get("error", {}).get("code")
n = len(S.calls)
ok("CPF torto nem sai", all(err(RPC["b3_check"]({"cpf": c})) == "cpf" for c in ("", "123", "11111111111", "12345678900")) and err(RPC["b3_check"]({"cpf": None})) == "missing" and len(S.calls) == n)
c = RPC["b3_check"]({"cpf": CPF})
ok("pode seguir, e o site da B3 está no manifesto", c == {"eligible": True} and manifest["links"]["b3"].startswith("https://b3investidor.b2clogin.com/"))
S.b3["eligible"] = False
ok("autorização antiga: não segue pela web", RPC["b3_check"]({"cpf": CPF})["eligible"] is False)
n = len(S.calls)
ok("ainda não autorizou: nada é iniciado", RPC["b3_link"]({"cpf": CPF}) == {"authorized": False} and not [x for x in S.calls[n:] if "trigger" in x[1]])
S.b3["status"] = "authorized"
ok("autorizou: pede para importar, só com os números do CPF", RPC["b3_link"]({"cpf": CPF}) == {"ok": True} and S.calls[-1][2] == {"cpf": "12345678909"})
S.onboarding["status"] = "completed"

v = RPC["setup"]()
ok("anos em ordem, sem ano escolhido", [y["year"] for y in v["years"]] == [2022, 2023] and "setup" not in v and v["locked"] is False)
v = RPC["setup"]({"year": 2022})["setup"]
ok("posições, sugestão e impacto do ano", v["positions"][0]["hint"] == 21.5 and v["later"][0]["date"] == "2024-03-09" and len(v["impacts"]) == 1)
ok("prejuízo nunca informado não vira zero", v["loss"] == {"swing": None, "day": None, "fii": None})
S.down.add("/bff/income-tax/portfolio-cutoff-history?year=2022")
ok("sem ler os impactos: não diz que não há", RPC["setup"]({"year": 2022})["setup"]["impacts"] is None)
S.down.clear()
ok("confirmar incompleto: vale a explicação do Grana IR", "precisam estar preenchidos" in RPC["confirm_setup"]({"year": 2022})["error"]["message"])
n = len(S.calls)
ok("valor torto nem sai", all(err(r) for r in (RPC["save_loss"]({"year": 2022, "loss": {"swing": 1, "day": 0}}), RPC["save_loss"]({"year": 2022, "loss": {"swing": -1, "day": 0, "fii": 0}}),
   RPC["save_positions"]({"year": 2022, "items": []}), RPC["save_positions"]({"year": 2022, "items": [{"id": "petr4", "price": 0}]}), RPC["save_loss"]({"year": "x", "loss": {"swing": 0, "day": 0, "fii": 0}}))) and len(S.calls) == n)
ok("prejuízo zero é resposta", RPC["save_loss"]({"year": 2022, "loss": {"swing": 100.5, "day": 0, "fii": 0}}) == {"ok": True} and S.calls[-1][2] == {"reference_year": 2022, "loss": {"swing_trade_loss": 100.5, "day_trade_loss": 0, "reit_loss": 0}})
ok("salva os preços", RPC["save_positions"]({"year": 2022, "items": [{"id": "petr4", "broker": "b1", "price": 20.0}, {"id": "xpml11", "broker": None, "price": 98.7}]}) == {"ok": True} and [p["price"] for p in S.opening] == [20.0, 98.7])
ok("quantidade nunca vai", all(set(p) == {"equity_id", "broker_id", "price"} for p in S.calls[-1][2]["positions"]))
ok("salva as de outra data", RPC["save_later_positions"]({"year": 2022, "items": [{"id": "vale3", "broker": "b1", "date": "2024-03-09", "price": 55}]}) == {"ok": True} and S.later[0]["price"] == 55)
S.down.add("/api/engine/portfolio/selectable-year-initial-setup")
n = len(S.calls)
ok("confirmar sem resposta: não sabe e não repete", err(RPC["confirm_setup"]({"year": 2022})) == "unsure" and len(S.calls) == n + 1)
S.down.clear()
ok("confirma o ano", RPC["confirm_setup"]({"year": 2022}) == {"ok": True})
v = RPC["setup"]({"year": 2023})
ok("confirmado: vale o ano travado, recalculando", v["locked"] and v["setup"]["year"] == 2022 and v["recalculation"] == "in_progress")
ok("revisão sem divergência é recusada", err(RPC["request_review"]()) == "refused")
S.statuses["reconciliationStatus"] = "divergent"
ok("pede revisão", RPC["request_review"]() == {"ok": True} and RPC["setup"]()["review_requested"] is True)
ok("CPF não volta em nada", not any(x in json.dumps([RPC["setup"](), RPC["b3_check"]({"cpf": CPF})]) for x in ("11122233344", "12345678909")))
_p = P.ir_api.grana_kit.post
P.ir_api.grana_kit.post = lambda *a, **k: (202, {"code": "needs_confirmation"})
ok("à espera do toque não parece feito nem incerto", err(RPC["request_review"]()) == "needs_confirmation")
P.ir_api.grana_kit.post = _p
ok("nenhuma ferramenta do bot grava na configuração", not [k for k in TOOLS if any(x in k for x in ("save", "confirm", "link", "review"))])

print("5b) avisos por mensagem")
import runpy  # noqa: E402
FILE = Path(HOME) / "app-data" / manifest["id"] / "alerts.json"


def routine():
    """Runs the script as the machine does; returns the messages of this run."""
    n = len(SAID)
    runpy.run_path(os.path.join(load.ROOT, "alerts.py"), run_name="__main__")
    return [b["texto"] for b in SAID[n:]]


S2 = fake.State()
S2.token, S.months, S.invoices, S.statuses = S.token, S2.months, S2.invoices, S2.statuses
S.months[fake.back(1)]["charge"]["dueDate"] = (fake.NOW + fake.dt.timedelta(days=20)).strftime("%Y-%m-%dT00:00:00.000Z")
S.months[fake.back(2)]["charge"]["dueDate"] = f"{fake.back(1)}-01T00:00:00.000Z"
S.reports.clear()
W0 = lambda: [c for c in S.calls if c[0] != "GET" and c[1] != "/invoice/list"]
w = len(W0())
r = routine()
ok("primeira vez: uma mensagem com os DARFs em aberto", len(r) == 1 and "R$ 480,00, vence em" in r[0] and "R$ 97,11\n" in r[0] and "confirmou" not in r[0] and "B3" not in r[0], r)
ok("sem mudança, silêncio", routine() == [])
ok("o aviso pede o canal da pessoa e leva o app", SAID[-1]["notify"] is True and SAID[-1]["app"] == manifest["id"], SAID[-1])
S.months[fake.back(1)]["charge"]["dueDate"] = (fake.NOW + fake.dt.timedelta(days=2)).strftime("%Y-%m-%dT00:00:00.000Z")
r = routine()
ok("um lembrete perto do vencimento, só um", len(r) == 1 and "480,00" in r[0] and "97,11" not in r[0] and routine() == [], r)
S.down.add("/invoice/list")
ok("não deu para conferir a cobrança: não inventa mudança", routine() == [])
S.down.clear()
S.invoices[fake.OPEN], S.statuses["b3iAuthorized"], ROUTER["mute"] = "paid", False, True
try:
    routine()
    ok("mensagem que não saiu dá erro", False)
except RuntimeError:
    pass
ROUTER["mute"] = False
r = routine()
ok("e sai na próxima: pagamento confirmado e B3 vencida", len(r) == 1 and "confirmou o pagamento" in r[0] and "B3" in r[0], r)
S.down.add("/api/engine/statuses")
routine()
S.down.clear()
ok("B3 vencida não se repete depois de uma falha de leitura", routine() == [])
seen = json.loads(FILE.read_text())
y = next(iter(seen["years"]))
FILE.write_text(json.dumps({**seen, "years": {**seen["years"], y: False}}))
_r = P.ir_app.Ir._report_needs
M = sys.modules["grana_ir_routine"].ir_app.Ir
_m, M._report_needs = M._report_needs, lambda self, d: {int(y): {"ready": True, "free": True, "asked": True}}
r = routine()
ok("relatório pronto", len(r) == 1 and f"declaração {y} está pronto" in r[0] and routine() == [], r)
M._report_needs = _m
ok("a rotina não grava nada no Grana IR", len(W0()) == w)
ok("no disco, só situação: sem valor, CPF nem nome", set(json.loads(FILE.read_text())) == {"b3", "months", "years", "reminded"} and not re.search("480|97.11|Ana|111222", FILE.read_text()))
ok("arquivo privado", FILE.stat().st_mode & 0o77 == 0)

print("6) acesso")
ROUTER["down"] = True
ok("Grana Bot fora do ar não vira conta desconectada", RPC["taxes"]()["error"]["code"] == "unreachable" and TOOLS["ir_status"]()["error"]["code"] == "unreachable")
ROUTER["down"] = False
ok("todo pedido leva só app, rota e corpo", all(r == "apps_oauth" and set(b) <= {"app", "metodo", "rota", "corpo", "estado"} and b["app"] == manifest["id"] for r, b in ASKED))
S.token = ""
ok("acesso cancelado: a página pede para conectar", RPC["portfolio"]()["connected"] is False)
ok("desconectada: a rotina cala e esquece", routine() == [] and not FILE.exists())
ok("nada da conta fica no disco", not [p for p in Path(HOME).rglob("*") if p.is_file()])
print(f"TUDO OK ({N})")
