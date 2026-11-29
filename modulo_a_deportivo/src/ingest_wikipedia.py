"""Extractor de partidos de Primera División y Primera B de Chile (2016-2026)
desde la API oficial de MediaWiki de Wikipedia en español.

Genera:
- modulo_a_deportivo/data/partidos_chile_2016_2026.parquet
- modulo_a_deportivo/data/partidos_chile_2016_2026.csv
"""

from __future__ import annotations

import logging
import re
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import requests

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from catalogs import normalize_stadium, normalize_team
else:
    from .catalogs import normalize_stadium, normalize_team

MODULE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = MODULE_DIR / "data"
CACHE_DIR = MODULE_DIR / ".wiki_cache"
OUTPUT_PARQUET = DATA_DIR / "partidos_chile_2016_2026.parquet"
OUTPUT_CSV = DATA_DIR / "partidos_chile_2016_2026.csv"

WIKI_API = "https://es.wikipedia.org/w/api.php"
WIKI_HEADERS = {
    "User-Agent": (
        "ObservatorioFutbolChileno/1.0 "
        "(https://github.com/danilinhojofrao/observatorio-futbol-chileno) "
        "python-requests"
    ),
    "Accept": "application/json",
}
REQUEST_PAUSE_SECONDS = 1.5

EXPECTED_COLUMNS = [
    "temporada",
    "torneo",
    "division",
    "jornada",
    "fecha_partido",
    "equipo_local",
    "equipo_visita",
    "goles_local",
    "goles_visita",
    "estadio",
    "asistencia",
    "sin_publico",
    "arbitro",
]

MONTHS_ES: dict[str, int] = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TournamentSpec:
    temporada: str
    torneo: str
    division: str  # "primera_a" | "primera_b"
    wiki_title: str
    default_year: int


TOURNAMENTS: list[TournamentSpec] = [
    # --- Primera División / Liga de Primera (2016-2026) ---
    TournamentSpec("2016-17", "Apertura 2016", "primera_a", "Anexo:Torneo Apertura 2016 (Chile) - Detalle de resultados", 2016),
    TournamentSpec("2016-17", "Clausura 2017", "primera_a", "Anexo:Torneo Clausura 2017 (Chile) - Detalle de resultados", 2017),
    TournamentSpec("2017", "Transición 2017", "primera_a", "Anexo:Torneo Transición 2017 (Chile) - Detalle de resultados", 2017),
    TournamentSpec("2018", "Primera División 2018", "primera_a", "Anexo:Primera División de Chile 2018 - Detalle de resultados", 2018),
    TournamentSpec("2019", "Primera División 2019", "primera_a", "Anexo:Primera División de Chile 2019 - Detalle de resultados", 2019),
    TournamentSpec("2020", "Primera División 2020", "primera_a", "Anexo:Primera División de Chile 2020 - Detalle de resultados", 2020),
    TournamentSpec("2021", "Primera División 2021", "primera_a", "Anexo:Primera División de Chile 2021 - Detalle de resultados", 2021),
    TournamentSpec("2022", "Primera División 2022", "primera_a", "Anexo:Primera División de Chile 2022 - Detalle de resultados", 2022),
    TournamentSpec("2023", "Primera División 2023", "primera_a", "Anexo:Primera División de Chile 2023 - Detalle de resultados", 2023),
    TournamentSpec("2024", "Primera División 2024", "primera_a", "Anexo:Primera División de Chile 2024 - Detalle de resultados", 2024),
    TournamentSpec("2025", "Liga de Primera 2025", "primera_a", "Anexo:Liga de Primera 2025 - Detalle de resultados", 2025),
    TournamentSpec("2026", "Liga de Primera 2026", "primera_a", "Anexo:Liga de Primera 2026 - Detalle de resultados", 2026),
    # --- Primera B / Liga de Ascenso (2016-2026) ---
    TournamentSpec("2016-17", "Primera B 2016-17", "primera_b", "Anexo:Primera B de Chile 2016-2017 - Resultados de la Fase Regular", 2016),
    TournamentSpec("2017", "Transición Primera B 2017", "primera_b", "Anexo:Primera B de Chile 2017 - Detalle de resultados", 2017),
    TournamentSpec("2018", "Primera B 2018", "primera_b", "Anexo:Primera B de Chile 2018 - Detalle de resultados", 2018),
    TournamentSpec("2019", "Primera B 2019", "primera_b", "Anexo:Primera B de Chile 2019 - Detalle de resultados", 2019),
    TournamentSpec("2020", "Primera B 2020", "primera_b", "Anexo:Primera B de Chile 2020 - Detalle de resultados", 2020),
    TournamentSpec("2021", "Primera B 2021", "primera_b", "Anexo:Primera B de Chile 2021 - Detalle de resultados", 2021),
    TournamentSpec("2022", "Primera B 2022", "primera_b", "Anexo:Primera B de Chile 2022 - Detalle de resultados", 2022),
    TournamentSpec("2023", "Primera B 2023", "primera_b", "Anexo:Primera B de Chile 2023 - Detalle de resultados", 2023),
    TournamentSpec("2024", "Primera B 2024", "primera_b", "Anexo:Primera B de Chile 2024 - Detalle de resultados", 2024),
    TournamentSpec("2025", "Liga de Ascenso 2025", "primera_b", "Anexo:Liga de Ascenso de Chile 2025 - Detalle de resultados", 2025),
    TournamentSpec("2026", "Liga de Ascenso 2026", "primera_b", "Anexo:Liga de Ascenso de Chile 2026 - Detalle de resultados", 2026),
]


