"""Pipeline de ingeniería de variables pre-partido (sin fuga de información)
para modulo_a_deportivo (Primera A y Primera B de Chile, 2016-2026).

Lee (sin modificar):
- modulo_a_deportivo/data/partidos_chile_2016_2026.parquet
- modulo_a_deportivo/data/estadios_chile.csv
- modulo_a_deportivo/data/clasicos_chile.csv

Genera:
- modulo_a_deportivo/data/partidos_features.parquet
- modulo_a_deportivo/data/partidos_features.csv
"""

from __future__ import annotations

import logging
import math
import re
from collections import defaultdict, deque
from datetime import date, timedelta
from pathlib import Path

import holidays
import numpy as np
import pandas as pd

MODULE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = MODULE_DIR / "data"

INPUT_MATCHES = DATA_DIR / "partidos_chile_2016_2026.parquet"
INPUT_STADIUMS = DATA_DIR / "estadios_chile.csv"
INPUT_CLASICOS = DATA_DIR / "clasicos_chile.csv"
INPUT_VALORES = DATA_DIR / "valores_plantel_2016_2026.csv"

OUTPUT_PARQUET = DATA_DIR / "partidos_features.parquet"
OUTPUT_CSV = DATA_DIR / "partidos_features.csv"

SEASON_ORDER: list[str] = [
    "2016-17",
    "2017",
    "2018",
    "2019",
    "2020",
    "2021",
    "2022",
    "2023",
    "2024",
    "2025",
    "2026",
]

SAN_CARLOS_NAME = "Estadio San Carlos de Apoquindo"
SAN_CARLOS_SYNTHETIC_START = date(2025, 1, 1)

