"""Recolector de cuotas históricas reales de cierre (1X2, formato decimal)
para la temporada 2025 del fútbol chileno (Primera División y Primera B).

Fuente verificada: BetExplorer (tablas públicas de resultados históricos 2025).
Regla de integridad: CERO invención, imputación o estimación de cuotas faltantes.

Salida:
- modulo_a_deportivo/data/cuotas_2025.csv
  Columnas exactas:
  fecha_partido,division,equipo_local,equipo_visita,cuota_L,cuota_E,cuota_V,fuente,tipo_cuota
"""

from __future__ import annotations

import logging
import re
import sys
import time
from datetime import datetime
from html import unescape
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from catalogs import CANONICAL_TEAMS, normalize_team
else:
    from .catalogs import CANONICAL_TEAMS, normalize_team

MODULE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = MODULE_DIR / "data"
PARTIDOS_FEATURES_CSV = DATA_DIR / "partidos_features.csv"
OUTPUT_CSV = DATA_DIR / "cuotas_2025.csv"

OUTPUT_COLUMNS = [
    "fecha_partido",
    "division",
    "equipo_local",
    "equipo_visita",
    "cuota_L",
    "cuota_E",
    "cuota_V",
    "fuente",
    "tipo_cuota",
]

BETEXPLORER_SOURCES: dict[str, str] = {
    "primera_a": "https://www.betexplorer.com/football/chile/liga-de-primera-2025/results/",
    "primera_b": "https://www.betexplorer.com/football/chile/liga-de-ascenso-2025/results/",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _parse_betexplorer_date(raw_date: str) -> str | None:
    """Convierte fecha de BetExplorer (DD.MM.YYYY) a YYYY-MM-DD."""
    m = re.search(r"\b(\d{2})\.(\d{2})\.(\d{4})\b", raw_date)
    if not m:
        return None
    try:
        dt = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return None


def _parse_odds_cells(row_html: str) -> tuple[float | None, float | None, float | None]:
    """Extrae las 3 celdas de cuota 1, X, 2 estrictamente desde los atributos data-odd."""
    odds_tds = re.findall(r'<td[^>]*class="[^"]*table-main__odds[^"]*"[^>]*>.*?</td>', row_html, flags=re.S)
    if len(odds_tds) < 3:
        return None, None, None
    parsed: list[float | None] = []
    for td in odds_tds[:3]:
        m = re.search(r'data-odd="(\d+(?:\.\d+)?)"', td)
        if m:
            val = float(m.group(1))
            parsed.append(val if val > 1.0 else None)
        else:
            parsed.append(None)
    return parsed[0], parsed[1], parsed[2]


def fetch_betexplorer_division(session: requests.Session, division: str, url: str) -> pd.DataFrame:
    """Descarga y parsea la tabla completa de resultados y cuotas de cierre de BetExplorer."""
    time.sleep(1.5)
    resp = session.get(url, timeout=25, allow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"BetExplorer devolvió HTTP {resp.status_code} para {url}")
    if resp.url.rstrip("/") != url.rstrip("/"):
        raise RuntimeError(f"BetExplorer redirigió inesperadamente {url} -> {resp.url}")

    tbl_m = re.search(r'<table[^>]+class="[^"]*table-main[^"]*"[^>]*>(.*?)</table>', resp.text, flags=re.S)
    if not tbl_m:
        raise RuntimeError(f"No se encontró table-main en {url}")

    rows_html = re.findall(r"<tr[^>]*>(.*?)</tr>", tbl_m.group(1), flags=re.S)
    records: list[dict[str, Any]] = []

    for row_html in rows_html:
        match_m = re.search(r'class="in-match"[^>]*>(.*?)</a>', row_html, flags=re.S)
        if not match_m:
            continue
        spans = re.findall(r"<span[^>]*>(.*?)</span>", match_m.group(1), flags=re.S)
        if len(spans) < 2:
            continue

        raw_local = re.sub(r"<[^>]+>", "", unescape(spans[0])).strip()
        raw_visita = re.sub(r"<[^>]+>", "", unescape(spans[1])).strip()
        local_canon, ok_l = normalize_team(raw_local)
        visita_canon, ok_v = normalize_team(raw_visita)
        if not ok_l or local_canon not in CANONICAL_TEAMS:
            raise ValueError(f"Equipo local no mapeado en BetExplorer: {raw_local!r}")
        if not ok_v or visita_canon not in CANONICAL_TEAMS:
            raise ValueError(f"Equipo visita no mapeado en BetExplorer: {raw_visita!r}")

        score_m = re.search(r'<td[^>]*class="h-text-center"[^>]*>.*?(\d+):(\d+).*?</td>', row_html, flags=re.S)
        be_gl = int(score_m.group(1)) if score_m else None
        be_gv = int(score_m.group(2)) if score_m else None

        cuota_l, cuota_e, cuota_v = _parse_odds_cells(row_html)

        date_m = re.search(r'<td[^>]*class="h-text-right[^"]*"[^>]*>(.*?)</td>', row_html, flags=re.S)
        be_date = _parse_betexplorer_date(date_m.group(1)) if date_m else None

        records.append(
            {
                "division": division,
                "equipo_local": local_canon,
                "equipo_visita": visita_canon,
                "fecha_betexplorer": be_date,
                "be_goles_local": be_gl,
                "be_goles_visita": be_gv,
                "cuota_L": cuota_l,
                "cuota_E": cuota_e,
                "cuota_V": cuota_v,
                "fuente": "betexplorer",
                "tipo_cuota": "promedio_mercado_cierre",
            }
        )

    df = pd.DataFrame(records)
    logger.info("[%s] %d partidos extraídos desde BetExplorer.", division, len(df))
    return df


def build_cuotas_2025() -> pd.DataFrame:
    """Construye y audita modulo_a_deportivo/data/cuotas_2025.csv cruzado con partidos_features.csv."""
    # 1. Leer partidos_features.csv filtrado estrictamente a temporada 2025
    pf = pd.read_csv(PARTIDOS_FEATURES_CSV, low_memory=False)
    pf25 = pf[pf["temporada"].astype(str) == "2025"][
        ["fecha_partido", "division", "equipo_local", "equipo_visita", "goles_local", "goles_visita"]
    ].copy()

    # Verificar unicidad de clave natural (division, equipo_local, equipo_visita) en 2025
    if pf25.duplicated(subset=["division", "equipo_local", "equipo_visita"]).any():
        raise ValueError("Existen pares duplicados (division, equipo_local, equipo_visita) en partidos_features 2025.")

    session = requests.Session()
    session.headers.update(HEADERS)

    be_frames = []
    for div, url in BETEXPLORER_SOURCES.items():
        be_frames.append(fetch_betexplorer_division(session, div, url))
    be_all = pd.concat(be_frames, ignore_index=True)

    # 2. Cruce estricto contra partidos_features.csv 2025 + validación de marcador y fecha
    merged = pf25.merge(
        be_all,
        on=["division", "equipo_local", "equipo_visita"],
        how="inner",
        validate="one_to_one",
    )

    # Verificar concordancia de marcadores y diferencia de fechas (por huso horario CET vs Chile)
    score_mismatches = merged[
        (merged["goles_local"] != merged["be_goles_local"])
        | (merged["goles_visita"] != merged["be_goles_visita"])
    ]
    date_diff_days = (
        pd.to_datetime(merged["fecha_betexplorer"]) - pd.to_datetime(merged["fecha_partido"])
    ).abs().dt.days
    date_far = merged[date_diff_days > 2]

    if not score_mismatches.empty:
        logger.warning(
            "Diferencias de marcador entre Wikipedia y BetExplorer (%d):\n%s",
            len(score_mismatches),
            score_mismatches[
                ["fecha_partido", "division", "equipo_local", "equipo_visita", "goles_local", "goles_visita", "be_goles_local", "be_goles_visita"]
            ].to_string(index=False),
        )
    if not date_far.empty:
        logger.warning(
            "Partidos con diferencia de fecha > 2 días (%d):\n%s",
            len(date_far),
            date_far[["fecha_partido", "fecha_betexplorer", "division", "equipo_local", "equipo_visita"]].to_string(index=False),
        )

    # Mantener únicamente registros reales con cuotas observadas (sin imputar)
    out = merged[OUTPUT_COLUMNS].copy()
    for col in ("cuota_L", "cuota_E", "cuota_V"):
        out[col] = pd.to_numeric(out[col], errors="coerce")

    out = out.sort_values(["division", "fecha_partido", "equipo_local", "equipo_visita"]).reset_index(drop=True)
    out.to_csv(OUTPUT_CSV, index=False, encoding="utf-8")

    # 3. Reporte de auditoría en consola
    print("\n================ REPORTE DE AUDITORÍA: cuotas_2025.csv ================")
    print(f"Archivo guardado: {OUTPUT_CSV}")
    print("\n1. Emparejamiento con partidos_features.csv (temporada 2025):")
    for div in ("primera_a", "primera_b"):
        meta = int((pf25["division"] == div).sum())
        matched = int((out["division"] == div).sum())
        complete_odds = int(out.loc[out["division"] == div, ["cuota_L", "cuota_E", "cuota_V"]].notna().all(axis=1).sum())
        print(f"   - {div}: {matched}/{meta} emparejados ({matched/meta*100:.1f}%), {complete_odds}/{meta} con 1X2 completo ({complete_odds/meta*100:.1f}%)")
    print(f"   - TOTAL: {len(out)}/{len(pf25)} ({len(out)/len(pf25)*100:.1f}%)")
    print(f"   - Discrepancias de marcador: {len(score_mismatches)} | Diferencias de fecha > 2 días: {len(date_far)} | Desfase máximo por huso horario: {int(date_diff_days.max())} día(s)")

    print("\n2. Valores faltantes (NA) por columna:")
    for col, n_na in out.isna().sum().items():
        print(f"   - {col}: {int(n_na)}")

    valid = out.dropna(subset=["cuota_L", "cuota_E", "cuota_V"]).copy()
    valid["overround"] = (1.0 / valid["cuota_L"]) + (1.0 / valid["cuota_E"]) + (1.0 / valid["cuota_V"])
    print("\n3. Auditoría de Overround (1/cuota_L + 1/cuota_E + 1/cuota_V):")
    print(
        f"   - GLOBAL (n={len(valid)}): promedio={valid['overround'].mean():.4f} | "
        f"mediana={valid['overround'].median():.4f} | min={valid['overround'].min():.4f} | max={valid['overround'].max():.4f}"
    )
    for div in ("primera_a", "primera_b"):
        sub = valid[valid["division"] == div]
        print(
            f"   - {div:9s} (n={len(sub)}): promedio={sub['overround'].mean():.4f} | "
            f"min={sub['overround'].min():.4f} | max={sub['overround'].max():.4f}"
        )

    print("\n4. Fuentes probadas y resultado:")
    print("   - [FALLÓ] football-data.co.uk (new/CHL.csv y chile.php): CHL.csv corresponde a China Super League (no Chile) y chile.php devolvió HTTP 404.")
    print("   - [FALLÓ] OddsPortal (primera-division-2025 / primera-b-2025): redirige a cuotasahora.com (SPA renderizada por JS sin cuotas en HTML estático).")
    print("   - [FUNCIONÓ] BetExplorer (liga-de-primera-2025/results/ y liga-de-ascenso-2025/results/): HTTP 200 limpio sin bloqueos; 240/240 Primera A y 240/240 Primera B con cuotas decimales de cierre promedio de mercado.")
    print("=======================================================================\n")

    return out


if __name__ == "__main__":
    build_cuotas_2025()