def _cache_path_for(title: str) -> Path:
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("_")
    return CACHE_DIR / f"{safe_name}.wiki"


def fetch_wikitext(
    session: requests.Session,
    title: str,
    *,
    use_cache: bool = True,
    max_attempts: int = 6,
) -> str:
    """Descarga el wikitexto de una página de Wikipedia ES con pausa respetuosa,
    backoff exponencial ante HTTP 429 y caché local opcional.
    """
    cache_file = _cache_path_for(title)
    if use_cache and cache_file.exists() and cache_file.stat().st_size > 0:
        return cache_file.read_text(encoding="utf-8")

    for attempt in range(max_attempts):
        if attempt == 0:
            time.sleep(REQUEST_PAUSE_SECONDS)
        resp = session.get(
            WIKI_API,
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
            timeout=25,
        )
        if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
            pages = resp.json().get("query", {}).get("pages", [])
            if not pages or pages[0].get("missing"):
                raise ValueError(f"Página no encontrada en Wikipedia: {title}")
            content = pages[0]["revisions"][0]["slots"]["main"]["content"]
            if use_cache:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(content, encoding="utf-8")
            return content

        retry_after_hdr = resp.headers.get("Retry-After")
        if retry_after_hdr and retry_after_hdr.isdigit():
            wait_s = float(retry_after_hdr) + 1.0
        else:
            wait_s = min(60.0, 8.0 * (2**attempt))
        logger.warning(
            "Respuesta HTTP %s para '%s' (intento %d/%d). Esperando %.1f s...",
            resp.status_code,
            title,
            attempt + 1,
            max_attempts,
            wait_s,
        )
        time.sleep(wait_s)
    raise RuntimeError(f"No se pudo descargar wikitexto para '{title}'.")


def strip_refs_and_comments(text: str) -> str:
    """Elimina comentarios HTML, etiquetas <ref> y plantillas {{refn|...}}/{{efn|...}}."""
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    cleaned = re.sub(r"<ref\b[^>]*/>", "", cleaned, flags=re.I)
    cleaned = re.sub(r"<ref\b[^>]*>.*?</ref>", "", cleaned, flags=re.I | re.S)
    # Eliminar plantillas de nota al pie balanceadas {{refn|...}}, {{efn|...}}, {{nota|...}}
    cleaned = _remove_named_templates(cleaned, {"refn", "efn", "nota", "fn"})
    return cleaned