# Parámetros Elo unificado (Primera A + Primera B)
ELO_INIT_PRIMERA_A = 1500.0
ELO_INIT_PRIMERA_B = 1350.0
ELO_HOME_ADV = 65.0
ELO_K = 24.0

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia geodésica Haversine en kilómetros entre dos coordenadas WGS84."""
    r = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return r * c


def base_city_name(ciudad: str | None) -> str | None:
    """Reduce 'Santiago (Macul)' -> 'Santiago' para comparar misma área urbana."""
    if ciudad is None or pd.isna(ciudad):
        return None
    return re.sub(r"\s*\([^)]*\)\s*$", "", str(ciudad)).strip()


def resolve_stadium_surface(estadio: str | None, base_surface: str | None, fecha_iso: str | None, temporada: str) -> str | None:
    """Aplica la regla histórica de San Carlos de Apoquindo / Claro Arena:
    cesped_natural antes de 2025, cesped_sintetico desde 2025 en adelante.
    """
    if estadio is None or pd.isna(estadio):
        return None
    if estadio == SAN_CARLOS_NAME:
        if fecha_iso and pd.notna(fecha_iso):
            d = date.fromisoformat(str(fecha_iso))
            return "cesped_sintetico" if d >= SAN_CARLOS_SYNTHETIC_START else "cesped_natural"
        year_start = int(str(temporada).split("-")[0])
        return "cesped_sintetico" if year_start >= 2025 else "cesped_natural"
    return None if pd.isna(base_surface) else str(base_surface)


def _extract_jornada_num(jornada: str) -> int:
    m = re.search(r"(\d+)", str(jornada))
    return int(m.group(1)) if m else 999


def sort_matches_chronologically(df: pd.DataFrame) -> pd.DataFrame:
    """Ordena los partidos estrictamente en orden cronológico.

    Para los 3 walkovers administrativos sin fecha de juego en cancha, usa la fecha
    mediana de su misma (torneo, jornada) únicamente como clave temporal de ordenamiento
    sin alterar `fecha_partido`.
    """
    work = df.copy()
    work["_jornada_num"] = work["jornada"].map(_extract_jornada_num)
    work["_fecha_dt"] = pd.to_datetime(work["fecha_partido"], errors="coerce")

    # Mediana por (torneo, jornada) solo para posicionar cronológicamente walkovers sin fecha
    jornada_med = work.groupby(["torneo", "jornada"])["_fecha_dt"].transform("median")
    work["_sort_dt"] = work["_fecha_dt"].fillna(jornada_med)

    season_rank = {s: idx for idx, s in enumerate(SEASON_ORDER)}
    work["_season_rank"] = work["temporada"].map(season_rank).fillna(999)

    work = work.sort_values(
        ["_sort_dt", "_season_rank", "torneo", "_jornada_num", "equipo_local", "equipo_visita"],
        kind="mergesort",
    ).reset_index(drop=True)
    return work


def infer_habitual_home_stadiums(df: pd.DataFrame) -> dict[tuple[str, str], str]:
    """Identifica la sede habitual (moda de estadio local) de cada equipo por temporada."""
    valid_home = df[df["estadio"].notna()]
    counts = (
        valid_home.groupby(["temporada", "equipo_local", "estadio"])
        .size()
        .reset_index(name="n")
        .sort_values(["temporada", "equipo_local", "n", "estadio"], ascending=[True, True, False, True])
    )
    season_mode: dict[tuple[str, str], str] = {}
    for row in counts.drop_duplicates(["temporada", "equipo_local"]).itertuples(index=False):
        season_mode[(row.temporada, row.equipo_local)] = row.estadio

    # Fallback global por equipo si algún club no tuviera partidos locales con estadio en una temporada
    global_counts = (
        valid_home.groupby(["equipo_local", "estadio"])
        .size()
        .reset_index(name="n")
        .sort_values(["equipo_local", "n", "estadio"], ascending=[True, False, True])
    )
    global_mode = {
        row.equipo_local: row.estadio
        for row in global_counts.drop_duplicates(["equipo_local"]).itertuples(index=False)
    }

    all_pairs = set(zip(df["temporada"], df["equipo_local"])) | set(zip(df["temporada"], df["equipo_visita"]))
    for temp, team in all_pairs:
        if (temp, team) not in season_mode and team in global_mode:
            season_mode[(temp, team)] = global_mode[team]
    return season_mode


def compute_promotion_relegation(df: pd.DataFrame) -> dict[tuple[str, str], tuple[bool | None, bool | None]]:
    """Determina (recien_ascendido, recien_descendido) comparando temporada T vs T-1.

    En la primera temporada observada ('2016-17'), devuelve (None, None) porque T-1
    no está presente en el dataset.
    """
    # División principal de cada equipo en cada temporada
    team_div_by_season: dict[str, dict[str, str]] = defaultdict(dict)
    for row in df[["temporada", "division", "equipo_local", "equipo_visita"]].itertuples(index=False):
        team_div_by_season[row.temporada][row.equipo_local] = row.division
        team_div_by_season[row.temporada][row.equipo_visita] = row.division

    status: dict[tuple[str, str], tuple[bool | None, bool | None]] = {}
    for idx, season in enumerate(SEASON_ORDER):
        teams_now = team_div_by_season.get(season, {})
        if idx == 0:
            for team in teams_now:
                status[(season, team)] = (None, None)
            continue
        prev_season = SEASON_ORDER[idx - 1]
        teams_prev = team_div_by_season.get(prev_season, {})
        for team, div_now in teams_now.items():
            div_prev = teams_prev.get(team)
            if div_now == "primera_a":
                asc = div_prev == "primera_b"
                desc = False
            else:  # primera_b
                # Ascendido desde Segunda División Profesional si no estaba en A ni B en T-1
                asc = div_prev is None
                desc = div_prev == "primera_a"
            status[(season, team)] = (asc, desc)
    return status


def compute_unified_elo(df_sorted: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Calcula rating Elo unificado (Primera A + Primera B) estrictamente previo al partido."""
    n = len(df_sorted)
    elo_local_pre = np.empty(n, dtype=np.float64)
    elo_visita_pre = np.empty(n, dtype=np.float64)

    ratings: dict[str, float] = {}

    for i, row in enumerate(
        df_sorted[["division", "equipo_local", "equipo_visita", "goles_local", "goles_visita"]].itertuples(index=False)
    ):
        init_rating = ELO_INIT_PRIMERA_A if row.division == "primera_a" else ELO_INIT_PRIMERA_B
        r_loc = ratings.get(row.equipo_local, init_rating)
        r_vis = ratings.get(row.equipo_visita, init_rating)

        # Registrar estrictamente ANTES del resultado del partido i
        elo_local_pre[i] = round(r_loc, 4)
        elo_visita_pre[i] = round(r_vis, 4)

        # Actualizar tras conocer el marcador
        exp_loc = 1.0 / (1.0 + 10.0 ** ((r_vis - (r_loc + ELO_HOME_ADV)) / 400.0))
        if row.goles_local > row.goles_visita:
            s_loc = 1.0
        elif row.goles_local < row.goles_visita:
            s_loc = 0.0
        else:
            s_loc = 0.5

        gd = abs(int(row.goles_local) - int(row.goles_visita))
        if gd <= 1:
            g_mult = 1.0
        elif gd == 2:
            g_mult = 1.5
        else:
            g_mult = (11.0 + gd) / 8.0

        delta = ELO_K * g_mult * (s_loc - exp_loc)
        ratings[row.equipo_local] = r_loc + delta
        ratings[row.equipo_visita] = r_vis - delta

    diff_elo_pre = np.round(elo_local_pre - elo_visita_pre, 4)
    return elo_local_pre, elo_visita_pre, diff_elo_pre


