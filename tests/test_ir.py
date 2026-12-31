"""No network: the app against a fake Grana IR. python3 tests/test_ir.py"""
import json
import os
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
ASKED = []


def post(route, body, timeout=60):
    """Grana Bot's side, reduced: it has the token and gives back only the answer."""
    ASKED.append((route, body))
    if ROUTER["down"]:
        raise OSError("fora do ar")
    if "estado" in body:
        return 200, {"conectada": bool(S.token)}
    if not S.token:
        return 409, {"code": "not_connected"}
    data = json.dumps(body["corpo"]).encode() if "corpo" in body else None
    req = urllib.request.Request(URL + body["rota"], data=data, method=body["metodo"], headers={"Authorization": f"Bearer {S.token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return 200, {"http": r.status, "dados": json.loads(r.read() or b"{}")}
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
for route in (("POST", "/income-tax/charge"), ("POST", "/income-tax/charge/request"), ("POST", "/tax-return/report"), ("GET", "/darf-receipt/request/1")):
    n = len(S.calls)
    try:
        api.call(*route)
        code = ""
    except P.IrError as x:
        code = x.code
    ok(f"bloqueado no código: {route[1]}", code == "not_allowed" and len(S.calls) == n)

print("5) ferramentas do bot")
ok("nenhuma grava", not {k for k in TOOLS if "inform" in k or "pay" in k})
ok("situação traz as regras", TOOLS["ir_status"]()["connected"] and "DARF" in TOOLS["ir_status"]()["rules"])
ok("resumo dos meses", len(TOOLS["ir_tax_month"]()["months"]) == 7)
ok("um mês, com operações", len(TOOLS["ir_tax_month"](month=back(1))["operations"]["lines"]) == 3)
ok("carteira sem os pontos do gráfico", "history" not in json.dumps(TOOLS["ir_portfolio"]()))
ok("proventos e declaração", TOOLS["ir_dividends"]()["year"] == 900 and TOOLS["ir_tax_return"]()["credits"] == 1)

print("etapa 1) B3 e configuração da carteira")
CPF = "123.456.789-09"
err = lambda r: r.get("error", {}).get("code")
n = len(S.calls)
ok("CPF torto nem sai", all(err(RPC["b3_check"]({"cpf": c})) == "cpf" for c in (None, "", "123", "11111111111", "12345678900")) and len(S.calls) == n)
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

print("6) acesso")
ROUTER["down"] = True
ok("Grana Bot fora do ar não vira conta desconectada", RPC["taxes"]()["error"]["code"] == "unreachable" and TOOLS["ir_status"]()["error"]["code"] == "unreachable")
ROUTER["down"] = False
ok("todo pedido leva só app, rota e corpo", all(r == "apps_oauth" and set(b) <= {"app", "metodo", "rota", "corpo", "estado"} and b["app"] == manifest["id"] for r, b in ASKED))
S.token = ""
ok("acesso cancelado: a página pede para conectar", RPC["portfolio"]()["connected"] is False)
ok("nada da conta fica no disco", not [p for p in Path(HOME).rglob("*") if p.is_file()])
print(f"TUDO OK ({N})")
