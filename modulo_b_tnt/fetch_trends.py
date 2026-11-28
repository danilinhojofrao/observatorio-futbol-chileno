"""Descarga series diarias de Google Trends para Chile (geo="CL") por canastas."""

from __future__ import annotations

import logging
import random
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable

import pandas as pd
import requests
from trendspy import Trends

GEO = "CL"
TIMEFRAME = "today 3-m"
PAUSE_RANGE_SECONDS = (10.0, 20.0)
MAX_RETRY_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 15.0

BASKETS: dict[str, list[str]] = {
    "tratamiento": [
        "TNT Sports",
        "TNT promoción",
        "HBO Black Friday",
        "TNT Sports precio",
    ],
    "control": [
        "Disney Plus",
        "Paramount Plus",
        "Prime Video",
    ],
    "sustitucion": [
        "fútbol libre",
        "IPTV Chile",
        "roja directa",
    ],
}

_LOG_DIR = Path(__file__).resolve().parent / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
_LOG_HANDLERS: list[logging.Handler] = [
    logging.FileHandler(_LOG_DIR / "fetch_trends.log", encoding="utf-8")
]
if sys.stderr is not None:
    _LOG_HANDLERS.append(logging.StreamHandler())

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=_LOG_HANDLERS,
)
logger = logging.getLogger(__name__)


def _local_tz_offset_minutes() -> int:
    """Devuelve el desfase horario local respecto a UTC en minutos (formato Google Trends)."""
    offset = datetime.now().astimezone().utcoffset()
    if offset is None:
        return 180
    return -int(offset.total_seconds() // 60)


def _is_rate_limit_error(exc: Exception) -> bool:
    """Detecta si una excepción corresponde a HTTP 429 (Too Many Requests)."""
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        if exc.response.status_code == 429:
            return True
    return "429" in str(exc)


def fetch_basket_with_backoff(
    client: Trends,
    basket_name: str,
    terms: list[str],
    geo: str = GEO,
    timeframe: str = TIMEFRAME,
    max_attempts: int = MAX_RETRY_ATTEMPTS,
    base_delay: float = BACKOFF_BASE_SECONDS,
) -> pd.DataFrame:
    """Consulta una canasta en Google Trends aplicando backoff exponencial ante error 429."""
    for attempt in range(max_attempts):
        try:
            logger.info("Consultando canasta '%s': %s", basket_name, terms)
            df = client.interest_over_time(
                keywords=terms,
                timeframe=timeframe,
                geo=geo,
            )
            if df is None or df.empty:
                raise ValueError(
                    f"La consulta para la canasta '{basket_name}' devolvió un DataFrame vacío."
                )
            return df
        except Exception as exc:
            is_429 = _is_rate_limit_error(exc)
            is_retryable = is_429 or isinstance(
                exc, (requests.exceptions.RequestException, ValueError)
            )
            if not is_retryable or attempt == max_attempts - 1:
                logger.error(
                    "Error definitivo en canasta '%s' (intento %d/%d): %s",
                    basket_name,
                    attempt + 1,
                    max_attempts,
                    exc,
                )
                raise

            wait_seconds = base_delay * (2**attempt) + random.uniform(1.0, 5.0)
            reason = "HTTP 429 (rate limit)" if is_429 else f"error transitorio ({type(exc).__name__})"
            logger.warning(
                "Canasta '%s' recibió %s en intento %d/%d. Reintentando en %.1f s...",
                basket_name,
                reason,
                attempt + 1,
                max_attempts,
                wait_seconds,
            )
            time.sleep(wait_seconds)

    raise RuntimeError(f"No se pudo descargar la canasta '{basket_name}'.")


def normalize_basket_df(
    raw_df: pd.DataFrame,
    basket_name: str,
    terms: Iterable[str],
    extracted_at: str,
) -> pd.DataFrame:
    """Transforma el DataFrame ancho de trendspy a formato largo estandarizado."""
    df = raw_df.copy()
    has_partial = "isPartial" in df.columns

    df.index = pd.to_datetime(df.index)
    df["fecha_dato"] = df.index.strftime("%Y-%m-%d")

    if has_partial:
        df["es_parcial"] = df["isPartial"].astype(bool)
        id_vars = ["fecha_dato", "es_parcial"]
    else:
        df["es_parcial"] = False
        id_vars = ["fecha_dato", "es_parcial"]

    available_terms = [term for term in terms if term in df.columns]
    if not available_terms:
        raise ValueError(
            f"Ninguno de los términos esperados {list(terms)} está presente en {list(df.columns)}."
        )

    long_df = df.melt(
        id_vars=id_vars,
        value_vars=available_terms,
        var_name="termino",
        value_name="indice_interes",
    )
    long_df["fecha_extraccion"] = extracted_at
    long_df["canasta"] = basket_name
    long_df["indice_interes"] = pd.to_numeric(long_df["indice_interes"], errors="coerce").astype("Int64")

    ordered_cols = [
        "fecha_dato",
        "fecha_extraccion",
        "canasta",
        "termino",
        "indice_interes",
        "es_parcial",
    ]
    return long_df[ordered_cols]


def run_fetch(
    output_dir: Path | None = None,
    geo: str = GEO,
    timeframe: str = TIMEFRAME,
) -> Path:
    """Descarga todas las canastas y guarda el resultado diario en CSV."""
    base_dir = Path(__file__).resolve().parent
    target_dir = output_dir or (base_dir / "data")
    target_dir.mkdir(parents=True, exist_ok=True)

    now_local = datetime.now().astimezone()
    run_date = now_local.strftime("%Y-%m-%d")
    extracted_at = now_local.isoformat(timespec="seconds")
    output_path = target_dir / f"trends_{run_date}.csv"

    client = Trends(
        language="es",
        tzs=_local_tz_offset_minutes(),
        request_delay=2.0,
        max_retries=1,
    )

    frames: list[pd.DataFrame] = []
    basket_items = list(BASKETS.items())

    for idx, (basket_name, terms) in enumerate(basket_items):
        raw_df = fetch_basket_with_backoff(
            client=client,
            basket_name=basket_name,
            terms=terms,
            geo=geo,
            timeframe=timeframe,
        )
        normalized = normalize_basket_df(
            raw_df=raw_df,
            basket_name=basket_name,
            terms=terms,
            extracted_at=extracted_at,
        )
        frames.append(normalized)
        logger.info(
            "Canasta '%s' procesada: %d filas (%s a %s).",
            basket_name,
            len(normalized),
            normalized["fecha_dato"].min(),
            normalized["fecha_dato"].max(),
        )

        if idx < len(basket_items) - 1:
            pause = random.uniform(*PAUSE_RANGE_SECONDS)
            logger.info("Pausa aleatoria de %.2f s antes de la siguiente consulta...", pause)
            time.sleep(pause)

    result_df = pd.concat(frames, ignore_index=True)
    result_df = result_df.sort_values(["canasta", "termino", "fecha_dato"]).reset_index(drop=True)
    result_df.to_csv(output_path, index=False, encoding="utf-8")

    logger.info("Archivo guardado exitosamente en: %s (%d filas totales)", output_path, len(result_df))
    return output_path


if __name__ == "__main__":
    run_fetch()