def compute_rolling_relative_attendance(df_sorted: pd.DataFrame, window: int = 10) -> np.ndarray:
    """Promedio móvil con lag 1 de (asistencia / capacidad_estadio) del local
    en sus últimos `window` partidos previos CON PÚBLICO.
    """
    n = len(df_sorted)
    out = np.full(n, np.nan, dtype=np.float64)
    history: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=window))

    for i, row in enumerate(
        df_sorted[["equipo_local", "asistencia", "sin_publico", "capacidad_estadio"]].itertuples(index=False)
    ):
        buf = history[row.equipo_local]
        if buf:
            out[i] = round(float(sum(buf) / len(buf)), 6)

        # Actualizar buffer DESPUÉS de asignar el valor pre-partido (lag 1 estricto)
        if (
            not bool(row.sin_publico)
            and pd.notna(row.asistencia)
            and float(row.asistencia) > 0
            and pd.notna(row.capacidad_estadio)
            and float(row.capacidad_estadio) > 0
        ):
            ratio = float(row.asistencia) / float(row.capacidad_estadio)
            buf.append(ratio)

    return out


def compute_fatigue_and_travel_history(
    df_sorted: pd.DataFrame,
    stadium_coords: dict[str, tuple[float, float]],
) -> dict[str, list]:
    """Calcula variables de fatiga, congestión y viaje previo estrictamente previas al partido.

    Los walkovers administrativos sin fecha (`fecha_partido` nulo) no se registran como
    desgaste físico ni viajes jugados en cancha.
    """
    cols: dict[str, list] = {
        "dias_descanso_local": [],
        "dias_descanso_visita": [],
        "partidos_14d_local": [],
        "partidos_14d_visita": [],
        "partidos_21d_local": [],
        "partidos_21d_visita": [],
        "distancia_viaje_previo_local": [],
        "distancia_viaje_previo_visita": [],
        "partido_previo_visita_local": [],
        "partido_previo_visita_visita": [],
    }

    # Historial por equipo: lista de (match_date, travel_km, was_away)
    team_hist: dict[str, list[tuple[date, float, bool]]] = defaultdict(list)

    for row in df_sorted[
        [
            "fecha_partido",
            "equipo_local",
            "equipo_visita",
            "estadio",
            "sede_habitual_local",
            "sede_habitual_visita",
        ]
    ].itertuples(index=False):
        if pd.isna(row.fecha_partido):
            cols["dias_descanso_local"].append(pd.NA)
            cols["dias_descanso_visita"].append(pd.NA)
            cols["partidos_14d_local"].append(pd.NA)
            cols["partidos_14d_visita"].append(pd.NA)
            cols["partidos_21d_local"].append(pd.NA)
            cols["partidos_21d_visita"].append(pd.NA)
            cols["distancia_viaje_previo_local"].append(np.nan)
            cols["distancia_viaje_previo_visita"].append(np.nan)
            cols["partido_previo_visita_local"].append(pd.NA)
            cols["partido_previo_visita_visita"].append(pd.NA)
            continue

        cur_date = date.fromisoformat(str(row.fecha_partido))
        cutoff_14 = cur_date - timedelta(days=14)
        cutoff_21 = cur_date - timedelta(days=21)

        for suffix, team in (("local", row.equipo_local), ("visita", row.equipo_visita)):
            # Filtrar estrictamente partidos previos (fecha < cur_date)
            prev_matches = [m for m in team_hist[team] if m[0] < cur_date]
            if prev_matches:
                last_date, last_dist, last_was_away = prev_matches[-1]
                cols[f"dias_descanso_{suffix}"].append((cur_date - last_date).days)
                cols[f"partidos_14d_{suffix}"].append(sum(1 for d, _, _ in prev_matches if d >= cutoff_14))
                cols[f"partidos_21d_{suffix}"].append(sum(1 for d, _, _ in prev_matches if d >= cutoff_21))
                cols[f"distancia_viaje_previo_{suffix}"].append(round(last_dist, 3))
                cols[f"partido_previo_visita_{suffix}"].append(bool(last_was_away))
            else:
                cols[f"dias_descanso_{suffix}"].append(pd.NA)
                cols[f"partidos_14d_{suffix}"].append(0)
                cols[f"partidos_21d_{suffix}"].append(0)
                cols[f"distancia_viaje_previo_{suffix}"].append(np.nan)
                cols[f"partido_previo_visita_{suffix}"].append(pd.NA)

        # Calcular distancia recorrida en este partido para actualizar historial POST-registro
        est_coord = stadium_coords.get(row.estadio) if pd.notna(row.estadio) else None
        for team, home_sede, is_away in (
            (row.equipo_local, row.sede_habitual_local, False),
            (row.equipo_visita, row.sede_habitual_visita, True),
        ):
            sede_coord = stadium_coords.get(home_sede) if pd.notna(home_sede) else None
            if est_coord and sede_coord:
                dist_km = haversine_km(sede_coord[0], sede_coord[1], est_coord[0], est_coord[1])
            else:
                dist_km = 0.0
            team_hist[team].append((cur_date, dist_km, is_away))

    return cols


