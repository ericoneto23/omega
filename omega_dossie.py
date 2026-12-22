#!/usr/bin/env python3
"""
omega_dossie.py v1.0 - Dossiê de evidência por PMID para fechar pendências da IA de treino.

Para cada PMID reúne: título, tipo de estudo, RESUMO COMPLETO (sem corte) e, quando o artigo é de
acesso aberto no Europe PMC, trechos do TEXTO INTEGRAL (Métodos, Resultados, Discussão, Conclusão).
Artigos pagos NÃO têm texto integral: o dossiê avisa isso claramente.

Uso:   python3 omega_dossie.py 43197362 43194899 43174990
Saída: DOSSIE_ULTIMO.txt  e  dossies/dossie_AAAA-MM-DD.txt   (cole no Gemini: FECHAR-PENDENCIAS)
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
MAX_PMIDS = 15
LIM_RESULTADOS = 6000
LIM_OUTRAS = 2500


def baixar(url):
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception:
            time.sleep(2 * (tentativa + 1))
    return ""


def limpar(txt):
    return " ".join((txt or "").split())


def pubmed(pmid):
    xml = baixar(NCBI + "efetch.fcgi?" + urllib.parse.urlencode(
        {"db": "pubmed", "id": pmid, "retmode": "xml"}))
    if not xml:
        return None
    art = ET.fromstring(xml).find(".//PubmedArticle")
    if art is None:
        return None
    t = art.find(".//ArticleTitle")
    doi = ""
    for e in art.findall(".//ArticleId"):
        if e.get("IdType") == "doi":
            doi = e.text or ""
    ano = art.findtext(".//PubDate/Year") or limpar(art.findtext(".//PubDate/MedlineDate"))
    return {
        "titulo": limpar("".join(t.itertext())) if t is not None else "",
        "revista": art.findtext(".//Journal/Title") or "",
        "ano": ano or "",
        "doi": doi,
        "tipos": [p.text for p in art.findall(".//PublicationType") if p.text],
        "secoes": [(a.get("Label") or "", limpar("".join(a.itertext())))
                   for a in art.findall(".//AbstractText")],
    }


def amostras(texto):
    achados = re.findall(r"\bn\s*=\s*\d[\d,]*", texto, flags=re.I)
    achados += re.findall(
        r"\b\d[\d,]*\s+(?:participants|patients|women|men|athletes|players|runners|adults|subjects|"
        r"studies|trials|reports|cohorts)\b", texto, flags=re.I)
    vistos = []
    for a in achados:
        if a not in vistos:
            vistos.append(a)
    return vistos[:8]


def europepmc(pmid):
    q = urllib.parse.urlencode({"query": f"EXT_ID:{pmid} AND SRC:MED", "format": "json",
                                "resultType": "core"})
    try:
        r = json.loads(baixar(EPMC + "search?" + q) or "{}")
        res = r.get("resultList", {}).get("result", [])
        return res[0] if res else {}
    except Exception:
        return {}


def texto_integral(pmcid):
    xml = baixar(EPMC + f"{pmcid}/fullTextXML")
    if not xml:
        return []
    try:
        corpo = ET.fromstring(xml).find(".//body")
    except ET.ParseError:
        return []
    if corpo is None:
        return []
    saida = []
    for sec in corpo.findall("sec"):
        titulo = limpar(sec.findtext("title") or "")
        baixo = titulo.lower()
        if not any(k in baixo for k in ("method", "result", "discussion", "conclusion")):
            continue
        texto = limpar(" ".join("".join(p.itertext()) for p in sec.iter("p")))
        lim = LIM_RESULTADOS if "result" in baixo else LIM_OUTRAS
        if len(texto) > lim:
            texto = texto[:lim] + " [...trecho cortado...]"
        saida.append((titulo, texto))
    return saida


def montar(pmid):
    d = pubmed(pmid)
    if not d:
        return f"=== PMID {pmid} ===\nFALHA: não foi possível obter este PMID (conferir o número).\n"
    em = europepmc(pmid)
    pmcid = em.get("pmcid", "")
    aberto = em.get("isOpenAccess") == "Y" and bool(pmcid)
    resumo = " ".join(t for _, t in d["secoes"])
    linhas = [
        f"=== PMID {pmid} ===",
        f"Título: {d['titulo']}",
        f"Revista/ano: {d['revista']} ({d['ano']}) | DOI: {d['doi'] or 'não informado'}",
        f"Tipo(s) de publicação: {', '.join(d['tipos'])}",
        "Texto integral: " + (f"DISPONÍVEL (acesso aberto, {pmcid})" if aberto else
                              "INDISPONÍVEL (acesso restrito ou sem versão aberta)"),
        "Tamanhos amostrais citados no resumo (heurística automática, conferir): "
        + (", ".join(amostras(resumo)) or "nenhum encontrado"),
        "",
        "-- RESUMO COMPLETO --",
    ]
    for rot, txt in d["secoes"]:
        linhas.append(f"[{rot or 'TEXTO'}] {txt}")
    if aberto:
        time.sleep(0.4)
        trechos = texto_integral(pmcid)
        linhas += ["", "-- TEXTO INTEGRAL (trechos) --"]
        linhas += [f"## {t}\n{x}" for t, x in trechos] or ["(não foi possível extrair as seções)"]
    linhas.append("")
    return "\n".join(linhas)


def main():
    bruto = " ".join(sys.argv[1:])
    pmids = []
    for p in re.findall(r"\d{5,9}", bruto):
        if p not in pmids:
            pmids.append(p)
    if not pmids:
        print("Uso: python3 omega_dossie.py 43197362 43194899 ...")
        sys.exit(1)
    pmids = pmids[:MAX_PMIDS]

    hoje = dt.date.today().isoformat()
    partes = [
        f"DOSSIE-EVIDENCIA | coleta: {hoje} | fonte: PubMed + Europe PMC (acesso aberto)",
        "Regras: usar SOMENTE o conteúdo abaixo; valor ausente = 'não informado'; onde o texto "
        "integral estiver INDISPONÍVEL a limitação permanece e a REVISÃO HUMANA é obrigatória em "
        "itens clínicos; executar FECHAR-PENDENCIAS.",
        "",
    ]
    for p in pmids:
        try:
            partes.append(montar(p))
        except Exception as e:  # nunca derruba o dossiê inteiro
            partes.append(f"=== PMID {p} ===\nFALHA ao processar: {type(e).__name__}\n")
        time.sleep(0.4)

    conteudo = "\n".join(partes)
    os.makedirs("dossies", exist_ok=True)
    for caminho in ("DOSSIE_ULTIMO.txt", f"dossies/dossie_{hoje}.txt"):
        with open(caminho, "w", encoding="utf-8") as f:
            f.write(conteudo)
    print(f"{len(pmids)} PMIDs processados -> DOSSIE_ULTIMO.txt")


if __name__ == "__main__":
    main()
