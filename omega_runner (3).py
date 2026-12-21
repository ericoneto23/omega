#!/usr/bin/env python3
"""
omega_runner.py v1.2 - Busca diária de evidências (PubMed) para alimentar a IA de treino.
Perfil-alvo: adultos jovens/meia-idade, corrida, força, calistenia e lutas.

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
MAX_POR_TEMA = 4

# Edite/adicione temas. Filtro de qualidade: revisões sistemáticas, meta-análises, ensaios e diretrizes.
FILTRO = '(systematic review[pt] OR meta-analysis[pt] OR randomized controlled trial[pt] OR guideline[pt])'

# Populações/assuntos fora do perfil: removidos na própria busca (título) e de novo no Python.
EXCLUIR_TERMOS = [
    "stroke", "sarcopenia", "sarcopenic", "elderly", "older adults", "older people",
    "covid-19", "post-covid", "tuberculosis", "cancer", "dementia", "parkinson",
    "multiple sclerosis", "cerebral palsy", "heart failure", "chronic kidney",
    "tai chi", "acupuncture", "acupoint", "massage", "spinal cord", "children",
]
EXCLUIR = "(" + " OR ".join(f'"{t}"[ti]' for t in EXCLUIR_TERMOS) + ")"

TEMAS = {
    "Força e hipertrofia": '(resistance training[tiab] OR strength training[tiab]) AND (hypertrophy[tiab] OR maximal strength[tiab] OR 1RM[tiab] OR training volume[tiab])',
    "Corrida (treino, desempenho, lesão)": '(running[ti] OR runners[ti] OR marathon[ti] OR half-marathon[ti]) AND (training[tiab] OR performance[tiab] OR injury[tiab] OR load[tiab])',
    "Treino concorrente / híbrido": '(concurrent training[tiab] OR hybrid training[tiab] OR strength and endurance[tiab])',
    "Calistenia": '(calisthenics[tiab] OR bodyweight training[tiab] OR push-up[tiab] OR pull-up[tiab])',
    "Lutas (jiu-jitsu, judô, MMA)": '(jiu-jitsu[tiab] OR judo[tiab] OR mixed martial arts[tiab] OR grappling[tiab] OR combat sport*[tiab]) AND (performance[tiab] OR injury[tiab] OR training[tiab] OR weight cut*[tiab])',
    "Carga de treino e recuperação": '(training load[tiab] OR session RPE[tiab] OR overtraining[tiab] OR recovery[tiab]) AND athletes[tiab]',
    "Nutrição esportiva": '(creatine[tiab] OR protein intake[tiab] OR caffeine[tiab] OR carbohydrate intake[tiab] OR hydration[tiab]) AND (athletes[tiab] OR exercise performance[tiab] OR resistance training[tiab])',
    "Composição corporal e déficit calórico": '(energy deficit[tiab] OR weight loss[tiab] OR body composition[tiab]) AND (resistance training[tiab] OR athletes[tiab])',
    "Calor e hidratação no exercício": 'exercise[tiab] AND (heat[tiab] OR hydration[tiab]) AND (athletes[tiab] OR runners[tiab])',
    "Fisioterapia esportiva": '(sports injury[tiab] OR return to sport[tiab] OR tendinopathy[tiab] OR hamstring[tiab] OR ACL[tiab]) AND (rehabilitation[tiab] OR prevention[tiab])',
    "Diástase abdominal / pós-parto": 'diastasis recti[tiab] AND (exercise[tiab] OR training[tiab] OR postpartum[tiab])',
    "Exames em atletas": 'athletes[tiab] AND (ferritin[tiab] OR iron deficiency[tiab] OR vitamin D[tiab] OR creatine kinase[tiab] OR testosterone[tiab] OR cortisol[tiab])',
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
    termo = f"(({consulta}) AND {FILTRO}) NOT {EXCLUIR}"
    txt = chamar("esearch.fcgi", db="pubmed", term=termo, retmax=MAX_POR_TEMA,
                 datetype="edat", reldate=dias, sort="date", retmode="xml")
    if not txt:
        return []
    return [e.text for e in ET.fromstring(txt).findall(".//Id")]


def resumir(art):
    """Resumo que SEMPRE preserva Resultados e Conclusões (onde estão os números)."""
    partes = [(a.get("Label") or "", " ".join("".join(a.itertext()).split()))
              for a in art.findall(".//AbstractText")]
    if not partes:
        return ""
    if len(partes) == 1 and not partes[0][0]:
        t = partes[0][1]
        return t if len(t) <= 1000 else t[:300] + " [...] " + t[-650:]
    limites = {"BACKGROUND": 150, "OBJECTIVE": 150, "OBJECTIVES": 150, "AIM": 150, "AIMS": 150,
               "METHODS": 250, "METHOD": 250, "DESIGN": 250,
               "RESULTS": 650, "RESULT": 650, "FINDINGS": 650,
               "CONCLUSIONS": 350, "CONCLUSION": 350}
    out = []
    for rot, txt in partes:
        lim = limites.get(rot.upper(), 200)
        out.append(f"[{rot or 'TEXTO'}] " + (txt if len(txt) <= lim else txt[:lim] + " [...]"))
    return " ".join(out)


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
        resumo = resumir(art)
        out.append(dict(pmid=pmid, titulo=titulo, revista=revista, ano=ano,
                        tipos=", ".join(tipos), resumo=resumo))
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
        itens = [a for a in detalhes(ids)
                 if not any(t in a['titulo'].lower() for t in EXCLUIR_TERMOS)]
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
