"""Auditoría profunda año por año (2016-2026) de fuentes alternativas limpias:
1. Wikipedia en español (API oficial MediaWiki con redirects=1) para Primera A y Primera B.
2. ESPN Public JSON API (chi.1 y chi.2) con formato de fecha válido.
3. Verificación del HTML real devuelto por Soccerway.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import requests

WIKI_HEADERS = {
    "User-Agent": "ObservatorioFutbolChilenoAudit/0.1 (research; python-requests)",
    "Accept": "application/json",
}

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
}

WIKI_CANDIDATES: dict[str, list[tuple[str, list[str]]]] = {
    "primera_a": [
        ("2016-A", [
            "Anexo:Torneo Apertura 2016 (Chile) - Detalle de resultados",
            "Torneo Apertura 2016 (Chile)",
        ]),
        ("2017-C", [
            "Anexo:Torneo Clausura 2017 (Chile) - Detalle de resultados",
            "Torneo Clausura 2017 (Chile)",
        ]),
        ("2017-T", [
            "Anexo:Torneo de Transición 2017 (Chile) - Detalle de resultados",
            "Torneo de Transición 2017 (Chile)",
        ]),
        ("2018", ["Anexo:Primera División de Chile 2018 - Detalle de resultados"]),
        ("2019", ["Anexo:Primera División de Chile 2019 - Detalle de resultados"]),
        ("2020", ["Anexo:Primera División de Chile 2020 - Detalle de resultados"]),
        ("2021", ["Anexo:Primera División de Chile 2021 - Detalle de resultados"]),
        ("2022", ["Anexo:Primera División de Chile 2022 - Detalle de resultados"]),
        ("2023", ["Anexo:Primera División de Chile 2023 - Detalle de resultados"]),
        ("2024", ["Anexo:Primera División de Chile 2024 - Detalle de resultados"]),
        ("2025", [
            "Anexo:Liga de Primera 2025 - Detalle de resultados",
            "Anexo:Primera División de Chile 2025 - Detalle de resultados",
        ]),
        ("2026", [
            "Anexo:Liga de Primera 2026 - Detalle de resultados",
            "Anexo:Primera División de Chile 2026 - Detalle de resultados",
        ]),
    ],
    "primera_b": [
        ("2016-17", [
            "Anexo:Primera B de Chile 2016-17 - Detalle de resultados",
            "Primera B de Chile 2016-17",
        ]),
        ("2017-T", [
            "Anexo:Torneo de Transición Primera B de Chile 2017 - Detalle de resultados",
            "Anexo:Primera B de Chile 2017 - Detalle de resultados",
            "Torneo de Transición Primera B de Chile 2017",
        ]),
        ("2018", ["Anexo:Primera B de Chile 2018 - Detalle de resultados"]),
        ("2019", ["Anexo:Primera B de Chile 2019 - Detalle de resultados"]),
        ("2020", ["Anexo:Primera B de Chile 2020 - Detalle de resultados"]),
        ("2021", ["Anexo:Primera B de Chile 2021 - Detalle de resultados"]),
        ("2022", ["Anexo:Primera B de Chile 2022 - Detalle de resultados"]),
        ("2023", ["Anexo:Primera B de Chile 2023 - Detalle de resultados"]),
        ("2024", ["Anexo:Primera B de Chile 2024 - Detalle de resultados"]),
        ("2025", [
            "Anexo:Liga de Ascenso 2025 - Detalle de resultados",
            "Anexo:Primera B de Chile 2025 - Detalle de resultados",
        ]),
        ("2026", [
            "Anexo:Liga de Ascenso 2026 - Detalle de resultados",
            "Anexo:Primera B de Chile 2026 - Detalle de resultados",
        ]),
    ],
}


def fetch_wiki_page(session: requests.Session, title: str) -> tuple[str | None, str | None]:
    for attempt in range(3):
        time.sleep(1.2 + attempt * 1.5)
        r = session.get(
            "https://es.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "titles": title,
                "redirects": 1,
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
                "format": "json",
                "formatversion": 2,
            },
            timeout=20,
        )
        if r.status_code == 200 and r.text.strip().startswith("{"):
            pages = r.json().get("query", {}).get("pages", [])
            if not pages or pages[0].get("missing"):
                return None, None
            resolved_title = pages[0]["title"]
            content = pages[0]["revisions"][0]["slots"]["main"]["content"]
            return resolved_title, content
    return None, None


def analyze_wikitext(wikitext: str) -> dict[str, Any]:
    # Plantillas {{Partido ...}} o {{Football box ...}} o tablas
    estadios = re.findall(r"\|\s*estadio\s*=\s*([^\|\n\}]+)", wikitext, flags=re.I)
    asistencias_raw = re.findall(r"\|\s*asistencia\s*=\s*([^\|\n\}]+)", wikitext, flags=re.I)
    asistencias_num = [a.strip() for a in asistencias_raw if re.search(r"\d", a)]
    sin_publico = [
        a.strip()
        for a in asistencias_raw
        if re.search(r"sin público|puertas cerradas|0\b", a, flags=re.I)
    ]
    resultados = re.findall(r"\|\s*resultado\s*=\s*([^\|\n\}]+)", wikitext, flags=re.I)
    resultados_num = [x.strip() for x in resultados if re.search(r"\d+\s*[-–:]\s*\d+", x)]
    fechas = re.findall(r"\|\s*fecha\s*=\s*([^\|\n\}]+)", wikitext, flags=re.I)
    return {
        "length": len(wikitext),
        "matches_estadio": len(estadios),
        "matches_resultado": len(resultados_num),
        "matches_fecha": len(fechas),
        "matches_asistencia_campo": len(asistencias_raw),
        "matches_asistencia_con_numero": len(asistencias_num),
        "matches_sin_publico": len(sin_publico),
    }


def audit_wiki_full() -> dict[str, Any]:
    print("\n================ WIKIPEDIA FULL AUDIT (2016-2026) ================")
    session = requests.Session()
    session.headers.update(WIKI_HEADERS)
    out: dict[str, dict[str, Any]] = {}
    for div, seasons in WIKI_CANDIDATES.items():
        print(f"\n--- {div.upper()} ---")
        out[div] = {}
        for label, titles in seasons:
            found = None
            for t in titles:
                resolved, wt = fetch_wiki_page(session, t)
                if resolved and wt:
                    stats = analyze_wikitext(wt)
                    found = {"resolved_title": resolved, **stats}
                    if stats["matches_resultado"] > 20 or stats["matches_estadio"] > 20:
                        break
            out[div][label] = found or {"exists": False}
            if found:
                print(
                    f"  [{label:7s}] {found['resolved_title']} | "
                    f"res={found['matches_resultado']} est={found['matches_estadio']} "
                    f"att_num={found['matches_asistencia_con_numero']}/{found['matches_asistencia_campo']} "
                    f"(sin_pub={found['matches_sin_publico']})"
                )
            else:
                print(f"  [{label:7s}] NO ENCONTRADO")
    return out


def audit_espn_correct() -> dict[str, Any]:
    print("\n================ ESPN API (scoreboard por fecha / temporada) ================")
    session = requests.Session()
    session.headers.update(BROWSER_HEADERS)
    out: dict[str, Any] = {}
    for league in ("chi.1", "chi.2"):
        out[league] = {}
        # Primero probar sin params (temporada actual) y ver calendar
        r0 = session.get(
            f"https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard",
            timeout=20,
        )
        print(f"  [{league} default] HTTP {r0.status_code}")
        if r0.status_code == 200:
            j0 = r0.json()
            lg_info = (j0.get("leagues") or [{}])[0]
            cal = lg_info.get("calendar") or []
            print(f"    name={lg_info.get('name')} season={lg_info.get('season', {}).get('year')} calendar_dates={len(cal)}")
            out[league]["default"] = {
                "name": lg_info.get("name"),
                "season": lg_info.get("season"),
                "calendar_count": len(cal),
            }
        # Probar un fin de semana concreto (ej. primer domingo de agosto) de 2016..2026
        for year in (2016, 2018, 2020, 2022, 2024, 2025, 2026):
            time.sleep(0.35)
            # Rango de 10 días en agosto
            r = session.get(
                f"https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard",
                params={"dates": f"{year}0801-{year}0815"},
                timeout=20,
            )
            if r.status_code != 200:
                out[league][str(year)] = {"status": r.status_code, "body": r.text[:120]}
                print(f"  [{league} {year}] HTTP {r.status_code}: {r.text[:100]}")
                continue
            events = r.json().get("events", [])
            with_venue = sum(1 for e in events if e.get("competitions", [{}])[0].get("venue", {}).get("fullName"))
            with_att = sum(1 for e in events if (e.get("competitions", [{}])[0].get("attendance") or 0) > 0)
            out[league][str(year)] = {
                "status": 200,
                "events_aug1_15": len(events),
                "with_venue": with_venue,
                "with_att": with_att,
            }
            print(f"  [{league} {year}] events(Aug1-15)={len(events)} venue={with_venue} att={with_att}")
    return out


def audit_soccerway_content() -> dict[str, Any]:
    print("\n================ SOCCERWAY HTML INSPECTION ================")
    session = requests.Session()
    session.headers.update(BROWSER_HEADERS)
    r = session.get("https://int.soccerway.com/national/chile/primera-b/", timeout=20, allow_redirects=True)
    title_m = re.search(r"<title>(.*?)</title>", r.text, flags=re.S | re.I)
    has_chile_teams = any(t in r.text.lower() for t in ("cobreloa", "wanderers", "rangers", "temuco", "serena", "magallanes"))
    info = {
        "final_url": r.url,
        "status": r.status_code,
        "title": title_m.group(1).strip() if title_m else None,
        "has_chile_teams_in_html": has_chile_teams,
        "length": len(r.text),
    }
    print(f"  Soccerway Primera B: {info}")
    return info


def main() -> None:
    res = {
        "wikipedia_full": audit_wiki_full(),
        "espn_api": audit_espn_correct(),
        "soccerway": audit_soccerway_content(),
    }
    out_path = Path(__file__).resolve().parent / "audit_alternatives_results.json"
    out_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nGuardado en: {out_path}")


if __name__ == "__main__":
    main()