def _remove_named_templates(text: str, names: set[str]) -> str:
    """Remueve plantillas balanceadas {{name|...}} cuyos nombres estén en `names`."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i : i + 2] == "{{":
            # Inspeccionar nombre de plantilla
            j = i + 2
            while j < n and text[j] in " \t\n":
                j += 1
            k = j
            while k < n and text[k] not in "|}\n":
                k += 1
            tpl_name = text[j:k].strip().lower()
            if tpl_name in names:
                depth = 1
                pos = i + 2
                while pos < n and depth > 0:
                    if text[pos : pos + 2] == "{{":
                        depth += 1
                        pos += 2
                    elif text[pos : pos + 2] == "}}":
                        depth -= 1
                        pos += 2
                    else:
                        pos += 1
                i = pos
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def remove_file_links(text: str) -> str:
    """Elimina enlaces de archivos/imágenes [[Archivo:...]] / [[File:...]] / [[Imagen:...]]."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i : i + 2] == "[[":
            prefix = text[i + 2 : i + 12].lower()
            if prefix.startswith(("archivo:", "file:", "imagen:", "image:")):
                depth = 1
                pos = i + 2
                while pos < n and depth > 0:
                    if text[pos : pos + 2] == "[[":
                        depth += 1
                        pos += 2
                    elif text[pos : pos + 2] == "]]":
                        depth -= 1
                        pos += 2
                    else:
                        pos += 1
                i = pos
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def extract_first_wikilink_target(text: str) -> str | None:
    """Extrae el artículo destino del primer wikilink no-archivo en un campo."""
    cleaned = remove_file_links(strip_refs_and_comments(text))
    m = re.search(r"\[\[([^|\]]+)(?:\|[^\]]+)?\]\]", cleaned)
    if not m:
        return None
    target = m.group(1).strip()
    if "#" in target:
        target = target.split("#", 1)[0].strip()
    return target or None


def clean_wikilink_text(text: str) -> str:
    """Convierte wikitexto en texto plano limpio (conservando el label visible de wikilinks)."""
    cleaned = strip_refs_and_comments(text)
    cleaned = remove_file_links(cleaned)
    # Reemplazar [[Destino|Texto]] -> Texto y [[Destino]] -> Destino
    cleaned = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", cleaned)
    cleaned = re.sub(r"\[\[([^\]]+)\]\]", r"\1", cleaned)
    # Quitar plantillas residuales simples como {{nowrap|...}} o {{small|...}}
    cleaned = re.sub(r"\{\{(?:nowrap|small|abbr|bandera2?)\|([^|}]+)(?:\|[^}]*)?\}\}", r"\1", cleaned, flags=re.I)
    # Quitar etiquetas HTML y formato wiki (negritas/cursivas)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = cleaned.replace("'''", "").replace("''", "")
    cleaned = cleaned.replace("&nbsp;", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def extract_match_templates(wikitext: str) -> list[tuple[str | None, dict[str, str]]]:
    """Recorre el wikitexto en orden secuencial, rastreando la jornada actual y
    extrayendo cada plantilla {{Partido ...}} / {{partidos ...}} con llaves balanceadas.
    """
    results: list[tuple[str | None, dict[str, str]]] = []
    current_jornada: str | None = None

    i = 0
    n = len(wikitext)
    while i < n:
        # Detectar encabezados de jornada: === Fecha 1 ===, ==== Fecha 12 ====, === Liguilla ===, etc.
        if (i == 0 or wikitext[i - 1] == "\n") and wikitext[i] == "=":
            eol = wikitext.find("\n", i)
            if eol == -1:
                eol = n
            line = wikitext[i:eol].strip()
            hm = re.match(r"^={2,5}\s*(.*?)\s*={2,5}$", line)
            if hm:
                heading = clean_wikilink_text(hm.group(1))
                # Actualizar jornada solo si parece una fecha/jornada/fase de juego
                if re.search(r"\b(fecha|jornada|final|semifinal|cuartos|definici|promoci|liguilla|play-?off)\b", heading, flags=re.I):
                    current_jornada = heading
            i = eol + 1
            continue

        # Detectar inicio de plantilla {{Partido ...}} o {{partidos ...}}
        if wikitext[i : i + 2] == "{{":
            j = i + 2
            while j < n and wikitext[j] in " \t\n":
                j += 1
            k = j
            while k < n and wikitext[k] not in "|}\n":
                k += 1
            tpl_name = wikitext[j:k].strip().lower()
            if tpl_name in ("partido", "partidos"):
                depth = 1
                pos = i + 2
                while pos < n and depth > 0:
                    if wikitext[pos : pos + 2] == "{{":
                        depth += 1
                        pos += 2
                    elif wikitext[pos : pos + 2] == "}}":
                        depth -= 1
                        pos += 2
                    else:
                        pos += 1
                body = wikitext[k : pos - 2]
                params = parse_template_params(body)
                results.append((current_jornada, params))
                i = pos
                continue
        i += 1

    return results


def parse_template_params(body: str) -> dict[str, str]:
    """Divide parámetros `|clave = valor` respetando `{{...}}` y `[[...]]` anidados."""
    parts: list[str] = []
    cur: list[str] = []
    brace_depth = 0
    bracket_depth = 0
    i = 0
    n = len(body)
    while i < n:
        two = body[i : i + 2]
        if two == "{{":
            brace_depth += 1
            cur.append(two)
            i += 2
        elif two == "}}" and brace_depth > 0:
            brace_depth -= 1
            cur.append(two)
            i += 2
        elif two == "[[":
            bracket_depth += 1
            cur.append(two)
            i += 2
        elif two == "]]" and bracket_depth > 0:
            bracket_depth -= 1
            cur.append(two)
            i += 2
        elif body[i] == "|" and brace_depth == 0 and bracket_depth == 0:
            parts.append("".join(cur))
            cur = []
            i += 1
        else:
            cur.append(body[i])
            i += 1
    if cur:
        parts.append("".join(cur))

    params: dict[str, str] = {}
    for part in parts:
        if "=" not in part:
            continue
        key, val = part.split("=", 1)
        params[key.strip().lower()] = val.strip()
    return params


def parse_fecha_iso(raw_fecha: str, default_year: int) -> str | None:
    """Parsea formatos {{fecha|DD|MM|YYYY}}, {{fecha|DD|MM|YY}} o '29 de julio de 2016' a YYYY-MM-DD."""
    if not raw_fecha:
        return None
    cleaned = strip_refs_and_comments(raw_fecha)

    # 1. Plantilla {{fecha|D|M|Y}} o {{fecha|D|mes|YY}}
    m_tpl = re.search(r"\{\{\s*fecha\s*\|\s*(\d{1,2})\s*\|\s*([^|}]+?)\s*\|\s*(\d{2,4})", cleaned, flags=re.I)
    if m_tpl:
        day = int(m_tpl.group(1))
        month_raw = m_tpl.group(2).strip().lower()
        year = int(m_tpl.group(3))
        if year < 100:
            year += 2000
        month = int(month_raw) if month_raw.isdigit() else MONTHS_ES.get(month_raw)
        if month:
            try:
                return date(year, month, day).isoformat()
            except ValueError:
                return None

    # 2. Texto español: "29 de julio de 2016" o "29 de julio"
    text = clean_wikilink_text(cleaned).lower()
    m_es = re.search(
        r"(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+de(?:l)?\s+(\d{4}))?",
        text,
        flags=re.I,
    )
    if m_es:
        day = int(m_es.group(1))
        month_name = m_es.group(2).strip().lower()
        year = int(m_es.group(3)) if m_es.group(3) else default_year
        month = MONTHS_ES.get(month_name)
        if month:
            try:
                return date(year, month, day).isoformat()
            except ValueError:
                return None

    # 3. Formato YYYY-MM-DD o DD/MM/YYYY
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).isoformat()
        except ValueError:
            return None

    m_dmy = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text)
    if m_dmy:
        try:
            return date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1))).isoformat()
        except ValueError:
            return None

    # 4. Fallback: si el campo dice Suspendido/Cancelado con nota {{refn}} indicando fecha del suceso
    if re.search(r"suspendido|cancelado", text, flags=re.I) and "refn" in raw_fecha.lower():
        note_only = re.sub(r"<ref\b[^>]*>.*?</ref>", "", raw_fecha, flags=re.I | re.S)
        m_note = re.search(
            r"(?:jugado el|suspendido el(?: pasado)?|luego para el)\s+(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+de\s+(\d{4}))?",
            note_only,
            flags=re.I,
        )
        if m_note:
            day = int(m_note.group(1))
            month = MONTHS_ES.get(m_note.group(2).strip().lower())
            year = int(m_note.group(3)) if m_note.group(3) else default_year
            if month:
                try:
                    return date(year, month, day).isoformat()
                except ValueError:
                    return None

    return None


