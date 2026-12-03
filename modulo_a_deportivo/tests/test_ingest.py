"""Pruebas automáticas con pytest para validar la ingesta y normalización
de modulo_a_deportivo (Primera A y Primera B de Chile, 2016-2026).
"""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

MODULE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = MODULE_DIR / "src"
DATA_DIR = MODULE_DIR / "data"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from catalogs import CANONICAL_STADIUMS, CANONICAL_TEAMS, normalize_stadium, normalize_team
from ingest_wikipedia import (
    EXPECTED_COLUMNS,
    TOURNAMENTS,
    parse_attendance,
    parse_fecha_iso,
    parse_score,
)

PARQUET_PATH = DATA_DIR / "partidos_chile_2016_2026.parquet"
CSV_PATH = DATA_DIR / "partidos_chile_2016_2026.csv"
STADIUMS_CSV_PATH = DATA_DIR / "estadios_chile.csv"
CLASICOS_CSV_PATH = DATA_DIR / "clasicos_chile.csv"

VALID_SURFACES = {"cesped_natural", "cesped_sintetico", "hibrido", "desconocido"}
VALID_RIVALRY_TYPES = {
    "superclasico",
    "clasico_universitario",
    "regional",
    "colonia",
    "metropolitano",
    "historico",
}


@pytest.fixture(scope="module")
def partidos_df() -> pd.DataFrame:
    assert PARQUET_PATH.exists(), f"No existe {PARQUET_PATH}"
    return pd.read_parquet(PARQUET_PATH)


@pytest.fixture(scope="module")
def estadios_df() -> pd.DataFrame:
    assert STADIUMS_CSV_PATH.exists(), f"No existe {STADIUMS_CSV_PATH}"
    return pd.read_csv(STADIUMS_CSV_PATH)


def test_output_files_and_schema(partidos_df: pd.DataFrame) -> None:
    assert CSV_PATH.exists(), f"No existe copia CSV {CSV_PATH}"
    csv_df = pd.read_csv(CSV_PATH)
    assert list(partidos_df.columns) == EXPECTED_COLUMNS
    assert list(csv_df.columns) == EXPECTED_COLUMNS
    assert len(partidos_df) == len(csv_df)
    assert len(partidos_df) >= 4800
    assert set(partidos_df["division"].unique()) == {"primera_a", "primera_b"}


def test_no_duplicate_matches(partidos_df: pd.DataFrame) -> None:
    key_cols = ["torneo", "division", "jornada", "equipo_local", "equipo_visita"]
    dups = partidos_df[partidos_df.duplicated(subset=key_cols, keep=False)]
    assert dups.empty, f"Se encontraron {len(dups)} partidos duplicados:\n{dups[key_cols].head(10)}"
    same_team = partidos_df[partidos_df["equipo_local"] == partidos_df["equipo_visita"]]
    assert same_team.empty, "Existen partidos donde equipo_local == equipo_visita"


def test_goals_are_non_negative_integers(partidos_df: pd.DataFrame) -> None:
    for col in ("goles_local", "goles_visita"):
        assert partidos_df[col].notna().all(), f"Hay valores nulos en {col}"
        assert pd.api.types.is_integer_dtype(partidos_df[col]), f"{col} debe ser entero"
        assert (partidos_df[col] >= 0).all(), f"Hay goles negativos en {col}"
        assert (partidos_df[col] <= 25).all(), f"Hay goles anómalos (>25) en {col}"


def test_valid_iso_dates(partidos_df: pd.DataFrame) -> None:
    iso_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    non_null = partidos_df["fecha_partido"].dropna()
    pct_valid = len(non_null) / len(partidos_df)
    assert pct_valid >= 0.995, f"Completitud de fechas demasiado baja: {pct_valid:.4%}"

    bad_format = [val for val in non_null if not iso_re.match(str(val))]
    assert not bad_format, f"Fechas fuera de formato ISO YYYY-MM-DD: {bad_format[:10]}"

    for val in non_null:
        parsed = date.fromisoformat(str(val))
        assert date(2016, 1, 1) <= parsed <= date(2026, 12, 31), f"Fecha fuera de rango 2016-2026: {val}"


