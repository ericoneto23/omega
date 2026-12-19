#!/usr/bin/env python3
"""
omega_runner.py - Busca diária de evidências (PubMed) para alimentar a IA de treino.

Roda FORA do chat (PC, VPS, Termux, GitHub Actions). Só usa a biblioteca padrão.
Saída: digest_YYYY-MM-DD.txt  -> você cola no Gemini com o comando "ATUALIZAR-EVIDENCIAS".
Banco: omega.db (SQLite) evita repetir artigos e guarda histórico para auditoria.

Uso:
  python3 omega_runner.py            # busca artigos dos últimos 2 dias
  python3 omega_runner.py --dias 7   # janela maior

Agendamento (Linux, todo dia 06:00):
  0 6 * * * /usr/bin/python3 /caminho/omega_runner.py
"""
import argparse
import datetime as dt
import sqlite3
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
MAX_POR_TEMA = 5

# Edite/adicione temas. Filtros de qualidade: revisões sistemáticas, meta-análises e ensaios clínicos.
FILTRO = '(systematic review[pt] OR meta-analysis[pt] OR randomized controlled trial[pt] OR guideline[pt])'
TEMAS = {
    "Treino de força e hipertrofia": 'resistance training AND (hypertrophy OR strength)',
    "Corrida de rua e endurance": 'running AND (endurance OR marathon OR half-marathon)',
    "Calistenia": 'calisthenics OR bodyweight training',
    "Lutas (MMA/jiu-jitsu/judô)": '(jiu-jitsu OR judo OR mixed martial arts) AND (performance OR injury)',
    "Nutrição esportiva e suplementação": 'sports nutrition AND (supplementation OR protein OR creatine)',
    "Nutrologia / metabolismo": 'obesity AND (diet OR metabolism) AND exercise',
    "Fisioterapia esportiva": 'sports injury AND (rehabilitation OR prevention)',
    "Diástase abdominal / saúde da mulher": 'diastasis recti AND exercise',
    "Interpretação de exames em atletas": 'athletes AND (blood biomarkers OR laboratory reference)',
}


def chamar(endpoint, **params):
    url = BASE + endpoint + "?" + urllib.parse.urlencode(params)
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.read().decode("utf-8")
        except Exception:
            time.sleep(2 * (tentativa + 1))
    return ""


def buscar_ids(consulta, dias):
    termo = f"({consulta}) AND {FILTRO}"
    txt = chamar("esearch.fcgi", db="pubmed", term=termo, retmax=MAX_POR_TEMA,
                 datetype="pdat", reldate=dias, sort="date", retmode="xml")
    if not txt:
        return []
    return [e.text for e in ET.fromstring(txt).findall(".//Id")]


def detalhes(ids):
    txt = chamar("efetch.fcgi", db="pubmed", id=",".join(ids), retmode="xml")
    out = []
    if not txt:
        return out
    for art in ET.fromstring(txt).findall(".//PubmedArticle"):
        pmid = art.findtext(".//PMID")
        titulo = "".join(art.find(".//ArticleTitle").itertext()) if art.find(".//ArticleTitle") is not None else ""
        revista = art.findtext(".//Journal/Title") or ""
        ano = art.findtext(".//PubDate/Year") or ""
        tipos = [t.text for t in art.findall(".//PublicationType")]
        resumo = " ".join("".join(a.itertext()) for a in art.findall(".//AbstractText"))
        out.append(dict(pmid=pmid, titulo=titulo, revista=revista, ano=ano,
                        tipos=", ".join(tipos), resumo=resumo[:900]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=2)
    args = ap.parse_args()

    db = sqlite3.connect("omega.db")
    db.execute("""CREATE TABLE IF NOT EXISTS artigos(
        pmid TEXT PRIMARY KEY, tema TEXT, titulo TEXT, revista TEXT, ano TEXT,
        tipos TEXT, resumo TEXT, coletado_em TEXT)""")

    hoje = dt.date.today().isoformat()
    linhas = [f"ATUALIZAR-EVIDENCIAS | data da coleta: {hoje} | fonte: PubMed (NCBI)",
              "Regras: classificar cada item por nível de evidência, NÃO alterar conduta clínica "
              "sem revisão humana, citar PMID, registrar no CHANGELOG.", ""]
    novos = 0
    for tema, consulta in TEMAS.items():
        ids = buscar_ids(consulta, args.dias)
        time.sleep(0.4)  # respeita limite do NCBI (3 req/s sem chave)
        ids = [i for i in ids if not db.execute("SELECT 1 FROM artigos WHERE pmid=?", (i,)).fetchone()]
        if not ids:
            continue
        itens = detalhes(ids)
        time.sleep(0.4)
        linhas.append(f"## {tema}")
        for a in itens:
            db.execute("INSERT OR IGNORE INTO artigos VALUES(?,?,?,?,?,?,?,?)",
                       (a["pmid"], tema, a["titulo"], a["revista"], a["ano"], a["tipos"], a["resumo"], hoje))
            linhas += [f"- PMID {a['pmid']} | {a['revista']} ({a['ano']}) | {a['tipos']}",
                       f"  Título: {a['titulo']}", f"  Resumo: {a['resumo']}", ""]
            novos += 1
    db.commit()

    if novos == 0:
        linhas.append("Nenhum artigo novo no período.")
    nome = f"digest_{hoje}.txt"
    with open(nome, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    print(f"{novos} artigos novos salvos em {nome}")


if __name__ == "__main__":
    main()
