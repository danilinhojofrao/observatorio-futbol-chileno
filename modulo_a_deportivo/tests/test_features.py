"""Pruebas automáticas con pytest para validar la capa de ingeniería de variables
(modulo_a_deportivo/src/build_features.py) y garantizar cero fuga de información.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

MODULE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = MODULE_DIR / "src"
DATA_DIR = MODULE_DIR / "data"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from build_features import (
    INPUT_CLASICOS,
    INPUT_MATCHES,
    INPUT_STADIUMS,
    INPUT_VALORES,
    OUTPUT_CSV,
    OUTPUT_PARQUET,
    SAN_CARLOS_NAME,
    compute_rolling_relative_attendance,
    compute_unified_elo,
    resolve_stadium_surface,
)
from catalogs import CANONICAL_TEAMS


@pytest.fixture(scope="module")
def features_df() -> pd.DataFrame:
    assert OUTPUT_PARQUET.exists(), f"No existe {OUTPUT_PARQUET}"
    return pd.read_parquet(OUTPUT_PARQUET)


@pytest.fixture(scope="module")
def estadios_df() -> pd.DataFrame:
    return pd.read_csv(INPUT_STADIUMS)


def test_estadios_zero_desconocido(estadios_df: pd.DataFrame) -> None:
    assert (estadios_df["superficie"] != "desconocido").all(), (
        f"Estadios aún desconocidos: {estadios_df.loc[estadios_df['superficie'] == 'desconocido', 'estadio'].tolist()}"
    )
    assert estadios_df["capacidad"].notna().all(), "capacidad debe tener 100% de completitud"
    monumental_sup = estadios_df.loc[estadios_df["estadio"] == "Estadio Monumental David Arellano", "superficie"].iloc[0]
    nelson_sup = estadios_df.loc[estadios_df["estadio"] == "Estadio Municipal Nelson Rojas", "superficie"].iloc[0]
    assert monumental_sup == "cesped_natural"
    assert nelson_sup == "cesped_natural"


def test_output_files_preserve_row_count(features_df: pd.DataFrame) -> None:
    raw = pd.read_parquet(INPUT_MATCHES)
    csv_df = pd.read_csv(OUTPUT_CSV, low_memory=False)
    assert len(features_df) == len(raw) == 5022
    assert len(csv_df) == len(features_df)
    assert list(csv_df.columns) == list(features_df.columns)


def test_san_carlos_historical_surface_rule(features_df: pd.DataFrame) -> None:
    # Regla unitaria por fecha exacta
    assert resolve_stadium_surface(SAN_CARLOS_NAME, "cesped_sintetico", "2024-12-31", "2024") == "cesped_natural"
    assert resolve_stadium_surface(SAN_CARLOS_NAME, "cesped_sintetico", "2025-01-01", "2025") == "cesped_sintetico"
    assert resolve_stadium_surface(SAN_CARLOS_NAME, "cesped_sintetico", "2026-06-15", "2026") == "cesped_sintetico"

    # Verificación sobre los partidos reales del dataset
    sc = features_df[features_df["estadio"] == SAN_CARLOS_NAME].copy()
    assert not sc.empty
    pre_2025 = sc[sc["fecha_partido"] < "2025-01-01"]
    from_2025 = sc[sc["fecha_partido"] >= "2025-01-01"]
    assert not pre_2025.empty
    assert (pre_2025["superficie_estadio"] == "cesped_natural").all()
    if not from_2025.empty:
        assert (from_2025["superficie_estadio"] == "cesped_sintetico").all()

    # Cero 'desconocido' en todo el dataset
    assert (features_df["superficie_estadio"].dropna() != "desconocido").all()


def test_distances_and_altitude_validity(features_df: pd.DataFrame) -> None:
    for col in ("distancia_viaje_km", "distancia_viaje_previo_local", "distancia_viaje_previo_visita"):
        non_null = features_df[col].dropna()
        assert (non_null >= 0.0).all(), f"Existen distancias negativas en {col}"
        assert (non_null <= 3500.0).all(), f"Distancia anómala (>3500 km dentro de Chile) en {col}"

    # Partidos en la misma ciudad deben tener distancia corta (< 35 km)
    same_city = features_df[features_df["misma_ciudad"] == True]
    assert not same_city.empty
    assert (same_city["distancia_viaje_km"] < 35.0).all()

    # Visitas desde costa a Calama (Zorros del Desierto) deben mostrar > +2000 m de diferencial
    calama_from_coast = features_df[
        (features_df["estadio"] == "Estadio Zorros del Desierto")
        & (features_df["equipo_visita"].isin(["Everton", "Santiago Wanderers", "Deportes Antofagasta", "Coquimbo Unido"]))
    ]
    if not calama_from_coast.empty:
        assert (calama_from_coast["diff_altitud_m"] > 2000).all()


def test_elo_no_nans_and_strict_pre_match_lag(features_df: pd.DataFrame) -> None:
    for col in ("elo_local_pre", "elo_visita_pre", "diff_elo_pre"):
        assert features_df[col].notna().all(), f"NaN inesperado en {col}"
        assert np.isfinite(features_df[col]).all(), f"Valor no finito en {col}"

    assert np.allclose(
        features_df["diff_elo_pre"],
        features_df["elo_local_pre"] - features_df["elo_visita_pre"],
        atol=1e-4,
    )

    # Test anti-fuga por perturbación: alterar el marcador del partido k NO puede cambiar
    # elo_local_pre ni elo_visita_pre del partido k ni de ningún partido anterior (< k),
    # pero SÍ debe cambiar el Elo pre-partido en el siguiente juego de esos equipos.
    sample = features_df.iloc[:400].copy()
    k = 150
    base_loc, base_vis, _ = compute_unified_elo(sample)

    perturbed = sample.copy()
    perturbed.loc[k, "goles_local"] = int(perturbed.loc[k, "goles_local"]) + 8
    perturbed.loc[k, "goles_visita"] = 0
    pert_loc, pert_vis, _ = compute_unified_elo(perturbed)

    assert np.array_equal(base_loc[: k + 1], pert_loc[: k + 1]), "Fuga de información en elo_local_pre"
    assert np.array_equal(base_vis[: k + 1], pert_vis[: k + 1]), "Fuga de información en elo_visita_pre"

    team_loc = sample.loc[k, "equipo_local"]
    future_idx = sample.index[
        (sample.index > k) & ((sample["equipo_local"] == team_loc) | (sample["equipo_visita"] == team_loc))
    ]
    assert len(future_idx) > 0
    nxt = future_idx[0]
    if sample.loc[nxt, "equipo_local"] == team_loc:
        assert base_loc[nxt] != pert_loc[nxt]
    else:
        assert base_vis[nxt] != pert_vis[nxt]


def test_asistencia_relativa_hist_strict_lag_no_leakage(features_df: pd.DataFrame) -> None:
    sample = features_df.iloc[:500].copy()
    base_att = compute_rolling_relative_attendance(sample, window=10)

    # El primer partido local de un equipo siempre debe tener NaN (sin historial previo)
    first_home_idx = sample.drop_duplicates(subset=["equipo_local"], keep="first").index
    assert np.isnan(base_att[first_home_idx]).all(), "El primer partido local no debe usar su propia asistencia"

    # Perturbar la asistencia de un partido local con público k no puede afectar base_att[k] ni < k
    candidates = sample.index[
        (~sample["sin_publico"]) & (sample["asistencia"].fillna(0) > 0) & (sample.index > 50)
    ]
    assert len(candidates) > 0
    k = int(candidates[0])
    team_loc = sample.loc[k, "equipo_local"]

    perturbed = sample.copy()
    perturbed.loc[k, "asistencia"] = 999999
    pert_att = compute_rolling_relative_attendance(perturbed, window=10)

    assert np.allclose(base_att[: k + 1], pert_att[: k + 1], equal_nan=True), (
        "Fuga de información detectada en asistencia_relativa_hist"
    )

    next_home = sample.index[(sample.index > k) & (sample["equipo_local"] == team_loc)]
    if len(next_home) > 0:
        assert base_att[next_home[0]] != pert_att[next_home[0]]


def test_fatigue_and_congestion_strictly_pre_match(features_df: pd.DataFrame) -> None:
    for col in ("dias_descanso_local", "dias_descanso_visita"):
        non_null = features_df[col].dropna()
        assert (non_null > 0).all(), f"dias_descanso debe ser estrictamente positivo (>0) en {col}"

    for side in ("local", "visita"):
        p14 = features_df[f"partidos_14d_{side}"].dropna()
        p21 = features_df[f"partidos_21d_{side}"].dropna()
        assert (p14 >= 0).all()
        assert (p21 >= p14).all(), f"partidos_21d debe ser >= partidos_14d para {side}"


def test_calendar_context_and_clasicos(features_df: pd.DataFrame) -> None:
    assert (features_df["goles_totales"] == features_df["goles_local"] + features_df["goles_visita"]).all()

    valid_cal = features_df[features_df["fecha_partido"].notna()]
    assert not ((valid_cal["es_entresemana"] == True) & (valid_cal["es_fin_de_semana"] == True)).any()
    assert int(valid_cal["es_feriado"].sum()) > 50, "Deberían detectarse feriados chilenos en 2016-2026"
    assert int(features_df["es_estallido_2019"].sum()) > 0

    covid_years = features_df["temporada"].isin(["2020", "2021"])
    assert features_df.loc[covid_years, "es_covid"].all()
    assert features_df.loc[features_df["sin_publico"], "es_covid"].all()

    # Clásicos simétricos (Colo-Colo local y U. de Chile local)
    superclasicos = features_df[
        ((features_df["equipo_local"] == "Colo-Colo") & (features_df["equipo_visita"] == "Universidad de Chile"))
        | ((features_df["equipo_local"] == "Universidad de Chile") & (features_df["equipo_visita"] == "Colo-Colo"))
    ]
    assert len(superclasicos) >= 18
    assert superclasicos["es_clasico"].all()
    assert (superclasicos["tipo_clasico"] == "superclasico").all()
    assert (superclasicos["intensidad_clasico"] == 5.0).all()


def test_intensidad_clasico_continuous_range_no_nans(features_df: pd.DataFrame) -> None:
    assert features_df["intensidad_clasico"].notna().all(), "intensidad_clasico no debe tener nulos"
    assert features_df["intensidad_clasico"].between(0.0, 5.0).all(), "intensidad_clasico fuera de [0.0, 5.0]"
    assert (features_df.loc[~features_df["es_clasico"], "intensidad_clasico"] == 0.0).all()
    assert (features_df.loc[features_df["es_clasico"], "intensidad_clasico"] > 0.0).all()


def test_same_38_clubs_no_phantoms_or_duplicates(features_df: pd.DataFrame) -> None:
    raw = pd.read_parquet(INPUT_MATCHES)
    clasicos = pd.read_csv(INPUT_CLASICOS)

    clubs_raw = set(raw["equipo_local"]) | set(raw["equipo_visita"])
    clubs_feat = set(features_df["equipo_local"]) | set(features_df["equipo_visita"])
    clubs_cla = set(clasicos["equipo_a"]) | set(clasicos["equipo_b"])

    assert len(clubs_raw) == 38
    assert clubs_feat == clubs_raw
    assert clubs_cla.issubset(clubs_raw), f"Equipos fantasma en clasicos: {clubs_cla - clubs_raw}"
    assert clubs_raw.issubset(CANONICAL_TEAMS)

    unordered_pairs = [frozenset((a, b)) for a, b in zip(clasicos["equipo_a"], clasicos["equipo_b"])]
    assert len(unordered_pairs) == len(set(unordered_pairs)), "Pares duplicados (A-B / B-A) en clasicos_chile.csv"


def test_no_transfermarkt_columns_in_public_features(features_df: pd.DataFrame) -> None:
    forbidden = {"valor_plantel_local", "valor_plantel_visita", "log_ratio_valor_plantel"}
    csv_cols = set(pd.read_csv(OUTPUT_CSV, nrows=1).columns)
    assert not (forbidden & set(features_df.columns)), f"Columnas Transfermarkt en parquet público: {forbidden & set(features_df.columns)}"
    assert not (forbidden & csv_cols), f"Columnas Transfermarkt en csv público: {forbidden & csv_cols}"


def test_cuotas_2025_integrity(features_df: pd.DataFrame) -> None:
    cuotas_path = DATA_DIR / "cuotas_2025.csv"
    assert cuotas_path.exists(), f"No existe {cuotas_path}"
    cu = pd.read_csv(cuotas_path)
    expected_cols = [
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
    assert list(cu.columns) == expected_cols
    assert cu.notna().all().all(), "cuotas_2025.csv no debe contener NAs"
    for col in ("cuota_L", "cuota_E", "cuota_V"):
        assert (cu[col] > 1.0).all(), f"Cuota inválida <= 1.0 en {col}"
    overround = (1.0 / cu["cuota_L"]) + (1.0 / cu["cuota_E"]) + (1.0 / cu["cuota_V"])
    assert overround.between(1.02, 1.15).all(), f"Overround fuera de rango de mercado: {overround.min()}–{overround.max()}"

    pf25 = features_df[features_df["temporada"].astype(str) == "2025"]
    joined = pf25.merge(cu, on=["fecha_partido", "division", "equipo_local", "equipo_visita"], how="inner", validate="one_to_one")
    assert len(joined) == len(pf25) == 480
    assert int((joined["division"] == "primera_a").sum()) == 240
    assert int((joined["division"] == "primera_b").sum()) == 240