def test_strict_normalization_and_no_wiki_artifacts(
    partidos_df: pd.DataFrame,
    estadios_df: pd.DataFrame,
) -> None:
    teams_found = set(partidos_df["equipo_local"]) | set(partidos_df["equipo_visita"])
    unknown_teams = teams_found - CANONICAL_TEAMS
    assert not unknown_teams, f"Equipos fuera del catálogo canónico: {sorted(unknown_teams)}"

    stadiums_found = set(partidos_df["estadio"].dropna())
    unknown_stadiums = stadiums_found - CANONICAL_STADIUMS
    assert not unknown_stadiums, f"Estadios fuera del catálogo canónico: {sorted(unknown_stadiums)}"

    catalog_stadiums = set(estadios_df["estadio"])
    missing_in_geo = stadiums_found - catalog_stadiums
    assert not missing_in_geo, f"Estadios sin registro geográfico en estadios_chile.csv: {sorted(missing_in_geo)}"

    artifact_re = re.compile(r"\[\[|\{\{|<ref|'''")
    for col in ("jornada", "equipo_local", "equipo_visita", "estadio", "arbitro"):
        dirty = partidos_df[col].dropna().astype(str).apply(lambda s: bool(artifact_re.search(s)))
        assert not dirty.any(), f"Artefactos wikitext en columna {col}: {partidos_df.loc[dirty.index[dirty], col].head(5).tolist()}"


def test_attendance_and_closed_doors_consistency(partidos_df: pd.DataFrame) -> None:
    assert partidos_df["sin_publico"].notna().all()
    assert pd.api.types.is_bool_dtype(partidos_df["sin_publico"])
    att_non_null = partidos_df["asistencia"].dropna()
    assert (att_non_null >= 0).all(), "Existen asistencias negativas"
    closed_rows = partidos_df[partidos_df["sin_publico"]]
    assert (closed_rows["asistencia"] == 0).all(), "Cuando sin_publico=True, asistencia debe ser 0"


def test_estadios_geographic_catalog(estadios_df: pd.DataFrame) -> None:
    expected_geo_cols = [
        "estadio",
        "ciudad",
        "latitud",
        "longitud",
        "altitud_msnm",
        "capacidad",
        "superficie",
    ]
    assert list(estadios_df.columns) == expected_geo_cols
    assert estadios_df["estadio"].is_unique
    core_cols = ["estadio", "ciudad", "latitud", "longitud", "altitud_msnm", "superficie"]
    assert estadios_df[core_cols].notna().all().all(), "Hay valores nulos en columnas obligatorias de estadios_chile.csv"
    assert estadios_df["latitud"].between(-56.0, -17.0).all(), "Latitudes fuera de Chile"
    assert estadios_df["longitud"].between(-76.0, -66.0).all(), "Longitudes fuera de Chile"
    assert estadios_df["altitud_msnm"].between(0, 4500).all(), "Altitudes fuera de rango esperado"
    cap_non_null = estadios_df["capacidad"].dropna()
    assert (cap_non_null == cap_non_null.astype(int)).all(), "capacidad debe ser entera"
    assert cap_non_null.between(500, 100000).all(), "capacidad fuera de rango esperado"
    assert set(estadios_df["superficie"].unique()).issubset(VALID_SURFACES), "superficie fuera de valores permitidos"


