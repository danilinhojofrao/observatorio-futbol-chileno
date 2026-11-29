"""Script exploratorio para auditar cobertura y accesibilidad de Transfermarkt
para Primera División de Chile (CLPD) y Primera B de Chile (CL2B), 2016-2026.

NO es un scraper de producción: hace consultas acotadas con pausas para medir:
- Bloqueos HTTP / anti-bot
- Temporadas disponibles
- Cobertura de calendario/resultados, asistencia, estadio y valor histórico de plantel
"""

from __future__ import annotations

import json
import random
import re
import time
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

BASE_URL = "https://www.transfermarkt.com"
PAUSE_RANGE = (1.5, 2.8)


class SimpleTableParser(HTMLParser):
    """Extrae texto limpio de tablas HTML sin dependencias externas."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._in_table = 0
        self._in_row = False
        self._in_cell = False
        self._cur_table: list[list[str]] = []
        self._cur_row: list[str] = []
        self._cur_cell: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            if self._in_table == 0:
                self._cur_table = []
            self._in_table += 1
        elif tag == "tr" and self._in_table == 1:
            self._in_row = True
            self._cur_row = []
        elif tag in ("td", "th") and self._in_row and self._in_table == 1:
            self._in_cell = True
            self._cur_cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._in_cell:
            text = re.sub(r"\s+", " ", unescape("".join(self._cur_cell))).strip()
            self._cur_row.append(text)
            self._in_cell = False
        elif tag == "tr" and self._in_row:
            if any(self._cur_row):
                self._cur_table.append(self._cur_row)
            self._in_row = False
        elif tag == "table" and self._in_table > 0:
            self._in_table -= 1
            if self._in_table == 0 and self._cur_table:
                self.tables.append(self._cur_table)

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cur_cell.append(data)


def polite_get(session: requests.Session, url: str) -> tuple[int, str, str]:
    """Ejecuta GET con pausa aleatoria y devuelve (status_code, final_url, html)."""
    time.sleep(random.uniform(*PAUSE_RANGE))
    resp = session.get(url, timeout=25, allow_redirects=True)
    return resp.status_code, resp.url, resp.text


def detect_block(status: int, html: str) -> str | None:
    """Detecta señales de WAF, CAPTCHA o bloqueo."""
    low = html.lower()
    if status in (403, 429, 503):
        return f"HTTP {status}"
    for marker in ("captcha", "cf-browser-verification", "attention required", "access denied", "datadome"):
        if marker in low and len(html) < 50000:
            return f"Marker '{marker}' (len={len(html)})"
    return None


def extract_select_options(html: str, select_name: str) -> list[tuple[str, str]]:
    """Extrae pares (value, label) de un <select name='...'>."""
    m = re.search(
        rf'<select[^>]+name="{re.escape(select_name)}"[^>]*>(.*?)</select>',
        html,
        flags=re.S | re.I,
    )
    if not m:
        return []
    opts = re.findall(r'<option[^>]+value="([^"]*)"[^>]*>(.*?)</option>', m.group(1), flags=re.S | re.I)
    return [(val.strip(), re.sub(r"\s+", " ", unescape(lbl)).strip()) for val, lbl in opts]


def parse_tables(html: str) -> list[list[list[str]]]:
    p = SimpleTableParser()
    p.feed(html)
    return p.tables


def discover_chile_competitions(session: requests.Session) -> list[dict[str, str]]:
    """Lista las competiciones de Chile en Transfermarkt para confirmar códigos exactos."""
    url = f"{BASE_URL}/wettbewerbe/national/wettbewerbe/33"
    status, final_url, html = polite_get(session, url)
    block = detect_block(status, html)
    print(f"[DISCOVER] {url} -> HTTP {status} (final: {final_url}) block={block}")
    if block:
        return []
    matches = re.findall(
        r'href="(/[^"]+/startseite/wettbewerb/([A-Za-z0-9]+))"\s*title="([^"]+)"',
        html,
    )
    seen: set[str] = set()
    comps: list[dict[str, str]] = []
    for href, code, title in matches:
        if code not in seen:
            seen.add(code)
            comps.append({"code": code, "title": unescape(title), "href": href})
    return comps


def audit_season_overview(session: requests.Session, slug: str, code: str, season_id: str) -> dict[str, Any]:
    """Audita clubes y valor de plantel en startseite para una temporada."""
    url = f"{BASE_URL}/{slug}/startseite/wettbewerb/{code}/plus/?saison_id={season_id}"
    status, final_url, html = polite_get(session, url)
    block = detect_block(status, html)
    if block:
        return {"season_id": season_id, "status": status, "block": block}

    # Extraer valores de mercado de la tabla 'items'
    m = re.search(r'<table class="items">(.*?)</table>', html, flags=re.S)
    clubs = 0
    clubs_with_mv = 0
    total_mv_sample: list[str] = []
    if m:
        rows = re.findall(r'<tr class="(?:odd|even)">(.*?)</tr>', m.group(1), flags=re.S)
        clubs = len(rows)
        for row in rows:
            # Valores monetarios como €12.50m o €850k
            mvs = re.findall(r'€[\d.,]+[mk]?', row)
            if mvs:
                clubs_with_mv += 1
                if len(total_mv_sample) < 2:
                    total_mv_sample.append(mvs[-1])

    return {
        "season_id": season_id,
        "status": status,
        "clubs": clubs,
        "clubs_with_mv": clubs_with_mv,
        "mv_sample": total_mv_sample,
    }


def audit_season_fixtures(session: requests.Session, slug: str, code: str, season_id: str) -> dict[str, Any]:
    """Audita calendario/resultados en gesamtspielplan para una temporada."""
    url = f"{BASE_URL}/{slug}/gesamtspielplan/wettbewerb/{code}/saison_id/{season_id}"
    status, _, html = polite_get(session, url)
    block = detect_block(status, html)
    if block:
        return {"season_id": season_id, "status": status, "block": block}

    # Enlaces a spielbericht (informes de partido) y marcadores tipo 2:1
    match_reports = re.findall(r'href="(/[^"]+/index/spielbericht/(\d+))"', html)
    scores = re.findall(r'class="ergebnis-link"[^>]*>\s*(\d+:\d+)\s*<', html)
    # Fallback para marcadores si la clase cambió
    if not scores:
        scores = re.findall(r'spielbericht/\d+"[^>]*>\s*(\d+:\d+)\s*<', html)
    sample_report = match_reports[0][0] if match_reports else None
    return {
        "season_id": season_id,
        "status": status,
        "match_links": len(set(mr[1] for mr in match_reports)),
        "scores_found": len(scores),
        "sample_report": sample_report,
    }


def audit_season_attendance(session: requests.Session, slug: str, code: str, season_id: str) -> dict[str, Any]:
    """Audita asistencia en besucherzahlen para una temporada."""
    url = f"{BASE_URL}/{slug}/besucherzahlen/wettbewerb/{code}/plus/?saison_id={season_id}"
    status, _, html = polite_get(session, url)
    block = detect_block(status, html)
    if block:
        return {"season_id": season_id, "status": status, "block": block}

    # Extraer resumen de partidos con asistencia / total partidos en tabla principal
    m = re.search(r'<table class="items">(.*?)</table>', html, flags=re.S)
    clubs_listed = 0
    clubs_with_att = 0
    matches_reported = 0
    if m:
        rows = re.findall(r'<tr class="(?:odd|even)">(.*?)</tr>', m.group(1), flags=re.S)
        clubs_listed = len(rows)
        for row in rows:
            cells = [
                re.sub(r"<[^>]+>", "", unescape(c)).strip()
                for c in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)
            ]
            # En besucherzahlen/plus: última columna suele ser promedio, penúltima partidos con dato, etc.
            numeric_cells = [c for c in cells if re.fullmatch(r"[\d.,]+", c)]
            if len(numeric_cells) >= 2:
                # Si alguna celda de asistencia total/promedio > 0
                vals = [int(re.sub(r"[^\d]", "", c)) for c in numeric_cells[-3:]]
                if any(v > 0 for v in vals):
                    clubs_with_att += 1
            # Buscar columna "Matches" (número pequeño de partidos con asistencia registrada)
            for c in cells:
                if re.fullmatch(r"\d{1,2}", c):
                    val = int(c)
                    if 1 <= val <= 35:
                        matches_reported += val
                        break

    # También buscar texto global "Matches: X" o resumen tfoot
    tfoot_m = re.search(r"<tfoot>(.*?)</tfoot>", html, flags=re.S)
    tfoot_text = ""
    if tfoot_m:
        tfoot_text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", unescape(tfoot_m.group(1)))).strip()

    return {
        "season_id": season_id,
        "status": status,
        "clubs_listed": clubs_listed,
        "clubs_with_att": clubs_with_att,
        "tfoot_summary": tfoot_text[:160],
    }


def audit_sample_match_report(session: requests.Session, report_href: str) -> dict[str, Any]:
    """Inspecciona un spielbericht para verificar estadio y asistencia a nivel partido."""
    url = f"{BASE_URL}{report_href}"
    status, _, html = polite_get(session, url)
    block = detect_block(status, html)
    if block:
        return {"url": url, "status": status, "block": block}

    stadium_m = re.search(r'/stadion/verein/\d+[^>]*>([^<]+)<', html)
    att_m = re.search(r'Attendance:\s*<strong>([^<]+)</strong>', html, flags=re.I)
    if not att_m:
        att_m = re.search(r'Attendance:\s*([\d.,]+)', html, flags=re.I)
    date_m = re.search(r'/datum/(\d{4}-\d{2}-\d{2})', html)
    return {
        "url": url,
        "status": status,
        "date": date_m.group(1) if date_m else None,
        "stadium": unescape(stadium_m.group(1)).strip() if stadium_m else None,
        "attendance": unescape(att_m.group(1)).strip() if att_m else None,
    }


def audit_historical_mv_date(session: requests.Session, slug: str, code: str, stichtag: str) -> dict[str, Any]:
    """Verifica si Transfermarkt entrega valor histórico de plantel para una fecha exacta."""
    url = f"{BASE_URL}/{slug}/marktwerteverein/wettbewerb/{code}/plus/?stichtag={stichtag}"
    status, _, html = polite_get(session, url)
    block = detect_block(status, html)
    if block:
        return {"stichtag": stichtag, "status": status, "block": block}
    dates = extract_select_options(html, "stichtag")
    m = re.search(r'<table class="items">(.*?)</table>', html, flags=re.S)
    rows_count = 0
    rows_with_mv = 0
    if m:
        rows = re.findall(r'<tr class="(?:odd|even)">(.*?)</tr>', m.group(1), flags=re.S)
        rows_count = len(rows)
        for row in rows:
            if re.search(r'€[\d.,]+[mk]?', row):
                rows_with_mv += 1
    return {
        "stichtag": stichtag,
        "status": status,
        "available_dates_count": len(dates),
        "earliest_date": dates[-1][0] if dates else None,
        "latest_date": dates[0][0] if dates else None,
        "clubs_in_table": rows_count,
        "clubs_with_mv": rows_with_mv,
    }


def run_audit() -> dict[str, Any]:
    session = requests.Session()
    session.headers.update(HEADERS)

    results: dict[str, Any] = {"competitions": [], "audits": {}}

    comps = discover_chile_competitions(session)
    results["competitions"] = comps
    print("Competiciones descubiertas en Chile:", comps[:8])

    # Identificar Primera División y Primera B
    targets: list[tuple[str, str, str]] = []
    for c in comps:
        code = c["code"]
        slug = c["href"].strip("/").split("/")[0]
        if code in ("CLPD", "CL2B"):
            targets.append((c["title"], slug, code))
    if not targets:
        # Fallback por si los códigos cambian
        targets = [
            ("Primera División de Chile", "primera-division-de-chile", "CLPD"),
            ("Primera B de Chile", "primera-b", "CL2B"),
        ]

    for name, slug, code in targets:
        print(f"\n================ {name} ({code}) ================")
        status, final_url, html = polite_get(
            session, f"{BASE_URL}/{slug}/startseite/wettbewerb/{code}"
        )
        block = detect_block(status, html)
        if block:
            print(f"BLOQUEADO: {block}")
            results["audits"][code] = {"name": name, "block": block}
            continue

        seasons = extract_select_options(html, "saison_id")
        # Filtrar temporadas 2015..2026 (saison_id numéricos)
        target_seasons = [
            (sid, lbl)
            for sid, lbl in seasons
            if sid.isdigit() and 2015 <= int(sid) <= 2026
        ]
        print(f"Temporadas disponibles (2015-2026): {target_seasons}")

        comp_audit: dict[str, Any] = {
            "name": name,
            "slug": slug,
            "final_url": final_url,
            "seasons_found": target_seasons,
            "by_season": {},
            "historical_mv_check": {},
        }

        # Auditar cada temporada (de más antigua a más reciente)
        for sid, lbl in sorted(target_seasons, key=lambda x: int(x[0])):
            ov = audit_season_overview(session, slug, code, sid)
            fx = audit_season_fixtures(session, slug, code, sid)
            att = audit_season_attendance(session, slug, code, sid)
            sample_match = None
            if fx.get("sample_report"):
                sample_match = audit_sample_match_report(session, fx["sample_report"])
            comp_audit["by_season"][sid] = {
                "label": lbl,
                "overview": ov,
                "fixtures": fx,
                "attendance": att,
                "sample_match": sample_match,
            }
            print(
                f"  [{sid} / {lbl}] clubs={ov.get('clubs')} mv={ov.get('clubs_with_mv')} | "
                f"matches={fx.get('match_links')} scores={fx.get('scores_found')} | "
                f"att_clubs={att.get('clubs_with_att')}/{att.get('clubs_listed')} | "
                f"sample_stadium={sample_match.get('stadium') if sample_match else None} "
                f"sample_att={sample_match.get('attendance') if sample_match else None}"
            )

        # Verificar valor histórico por fecha exacta (stichtag) en 3 fechas clave
        for dt in ("2016-02-01", "2020-02-01", "2025-02-01"):
            hmv = audit_historical_mv_date(session, slug, code, dt)
            comp_audit["historical_mv_check"][dt] = hmv
            print(
                f"  [MV stichtag={dt}] status={hmv.get('status')} "
                f"clubs_with_mv={hmv.get('clubs_with_mv')}/{hmv.get('clubs_in_table')} "
                f"range={hmv.get('earliest_date')}..{hmv.get('latest_date')}"
            )

        results["audits"][code] = comp_audit

    out_path = Path(__file__).resolve().parent / "audit_transfermarkt_results.json"
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nResultados guardados en: {out_path}")
    return results


if __name__ == "__main__":
    run_audit()
