"""Enriquece modulo_a_deportivo/data/estadios_chile.csv con `capacidad` y `superficie`
consultando la API oficial de Wikipedia ES y Wikidata (P1083 y P765).
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests

MODULE_DIR = Path(__file__).resolve().parent.parent
ESTADIOS_CSV = MODULE_DIR / "data" / "estadios_chile.csv"

WIKI_API = "https://es.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
HEADERS = {
    "User-Agent": (
        "ObservatorioFutbolChileno/1.0 "
        "(https://github.com/danilinhojofrao/observatorio-futbol-chileno) "
        "python-requests"
    ),
    "Accept": "application/json",
}

VALID_SURFACES: frozenset[str] = frozenset(
    {"cesped_natural", "cesped_sintetico", "hibrido", "desconocido"}
)

# Overrides manuales verificados para estadios sin campo superficie en Wikipedia/Wikidata
MANUAL_SURFACE_OVERRIDES: dict[str, str] = {
    "Estadio Monumental David Arellano": "cesped_natural",
    "Estadio Municipal Nelson Rojas": "cesped_natural",
}

STADIUM_WIKI_TITLES: dict[str, str] = {
    "Estadio Bicentenario Francisco Sánchez Rumoroso": "Estadio Francisco Sánchez Rumoroso",
    "Estadio Bicentenario Municipal Germán Becker": "Estadio Municipal Germán Becker",
    "Estadio Bicentenario Municipal Nelson Oyarzún": "Estadio Bicentenario Municipal Nelson Oyarzún",
    "Estadio Bicentenario de La Florida": "Estadio Bicentenario Municipal de La Florida",
    "Estadio Carlos Dittborn": "Estadio Carlos Dittborn",
    "Estadio Diaguita": "Estadio Diaguita",
    "Estadio El Cobre": "Estadio El Cobre",
    "Estadio El Morro": "Estadio El Morro",
    "Estadio El Teniente": "Estadio El Teniente",
    "Estadio Elías Figueroa Brander": "Estadio Elías Figueroa Brander",
    "Estadio Fiscal Manuel Moya Medel": "Estadio Fiscal Manuel Moya Medel",
    "Estadio Fiscal Tucapel Bustamante Lastra": "Estadio Fiscal Tucapel Bustamante Lastra",
    "Estadio Fiscal de Talca": "Estadio Fiscal de Talca",
    "Estadio Félix Gallardo": "Estadio Félix Gallardo",
    "Estadio Huachipato-CAP Acero": "Estadio CAP",
    "Estadio La Caldera": "Estadio La Caldera",
    "Estadio La Granja": "Estadio La Granja",
    "Estadio La Portada": "Estadio La Portada",
    "Estadio Lautaro de Buin": "Estadio Lautaro de Buin",
    "Estadio Luis Valenzuela Hermosilla": "Estadio Luis Valenzuela Hermosilla",
    "Estadio Monumental David Arellano": "Estadio Monumental (Chile)",
    "Estadio Municipal Alcaldesa Ester Roa Rebolledo": "Estadio Municipal Alcaldesa Ester Roa Rebolledo",
    "Estadio Municipal Eladio Rojas Díaz": "Estadio Municipal Eladio Rojas",
    "Estadio Municipal Joaquín Muñoz García": "Estadio Municipal Joaquín Muñoz García",
    "Estadio Municipal Jorge Silva Valenzuela": "Estadio Municipal Jorge Silva Valenzuela",
    "Estadio Municipal Leonel Sánchez Lineros": "Estadio Municipal Leonel Sánchez Lineros",
    "Estadio Municipal Lucio Fariña Fernández": "Estadio Municipal Lucio Fariña Fernández",
    "Estadio Municipal Luis Navarro Avilés": "Estadio Municipal Luis Navarro Avilés",
    "Estadio Municipal Nelson Rojas": "Estadio Municipal Nelson Rojas",
    "Estadio Municipal Nicolás Chahuán Nazar": "Estadio Municipal Nicolás Chahuán Nazar",
    "Estadio Municipal Roberto Bravo Santibáñez": "Estadio Municipal Roberto Bravo Santibáñez",
    "Estadio Municipal de Alto Hospicio": "Estadio Municipal de Alto Hospicio",
    "Estadio Municipal de Cavancha": "Estadio Municipal de Cavancha",
    "Estadio Municipal de La Cisterna": "Estadio Municipal de La Cisterna",
    "Estadio Municipal de La Pintana": "Estadio Municipal de La Pintana",
    "Estadio Municipal de Lo Barnechea": "Estadio Municipal de Lo Barnechea",
    "Estadio Municipal de Los Ángeles": "Estadio Municipal de Los Ángeles",
    "Estadio Municipal de Molina": "Estadio Municipal de Molina",
    "Estadio Municipal de San Felipe": "Estadio Municipal de San Felipe",
    "Estadio Municipal de San Francisco de Mostazal": "Estadio Municipal de San Francisco de Mostazal",
    "Estadio Nacional Julio Martínez Prádanos": "Estadio Nacional Julio Martínez Prádanos",
    "Estadio Parque Municipal de Valdivia": "Estadio Parque Municipal",
    "Estadio Regional Calvo y Bascuñán": "Estadio Regional Calvo y Bascuñán",
    "Estadio Regional de Chinquihue": "Estadio Regional de Chinquihue",
    "Estadio Regional de Los Andes": "Estadio Regional de Los Andes",
    "Estadio San Carlos de Apoquindo": "Estadio San Carlos de Apoquindo",
    "Estadio Santa Laura-Universidad SEK": "Estadio Santa Laura",
    "Estadio Sausalito": "Estadio Sausalito",
    "Estadio Tierra de Campeones": "Estadio Tierra de Campeones",
    "Estadio Zorros del Desierto": "Estadio Zorros del Desierto",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _strip_wiki(text: str) -> str:
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    cleaned = re.sub(r"<ref\b[^>]*/>", "", cleaned, flags=re.I)
    cleaned = re.sub(r"<ref\b[^>]*>.*?</ref>", "", cleaned, flags=re.I | re.S)
    cleaned = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", cleaned)
    cleaned = re.sub(r"\[\[([^\]]+)\]\]", r"\1", cleaned)
    # Plantillas de formato numérico de Wikipedia ES: {{esd}}, {{esd|12 102}}, {{formatnum|3000|de}}, {{formatnum:3000}}
    cleaned = re.sub(r"\{\{\s*esd\s*\}\}", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\{\{\s*(?:formatnum|esd|unidad)\s*[:|]\s*([^|}]+)(?:\|[^}]*)?\}\}", r"\1", cleaned, flags=re.I)
    cleaned = re.sub(r"\{\{\s*lista\s+simple\s*\|", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\{\{[^}]+\}\}", " ", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = cleaned.replace("&nbsp;", " ").replace("'''", "").replace("''", "")
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_capacity(wiki_raw: str | None, wd_val: int | None) -> int | None:
    """Extrae capacidad entera desde infobox de Wikipedia ES o Wikidata P1083."""
    if wiki_raw:
        text = _strip_wiki(wiki_raw)
        matches = re.findall(r"\b(\d{1,3}(?:[.\s,]\d{3})+|\d{3,6})\b", text)
        for m in matches:
            val = int(re.sub(r"[.\s,]", "", m))
            if 500 <= val <= 100000:
                return val
    if wd_val is not None and 500 <= wd_val <= 100000:
        return int(wd_val)
    return None


def standardize_surface(wiki_infobox_raw: str | None, wd_raw: str | None, body_fallback: str | None = None) -> str:
    """Estandariza superficie estrictamente a:
    cesped_natural, cesped_sintetico, hibrido o desconocido.
    Prioriza infobox de Wikipedia -> Wikidata P765 -> fallback de texto.
    """
    for raw in (wiki_infobox_raw, wd_raw, body_fallback):
        if not raw:
            continue
        text = _strip_wiki(raw).lower()
        if not text:
            continue
        if any(k in text for k in ("híbrid", "hibrid", "hybrid", "mixt", "dess", "grassmaster")):
            return "hibrido"
        if ("césped" in text or "cesped" in text or "pasto" in text) and "fibra sint" in text:
            return "hibrido"
        if any(k in text for k in ("sintétic", "sintetic", "artificial", "astroturf", "fieldturf", "turf")):
            return "cesped_sintetico"
        if any(k in text for k in ("natural", "césped", "cesped", "pasto", "grama", "hierba", "grass", "bermuda", "rye")):
            return "cesped_natural"
    return "desconocido"


def _get_json(session: requests.Session, url: str, params: dict[str, Any]) -> dict[str, Any]:
    for attempt in range(5):
        time.sleep(1.1 + attempt * 2.0)
        r = session.get(url, params=params, timeout=25)
        if r.status_code == 200 and r.text.lstrip().startswith("{"):
            return r.json()
        logger.warning("HTTP %s en %s (intento %d/5)", r.status_code, url, attempt + 1)
    raise RuntimeError(f"Error consultando {url}")


def enrich_estadios() -> pd.DataFrame:
    df = pd.read_csv(ESTADIOS_CSV)
    session = requests.Session()
    session.headers.update(HEADERS)

    stadiums = list(df["estadio"])
    pairs = [(st, STADIUM_WIKI_TITLES.get(st, st)) for st in stadiums]

    wiki_info: dict[str, dict[str, Any]] = {}
    qids: dict[str, str] = {}

    for i in range(0, len(pairs), 15):
        batch = pairs[i : i + 15]
        titles = [wt for _, wt in batch]
        data = _get_json(
            session,
            WIKI_API,
            {
                "action": "query",
                "titles": "|".join(titles),
                "redirects": 1,
                "prop": "revisions|pageprops",
                "rvprop": "content",
                "rvslots": "main",
                "rvsection": 0,
                "ppprop": "wikibase_item",
                "format": "json",
                "formatversion": 2,
            },
        )["query"]
        norm = {x["from"]: x["to"] for x in data.get("normalized", [])}
        redir = {x["from"]: x["to"] for x in data.get("redirects", [])}
        pages = {p["title"]: p for p in data.get("pages", [])}

        for canon, wt in batch:
            resolved = redir.get(norm.get(wt, wt), norm.get(wt, wt))
            page = pages.get(resolved, {})
            content = ""
            if page.get("revisions"):
                content = page["revisions"][0]["slots"]["main"]["content"]
            qid = page.get("pageprops", {}).get("wikibase_item")
            if qid:
                qids[canon] = qid
            cap_m = re.search(r"\|\s*(?:capacidad|aforo)\s*=\s*([^\n]+)", content, flags=re.I)
            sup_m = re.search(
                r"\|\s*(?:superficie|terreno|césped|pasto)\s*=(.*?)(?=\n\s*\||\n\}\})",
                content,
                flags=re.I | re.S,
            )
            # Fallback en cuerpo de texto si infobox no trae capacidad o superficie
            body_cap = None
            if not cap_m and content:
                m_body_cap = re.search(
                    r"capacidad(?:\s+para|\s+de)?\s+(?:unos\s+|cerca\s+de\s+|aproximadamente\s+)?([\d.,\s]{4,10})\s+espectadores",
                    _strip_wiki(content),
                    flags=re.I,
                )
                if m_body_cap:
                    body_cap = m_body_cap.group(1)
            body_sup = None
            if not sup_m and content:
                m_body_sup = re.search(
                    r"(?:cancha\s+(?:principal\s+)?de\s+|superficie\s+de\s+)(pasto\s+sintético|césped\s+sintético|césped\s+artificial|césped\s+híbrido|pasto\s+natural|césped\s+natural)",
                    _strip_wiki(content),
                    flags=re.I,
                )
                if m_body_sup:
                    body_sup = m_body_sup.group(1)

            wiki_info[canon] = {
                "resolved": resolved,
                "missing": bool(page.get("missing")),
                "qid": qid,
                "wiki_cap": cap_m.group(1).strip() if cap_m else body_cap,
                "wiki_sup": sup_m.group(1).strip() if sup_m else None,
                "body_sup": body_sup,
            }

    # Consultar Wikidata P1083 (capacidad) y P765 (superficie)
    wd_cap: dict[str, int] = {}
    wd_sup_qids: dict[str, str] = {}
    all_qids = sorted(set(qids.values()))
    for i in range(0, len(all_qids), 40):
        batch_q = all_qids[i : i + 40]
        ents = _get_json(
            session,
            WIKIDATA_API,
            {
                "action": "wbgetentities",
                "ids": "|".join(batch_q),
                "props": "claims",
                "format": "json",
            },
        ).get("entities", {})
        for qid, ent in ents.items():
            claims = ent.get("claims", {})
            if "P1083" in claims:
                # Preferir rank 'preferred', si no el último normal
                preferred = [c for c in claims["P1083"] if c.get("rank") == "preferred"]
                pool = preferred or claims["P1083"]
                for c in reversed(pool):
                    dv = c.get("mainsnak", {}).get("datavalue", {}).get("value", {})
                    if "amount" in dv:
                        wd_cap[qid] = int(float(dv["amount"]))
                        break
            if "P765" in claims:
                preferred = [c for c in claims["P765"] if c.get("rank") == "preferred"]
                pool = preferred or claims["P765"]
                dv = pool[-1].get("mainsnak", {}).get("datavalue", {}).get("value", {})
                if "id" in dv:
                    wd_sup_qids[qid] = dv["id"]

    sup_labels: dict[str, str] = {}
    if wd_sup_qids:
        s_ents = _get_json(
            session,
            WIKIDATA_API,
            {
                "action": "wbgetentities",
                "ids": "|".join(sorted(set(wd_sup_qids.values()))),
                "props": "labels",
                "languages": "es|en",
                "format": "json",
            },
        ).get("entities", {})
        for sq, sent in s_ents.items():
            lbls = sent.get("labels", {})
            lbl = (lbls.get("es") or lbls.get("en") or {}).get("value")
            if lbl:
                sup_labels[sq] = lbl

    capacidades: list[int | None] = []
    superficies: list[str] = []
    for st in stadiums:
        info = wiki_info[st]
        qid = info["qid"]
        cap = parse_capacity(info["wiki_cap"], wd_cap.get(qid) if qid else None)
        sup = standardize_surface(
            info["wiki_sup"],
            sup_labels.get(wd_sup_qids.get(qid, "")) if qid else None,
            info["body_sup"],
        )
        if sup == "desconocido" and st in MANUAL_SURFACE_OVERRIDES:
            sup = MANUAL_SURFACE_OVERRIDES[st]
        capacidades.append(cap)
        superficies.append(sup)
        logger.info(
            "%-48s | cap=%-6s | sup=%-16s | raw_cap=%s | raw_sup=%s",
            st,
            cap,
            sup,
            (info["wiki_cap"] or "")[:28],
            (info["wiki_sup"] or "")[:28],
        )

    df["capacidad"] = pd.array(capacidades, dtype="Int64")
    df["superficie"] = superficies

    base_cols = ["estadio", "ciudad", "latitud", "longitud", "altitud_msnm", "capacidad", "superficie"]
    df = df[base_cols]
    df.to_csv(ESTADIOS_CSV, index=False, encoding="utf-8")

    cap_ok = int(df["capacidad"].notna().sum())
    sup_ok = int((df["superficie"] != "desconocido").sum())
    total = len(df)
    print(f"\nCompletitud capacidad:  {cap_ok}/{total} ({cap_ok / total * 100:.1f}%)")
    print(f"Completitud superficie: {sup_ok}/{total} ({sup_ok / total * 100:.1f}%)")
    print("\nDistribución superficie:")
    print(df["superficie"].value_counts().to_string())
    return df


if __name__ == "__main__":
    enrich_estadios()