def build_features(
    matches_df: pd.DataFrame | None = None,
    stadiums_df: pd.DataFrame | None = None,
    clasicos_df: pd.DataFrame | None = None,
    valores_df: pd.DataFrame | None = None,
    *,
    include_transfermarkt: bool = False,
    save: bool = True,
) -> pd.DataFrame:
    """Construye la tabla completa de variables pre-partido y opcionalmente la guarda.

    Por defecto (`include_transfermarkt=False`) genera la versión pública sin columnas
    de valor de plantel de Transfermarkt.
    """
    raw_matches = matches_df.copy() if matches_df is not None else pd.read_parquet(INPUT_MATCHES)
    estadios = stadiums_df.copy() if stadiums_df is not None else pd.read_csv(INPUT_STADIUMS)
    clasicos = clasicos_df.copy() if clasicos_df is not None else pd.read_csv(INPUT_CLASICOS)
    valores = (
        valores_df.copy()
        if valores_df is not None
        else (pd.read_csv(INPUT_VALORES) if include_transfermarkt and INPUT_VALORES.exists() else None)
    )

    # Validar que no existan estadios con superficie desconocida
    if (estadios["superficie"] == "desconocido").any():
        bad = estadios.loc[estadios["superficie"] == "desconocido", "estadio"].tolist()
        raise ValueError(f"Hay estadios con superficie 'desconocido': {bad}")

    # 1. Orden cronológico estricto
    df = sort_matches_chronologically(raw_matches)

    # 2. Geografía y superficie del estadio del partido
    est_meta = estadios.set_index("estadio").to_dict(orient="index")
    stadium_coords = {
        row.estadio: (float(row.latitud), float(row.longitud))
        for row in estadios.itertuples(index=False)
    }

    df["ciudad_estadio"] = df["estadio"].map(lambda s: est_meta[s]["ciudad"] if pd.notna(s) and s in est_meta else pd.NA)
    df["latitud_estadio"] = df["estadio"].map(lambda s: float(est_meta[s]["latitud"]) if pd.notna(s) and s in est_meta else np.nan)
    df["longitud_estadio"] = df["estadio"].map(lambda s: float(est_meta[s]["longitud"]) if pd.notna(s) and s in est_meta else np.nan)
    df["altitud_estadio_msnm"] = pd.array(
        [int(est_meta[s]["altitud_msnm"]) if pd.notna(s) and s in est_meta else pd.NA for s in df["estadio"]],
        dtype="Int64",
    )
    df["capacidad_estadio"] = pd.array(
        [int(est_meta[s]["capacidad"]) if pd.notna(s) and s in est_meta and pd.notna(est_meta[s]["capacidad"]) else pd.NA for s in df["estadio"]],
        dtype="Int64",
    )
    df["superficie_estadio"] = [
        resolve_stadium_surface(
            row.estadio,
            est_meta[row.estadio]["superficie"] if pd.notna(row.estadio) and row.estadio in est_meta else None,
            row.fecha_partido,
            row.temporada,
        )
        for row in df[["estadio", "fecha_partido", "temporada"]].itertuples(index=False)
    ]

    # Sedes habituales por equipo-temporada
    sede_map = infer_habitual_home_stadiums(df)
    df["sede_habitual_local"] = [sede_map.get((t, eq), pd.NA) for t, eq in zip(df["temporada"], df["equipo_local"])]
    df["sede_habitual_visita"] = [sede_map.get((t, eq), pd.NA) for t, eq in zip(df["temporada"], df["equipo_visita"])]

    dist_viaje = []
    diff_alt = []
    misma_ciudad = []
    for row in df[["estadio", "sede_habitual_visita"]].itertuples(index=False):
        e_match = est_meta.get(row.estadio) if pd.notna(row.estadio) else None
        e_vis = est_meta.get(row.sede_habitual_visita) if pd.notna(row.sede_habitual_visita) else None
        if e_match and e_vis:
            d_km = haversine_km(
                float(e_vis["latitud"]),
                float(e_vis["longitud"]),
                float(e_match["latitud"]),
                float(e_match["longitud"]),
            )
            dist_viaje.append(round(d_km, 3))
            diff_alt.append(int(e_match["altitud_msnm"]) - int(e_vis["altitud_msnm"]))
            misma_ciudad.append(base_city_name(e_match["ciudad"]) == base_city_name(e_vis["ciudad"]))
        else:
            dist_viaje.append(np.nan)
            diff_alt.append(pd.NA)
            misma_ciudad.append(pd.NA)

    df["distancia_viaje_km"] = np.array(dist_viaje, dtype=np.float64)
    df["diff_altitud_m"] = pd.array(diff_alt, dtype="Int64")
    df["misma_ciudad"] = pd.array(misma_ciudad, dtype="boolean")

    # 3. Fatiga, congestión y viajes previos (estrictamente previos al partido)
    fatigue_cols = compute_fatigue_and_travel_history(df, stadium_coords)
    for col_name in (
        "dias_descanso_local",
        "dias_descanso_visita",
        "partidos_14d_local",
        "partidos_14d_visita",
        "partidos_21d_local",
        "partidos_21d_visita",
    ):
        df[col_name] = pd.array(fatigue_cols[col_name], dtype="Int64")
    for col_name in ("distancia_viaje_previo_local", "distancia_viaje_previo_visita"):
        df[col_name] = np.array(fatigue_cols[col_name], dtype=np.float64)
    for col_name in ("partido_previo_visita_local", "partido_previo_visita_visita"):
        df[col_name] = pd.array(fatigue_cols[col_name], dtype="boolean")

    # 4. Calendario y contexto
    df["goles_totales"] = (df["goles_local"] + df["goles_visita"]).astype("int64")

    cl_holidays = holidays.country_holidays("CL", years=range(2016, 2027))
    es_entresemana = []
    es_fin_de_semana = []
    es_feriado = []
    es_estallido = []
    es_covid = []

    for row in df[["fecha_partido", "sin_publico", "temporada"]].itertuples(index=False):
        if pd.notna(row.fecha_partido):
            d = date.fromisoformat(str(row.fecha_partido))
            dow = d.weekday()  # 0=Lun, 1=Mar, 2=Mie, 3=Jue, 4=Vie, 5=Sab, 6=Dom
            es_entresemana.append(dow in (1, 2, 3))
            es_fin_de_semana.append(dow in (5, 6))
            es_feriado.append(d in cl_holidays)
            es_estallido.append(date(2019, 10, 18) <= d <= date(2019, 12, 31))
            es_covid.append(d.year in (2020, 2021) or bool(row.sin_publico))
        else:
            es_entresemana.append(pd.NA)
            es_fin_de_semana.append(pd.NA)
            es_feriado.append(pd.NA)
            es_estallido.append(False)
            es_covid.append(str(row.temporada) in ("2020", "2021") or bool(row.sin_publico))

    df["es_entresemana"] = pd.array(es_entresemana, dtype="boolean")
    df["es_fin_de_semana"] = pd.array(es_fin_de_semana, dtype="boolean")
    df["es_feriado"] = pd.array(es_feriado, dtype="boolean")
    df["es_estallido_2019"] = np.array(es_estallido, dtype=bool)
    df["es_covid"] = np.array(es_covid, dtype=bool)

    promo_map = compute_promotion_relegation(df)
    df["recien_ascendido_local"] = pd.array(
        [promo_map[(t, eq)][0] if promo_map[(t, eq)][0] is not None else pd.NA for t, eq in zip(df["temporada"], df["equipo_local"])],
        dtype="boolean",
    )
    df["recien_ascendido_visita"] = pd.array(
        [promo_map[(t, eq)][0] if promo_map[(t, eq)][0] is not None else pd.NA for t, eq in zip(df["temporada"], df["equipo_visita"])],
        dtype="boolean",
    )
    df["recien_descendido_local"] = pd.array(
        [promo_map[(t, eq)][1] if promo_map[(t, eq)][1] is not None else pd.NA for t, eq in zip(df["temporada"], df["equipo_local"])],
        dtype="boolean",
    )
    df["recien_descendido_visita"] = pd.array(
        [promo_map[(t, eq)][1] if promo_map[(t, eq)][1] is not None else pd.NA for t, eq in zip(df["temporada"], df["equipo_visita"])],
        dtype="boolean",
    )

    df["asistencia_relativa_hist"] = compute_rolling_relative_attendance(df, window=10)

    # 5. Elo unificado (Primera A + Primera B), lag 1
    elo_loc, elo_vis, diff_elo = compute_unified_elo(df)
    df["elo_local_pre"] = elo_loc
    df["elo_visita_pre"] = elo_vis
    df["diff_elo_pre"] = diff_elo

    # 6. Clásicos (cruce simétrico A-B / B-A; intensidad 0.0 para no clásicos)
    clasico_lookup: dict[frozenset[str], tuple[str, float]] = {}
    for row in clasicos.itertuples(index=False):
        key = frozenset((str(row.equipo_a), str(row.equipo_b)))
        intens = float(row.intensidad) if pd.notna(row.intensidad) else 0.0
        clasico_lookup[key] = (str(row.tipo), intens)

    es_clasico = []
    tipo_clasico = []
    intensidad_clasico = []
    for loc, vis in zip(df["equipo_local"], df["equipo_visita"]):
        hit = clasico_lookup.get(frozenset((loc, vis)))
        if hit:
            es_clasico.append(True)
            tipo_clasico.append(hit[0])
            intensidad_clasico.append(hit[1])
        else:
            es_clasico.append(False)
            tipo_clasico.append(pd.NA)
            intensidad_clasico.append(0.0)

    df["es_clasico"] = np.array(es_clasico, dtype=bool)
    df["tipo_clasico"] = pd.array(tipo_clasico, dtype="string")
    df["intensidad_clasico"] = np.array(intensidad_clasico, dtype=np.float64)

    # 7. Valores de mercado de planteles (opcional, solo en modo local privado)
    if include_transfermarkt and valores is not None:
        valores["temporada"] = valores["temporada"].astype(str)
        valores["valor_plantel_eur_m"] = pd.to_numeric(valores["valor_plantel_eur_m"], errors="coerce")
        valores.loc[valores["valor_plantel_eur_m"] <= 0, "valor_plantel_eur_m"] = np.nan

        val_loc = valores.rename(
            columns={"equipo": "equipo_local", "valor_plantel_eur_m": "valor_plantel_local"}
        )
        val_vis = valores.rename(
            columns={"equipo": "equipo_visita", "valor_plantel_eur_m": "valor_plantel_visita"}
        )
        df = df.merge(
            val_loc[["temporada", "equipo_local", "valor_plantel_local"]],
            on=["temporada", "equipo_local"],
            how="left",
        )
        df = df.merge(
            val_vis[["temporada", "equipo_visita", "valor_plantel_visita"]],
            on=["temporada", "equipo_visita"],
            how="left",
        )

        ratio = df["valor_plantel_local"] / df["valor_plantel_visita"]
        df["log_ratio_valor_plantel"] = np.where(
            df["valor_plantel_local"].notna() & df["valor_plantel_visita"].notna(),
            np.round(np.log(ratio), 6),
            np.nan,
        )

    # Limpiar columnas auxiliares de ordenamiento
    df = df.drop(columns=["_jornada_num", "_fecha_dt", "_sort_dt", "_season_rank"])

    if save:
        df.to_parquet(OUTPUT_PARQUET, index=False)
        df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8")
        logger.info("Guardado %s (%d filas x %d columnas)", OUTPUT_PARQUET, len(df), df.shape[1])
        logger.info("Guardada copia CSV %s", OUTPUT_CSV)

    return df


if __name__ == "__main__":
    build_features()