def parse_score(raw_resultado: str) -> tuple[int | None, int | None]:
    """Extrae (goles_local, goles_visita) desde el campo resultado."""
    if not raw_resultado:
        return None, None
    text = clean_wikilink_text(raw_resultado)
    # Ignorar estados sin marcador definitivo
    if re.search(r"\b(suspendido|cancelado|postergado|por definir|no jugado)\b", text, flags=re.I):
        # Si aún así trae marcador por secretaría ej. "3:0 (w.o.)" o "0:3", igual capturamos si existe antes
        pass
    m = re.search(r"(?<!\()\b(\d{1,2})\s*[:\-–—]\s*(\d{1,2})\b", text)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


def parse_attendance(raw_asistencia: str) -> tuple[int | None, bool]:
    """Devuelve (asistencia_int_o_None, sin_publico_bool)."""
    if not raw_asistencia:
        return None, False

    raw_lower = raw_asistencia.lower()
    # Verificar notas al pie/texto explícito de puertas cerradas ANTES de limpiar refs
    explicit_closed = bool(
        re.search(
            r"sin\s+p[úu]blico|sin\s+asistencia|puertas\s+cerradas|a\s+puerta\s+cerrada|sin\s+espectadores|"
            r"no\s+alberg[óo]\s+p[úu]blico|pandemia|fase\s+[12]\b|castigo|sanci[óo]n",
            raw_lower,
        )
    )

    text = clean_wikilink_text(raw_asistencia)
    text_low = text.lower()

    if not text or text in ("-", "—", "–", "?", "s/i", "n/d", "desconocida", "por confirmar", "tbd"):
        if explicit_closed:
            return 0, True
        return None, False

    if re.search(
        r"sin\s+p[úu]blico|sin\s+asistencia|puertas\s+cerradas|a\s+puerta\s+cerrada|sin\s+espectadores",
        text_low,
    ):
        return 0, True

    # Extraer número entero (en español el punto o espacio es separador de miles: 12.345 o 12 345)
    m_num = re.search(r"\b(\d{1,3}(?:[.\s]\d{3})+|\d+)\b", text)
    if m_num:
        val = int(re.sub(r"[.\s]", "", m_num.group(1)))
        if val == 0:
            return 0, True
        return val, False

    if explicit_closed:
        return 0, True
    return None, False