def test_clasicos_seed_catalog(partidos_df: pd.DataFrame) -> None:
    assert CLASICOS_CSV_PATH.exists(), f"No existe {CLASICOS_CSV_PATH}"
    df = pd.read_csv(CLASICOS_CSV_PATH, keep_default_na=True)
    expected_cols = ["equipo_a", "equipo_b", "nombre_clasico", "tipo", "intensidad", "notas"]
    assert list(df.columns) == expected_cols
    assert len(df) >= 20

    active_38_teams = set(partidos_df["equipo_local"]) | set(partidos_df["equipo_visita"])
    assert len(active_38_teams) == 38

    for col in ("equipo_a", "equipo_b"):
        teams = set(df[col])
        assert teams.issubset(CANONICAL_TEAMS), f"Equipos fuera de catalogs.py en {col}: {teams - CANONICAL_TEAMS}"
        assert teams.issubset(active_38_teams), f"Equipos fuera de los 38 activos en {col}: {teams - active_38_teams}"

    assert (df["equipo_a"] != df["equipo_b"]).all(), "No puede haber un clásico de un equipo consigo mismo"

    unordered_pairs = [frozenset((a, b)) for a, b in zip(df["equipo_a"], df["equipo_b"])]
    assert len(unordered_pairs) == len(set(unordered_pairs)), "Existen pares duplicados (A-B / B-A) en clasicos_chile.csv"

    assert set(df["tipo"].unique()).issubset(VALID_RIVALRY_TYPES), "Valores inválidos en columna tipo"
    assert df["intensidad"].notna().all(), "Todos los clásicos deben tener intensidad asignada"
    assert df["intensidad"].between(0.0, 5.0).all(), "intensidad debe estar en rango [0.0, 5.0]"
    assert df["nombre_clasico"].notna().all() and df["notas"].notna().all()


def test_completeness_report_by_tournament(partidos_df: pd.DataFrame) -> None:
    expected_tournaments = {(t.division, t.torneo) for t in TOURNAMENTS}
    actual_tournaments = set(zip(partidos_df["division"], partidos_df["torneo"]))
    assert actual_tournaments == expected_tournaments, (
        f"Diferencia en torneos: faltantes={expected_tournaments - actual_tournaments}"
    )

    summary = (
        partidos_df.groupby(["division", "temporada", "torneo"], sort=True)
        .agg(
            partidos=("equipo_local", "count"),
            fechas_ok=("fecha_partido", lambda s: int(s.notna().sum())),
            estadios_ok=("estadio", lambda s: int(s.notna().sum())),
            asistencia_ok=("asistencia", lambda s: int(s.notna().sum())),
            sin_publico=("sin_publico", "sum"),
            arbitro_ok=("arbitro", lambda s: int(s.notna().sum())),
        )
        .reset_index()
    )
    summary["pct_asistencia"] = (summary["asistencia_ok"] / summary["partidos"] * 100).round(1)

    print("\n=== REPORTE DE COMPLETITUD POR TORNEO ===")
    print(summary.to_string(index=False))

    # Todos los torneos deben tener al menos 115 partidos (torneos cortos = 120, largos = 194-306)
    assert (summary["partidos"] >= 115).all(), "Algún torneo tiene menos partidos de lo esperado"


def test_unit_normalizers_and_parsers() -> None:
    assert normalize_team("U. de Chile") == ("Universidad de Chile", True)
    assert normalize_team("Deportes Magallanes") == ("Magallanes", True)
    assert normalize_team("Magallanes") == ("Magallanes", True)
    assert normalize_stadium("Monumental") == ("Estadio Monumental David Arellano", True)
    assert normalize_stadium("Iván Azócar", "Estadio Bicentenario Iván Azócar Bernales") == ("Estadio Fiscal de Talca", True)
    assert parse_fecha_iso("{{fecha|30|03|19}}, 16:30", 2019) == "2019-03-30"
    assert parse_fecha_iso("29 de julio de 2016, 20:00", 2016) == "2016-07-29"
    assert parse_score("2:1''' (1:0)") == (2, 1)
    assert parse_attendance("5.124") == (5124, False)
    assert parse_attendance("Sin público") == (0, True)
    assert parse_attendance("0{{refn|group=n.|Fase 2}}") == (0, True)
