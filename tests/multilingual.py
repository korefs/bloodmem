"""Synthetic Portuguese and English recall checks, separate from the public corpus."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

BIN = Path(__file__).resolve().parents[1] / "bin/bloodmem"
# The two queries in each group are held out of storage and indexing.
CASES = [
    ("Repasse", "A liquidação do lojista acontece em D+2, descontada a comissão.",
     "Em quantos dias o vendedor recebe o dinheiro?", "When do merchants get paid?"),
    ("Frete", "Despachamos as encomendas no primeiro dia útil após a confirmação do pagamento.",
     "Quanto demora a postagem de um pacote?", "How soon after payment do parcels ship?"),
    ("Anexos", "Fotos acima de 8 MB são recusadas no envio pelo navegador.",
     "Qual é o tamanho máximo permitido para imagens?", "How big can an uploaded photo be?"),
    ("Sessão", "O acesso expira depois de meia hora de inatividade.",
     "Por quanto tempo posso ficar sem mexer antes de ser desconectado?", "How long can a user stay idle before logout?"),
    ("Segunda via", "O cliente encontra as notas fiscais na área de compras anteriores.",
     "Onde baixar o documento fiscal de um pedido antigo?", "Where are invoices for past orders?"),
    ("Reposição", "Enviamos um aviso por e-mail quando um item esgotado volta ao estoque.",
     "Como o comprador fica sabendo que o produto voltou?", "How are customers notified when sold-out goods return?"),
    ("Cancelamento", "O estorno no cartão pode levar até dois ciclos de cobrança.",
     "Quando o valor da devolução aparece na fatura?", "How long can a card refund take?"),
    ("Recovery", "We keep nightly backups of the production database for 21 days.",
     "Por quanto tempo são guardadas as cópias de segurança?", "How far back can we restore the database?"),
    ("Accessibility", "Every screen must support navigation without a mouse.",
     "É obrigatório conseguir usar só o teclado?", "Can we require a pointing device?"),
    ("Fulfilment", "Only destination addresses in Brazil are accepted.",
     "Enviamos para outros países?", "Are international shipping addresses allowed?"),
    ("Support", "The help desk runs from 9 am to 5 pm on weekdays.",
     "Em que horário consigo falar com o atendimento?", "When is live assistance available?"),
    ("Accounting", "Prices are stored as integers in the smallest currency unit.",
     "Como representamos valores monetários no sistema?", "Are item costs saved as decimals or whole numbers?"),
]
UNRELATED = ["Como reservar uma sala de reunião?", "Qual é a temperatura em Lisboa?",
             "When is the next chess tournament?", "Where are the bicycle lanes?"]


def run(db, vectors, verbose, check):
    env = dict(PATH=os.environ["PATH"], HOME=str(db.parent))
    if vectors:
        env.update({k:v for k,v in os.environ.items() if k.startswith("BLOODMEM_EMBEDDING_") or k=="BLOODMEM_MIN_SIMILARITY"})
        if not env.get("BLOODMEM_EMBEDDING_URL"):
            raise SystemExit("Set the embedding endpoint for --vectors")

    def call(tool, **kw):
        p = subprocess.run([BIN,db,tool,"-"],input=json.dumps(kw),text=True,capture_output=True,env=env,timeout=15,check=True)
        return json.loads(p.stdout)

    call("mem_session_start",id="s",project="example")
    for title, body, *_ in CASES:
        call("mem_save",session_id="s",title=title,content=body,type="decision")
    for language, index in [("pt",2),("en",3)]:
        first=top=context=0
        for expected, case in enumerate(CASES,1):
            q=dict(project="example",query=case[index],limit=4)
            rows=call("mem_search",**q) or []
            if vectors and not any("similarity" in r for r in rows):
                raise AssertionError(f"no vector matches for {q}")
            ids=[r["id"] for r in rows]
            visible=call("mem_context",**q)["ids"]
            first += ids[:1]==[expected]
            top += expected in ids
            context += expected in visible
            if verbose:
                print(language,case[0],"top",ids[:2],"context",visible,"best cosine",
                      round(max((r.get("similarity",0) for r in rows),default=0),3))
        print(language, "cases",len(CASES),"first",first,"top4",top,"context",context)
        if check and (first<9 or top<11 or context<9):
            raise SystemExit(f"Below bilingual recall target for {language}")
    extra=sum(bool(call("mem_context",project="example",query=q)["ids"]) for q in UNRELATED)
    print("Unrelated prompts triggering context",extra,"of",len(UNRELATED))
    if extra:
        raise SystemExit("Unexpected context on unrelated prompts")
    if vectors:
        # Backfill a long existing note. Its only useful passage is beyond
        # the old 8,000-byte cutoff and has no words in common with the query.
        original=env.pop("BLOODMEM_EMBEDDING_URL")
        call("mem_session_start",id="manual",project="manual")
        proof="O reembolso de uma compra internacional leva quarenta dias."
        target=call("mem_save",session_id="manual",title="Manual",type="policy",
                    content="Para manter o jardim, regue as flores de manhã. " * 205+proof)
        env["BLOODMEM_EMBEDDING_URL"]=original
        status=subprocess.check_output([BIN,db,"reindex","manual"],text=True,env=env,timeout=90)
        if json.loads(status)["indexed"]!=1:
            raise AssertionError("Long document not indexed")
        q=dict(project="manual",query="How long until I get my money back for an overseas order?",mode="semantic")
        visible=call("mem_context",**q)
        if visible["ids"]!=[target] or proof not in visible["context"]:
            raise AssertionError(("Missed last passage",call("mem_search",**q,compact=True),visible))
        if any(call("mem_context",project="manual",query=query)["ids"] for query in UNRELATED):
            raise AssertionError("Long document injected for unrelated query")
        print("Found the last passage of a long Portuguese note from an English query")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vectors",action="store_true")
    parser.add_argument("--check",action="store_true",help="Require 9 first, 11 top-four and 9 context hits per language")
    parser.add_argument("--verbose",action="store_true")
    options=parser.parse_args()
    with tempfile.TemporaryDirectory() as root:
        run(Path(root)/"test.db",options.vectors,options.verbose,options.check)