def parse_arbitro(raw_refe: str) -> str | None:
    """Limpia el campo árbitro."""
    if not raw_refe:
        return None
    # Reemplazar plantilla {{lesión|MM}} por texto plano legible
    cleaned = re.sub(r"\(?\s*\{\{\s*lesi[óo]n\s*\|\s*(\d+)\s*\}\}\s*\)?", r"/ (lesión \1') ", raw_refe, flags=re.I)
    text = clean_wikilink_text(cleaned)
    text = re.sub(r"\s*\([^)]*\)\s*$", "", text).strip()
    text = re.sub(r"\s+", " ", text).strip()
    if not text or text.lower() in ("-", "—", "–", "?", "por definir", "tbd", "s/i", "n/d"):
        return None
    return text


def normalize_jornada(raw_jornada: str | None) -> str:
    """Estandariza etiquetas de jornada (ej. 'Fecha 1', 'Fecha 15')."""
    if not raw_jornada:
        return "Sin jornada"
    cleaned = re.sub(r"\s+", " ", raw_jornada).strip()
    m = re.match(r"^(?:fecha|jornada)\s*(\d+)", cleaned, flags=re.I)
    if m:
        return f"Fecha {int(m.group(1))}"
    return cleaned


def ingest_tournament(
    session: requests.Session,
    spec: TournamentSpec,
) -> tuple[list[dict[str, Any]], set[str], set[str], int]:
    """Descarga y parsea todos los partidos jugados de un torneo."""
    wikitext = fetch_wikitext(session, spec.wiki_title)
    templates = extract_match_templates(wikitext)

    rows: list[dict[str, Any]] = []
    unmapped_teams: set[str] = set()
    unmapped_stadiums: set[str] = set()
    skipped_unplayed = 0

    for raw_jornada, params in templates:
        raw_local = clean_wikilink_text(params.get("local", ""))
        raw_visita = clean_wikilink_text(params.get("visita", ""))
        if not raw_local or not raw_visita:
            continue

        goles_local, goles_visita = parse_score(params.get("resultado", ""))
        fecha_iso = parse_fecha_iso(params.get("fecha", ""), spec.default_year)

        # Omitir partidos aún no jugados / cancelados sin marcador ni fecha válida
        if goles_local is None or goles_visita is None:
            skipped_unplayed += 1
            continue

        local_canon, local_ok = normalize_team(raw_local)
        visita_canon, visita_ok = normalize_team(raw_visita)
        if not local_ok:
            unmapped_teams.add(raw_local)
        if not visita_ok:
            unmapped_teams.add(raw_visita)

        raw_estadio_field = params.get("estadio", "")
        raw_estadio = clean_wikilink_text(raw_estadio_field)
        wiki_estadio_target = extract_first_wikilink_target(raw_estadio_field)
        if raw_estadio:
            estadio_canon, estadio_ok = normalize_stadium(raw_estadio, wiki_estadio_target)
            if not estadio_ok:
                unmapped_stadiums.add(f"{raw_estadio} [link={wiki_estadio_target}]")
        else:
            estadio_canon = None

        asistencia, sin_publico = parse_attendance(params.get("asistencia", ""))
        arbitro = parse_arbitro(params.get("refe", "") or params.get("árbitro", "") or params.get("arbitro", ""))

        rows.append(
            {
                "temporada": spec.temporada,
                "torneo": spec.torneo,
                "division": spec.division,
                "jornada": normalize_jornada(raw_jornada),
                "fecha_partido": fecha_iso,
                "equipo_local": local_canon,
                "equipo_visita": visita_canon,
                "goles_local": goles_local,
                "goles_visita": goles_visita,
                "estadio": estadio_canon,
                "asistencia": asistencia,
                "sin_publico": sin_publico,
                "arbitro": arbitro,
            }
        )

    logger.info(
        "[%s | %s] %d partidos extraídos (omitidos sin resultado: %d)",
        spec.division,
        spec.torneo,
        len(rows),
        skipped_unplayed,
    )
    return rows, unmapped_teams, unmapped_stadiums, skipped_unplayed


def build_dataset() -> pd.DataFrame:
    """Ejecuta la ingesta completa 2016-2026 y guarda Parquet + CSV."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update(WIKI_HEADERS)

    all_rows: list[dict[str, Any]] = []
    all_unmapped_teams: set[str] = set()
    all_unmapped_stadiums: set[str] = set()
    total_skipped = 0

    for spec in TOURNAMENTS:
        rows, u_teams, u_stadiums, skipped = ingest_tournament(session, spec)
        all_rows.extend(rows)
        all_unmapped_teams.update(u_teams)
        all_unmapped_stadiums.update(u_stadiums)
        total_skipped += skipped

    df = pd.DataFrame(all_rows, columns=EXPECTED_COLUMNS)

    # Tipos estrictos
    df["goles_local"] = df["goles_local"].astype("int64")
    df["goles_visita"] = df["goles_visita"].astype("int64")
    df["asistencia"] = pd.array(df["asistencia"], dtype="Int64")
    df["sin_publico"] = df["sin_publico"].astype("bool")

    # Deduplicación defensiva por clave natural de partido
    before_dedup = len(df)
    df = df.drop_duplicates(
        subset=["torneo", "division", "jornada", "equipo_local", "equipo_visita"],
        keep="first",
    ).reset_index(drop=True)
    if len(df) != before_dedup:
        logger.warning("Se eliminaron %d filas duplicadas.", before_dedup - len(df))

    # Orden determinístico
    df = df.sort_values(
        ["division", "temporada", "torneo", "fecha_partido", "equipo_local", "equipo_visita"],
        na_position="last",
    ).reset_index(drop=True)

    df.to_parquet(OUTPUT_PARQUET, index=False)
    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8")

    logger.info("Dataset guardado: %s (%d filas)", OUTPUT_PARQUET, len(df))
    logger.info("Copia CSV guardada: %s", OUTPUT_CSV)
    logger.info("Total omitidos sin resultado: %d", total_skipped)

    if all_unmapped_teams:
        logger.warning("EQUIPOS NO MAPEADOS (%d): %s", len(all_unmapped_teams), sorted(all_unmapped_teams))
    if all_unmapped_stadiums:
        logger.warning("ESTADIOS NO MAPEADOS (%d): %s", len(all_unmapped_stadiums), sorted(all_unmapped_stadiums))

    return df


if __name__ == "__main__":
    build_dataset()
