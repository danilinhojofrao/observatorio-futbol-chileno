"""Procesa los archivos Excel manuales en modulo_a_deportivo/data/:
1. clasicos_intensidad.xlsx -> actualiza modulo_a_deportivo/data/clasicos_chile.csv
2. valor_mercado_planteles_2016_2026.xlsx -> genera modulo_a_deportivo/data/valores_plantel_2016_2026.csv

No modifica partidos_chile_2016_2026.parquet.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from catalogs import CANONICAL_TEAMS, normalize_team
else:
    from .catalogs import CANONICAL_TEAMS, normalize_team

MODULE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = MODULE_DIR / "data"

MATCHES_PARQUET = DATA_DIR / "partidos_chile_2016_2026.parquet"
CLASICOS_XLSX = DATA_DIR / "clasicos_intensidad.xlsx"
CLASICOS_CSV = DATA_DIR / "clasicos_chile.csv"
VALORES_XLSX = DATA_DIR / "valor_mercado_planteles_2016_2026.xlsx"
VALORES_CSV = DATA_DIR / "valores_plantel_2016_2026.csv"

SEASON_ORDER = [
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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _parse_numeric_value(val: object) -> float:
    """Convierte números con posibles símbolos de moneda o comas decimales a float (>0 o NaN)."""
    if val is None or pd.isna(val):
        return np.nan
    if isinstance(val, (int, float, np.number)):
        fval = float(val)
        return fval if fval > 0 else np.nan
    s = str(val).strip()
    if not s or s.lower() in ("-", "—", "nan", "n/a", "s/i"):
        return np.nan
    s = re.sub(r"[€$£\s]|eur|mill\.?|m\b", "", s, flags=re.I)
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    elif "," in s and "." in s:
        # Ej. 1.234,56 -> 1234.56
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        fval = float(s)
        return fval if fval > 0 else np.nan
    except ValueError:
        return np.nan


def _normalize_season_label(raw_season: object) -> str:
    """Alinea las temporadas del Excel con las etiquetas de partidos_chile_2016_2026.parquet."""
    s = str(raw_season).strip()
    if s in SEASON_ORDER:
        return s
    m = re.match(r"^(\d{4})(?:\.0)?$", s)
    if m:
        year = int(m.group(1))
        return "2016-17" if year == 2016 else str(year)
    raise ValueError(f"Temporada no reconocida: {raw_season!r}")


def _strict_normalize_club(raw_name: str, active_38: set[str], corrections: dict[str, str]) -> str:
    raw_clean = str(raw_name).strip()
    canon, ok = normalize_team(raw_clean)
    if not ok or canon not in CANONICAL_TEAMS or canon not in active_38:
        raise ValueError(
            f"Equipo no reconocido o fuera de los 38 clubes oficiales: {raw_clean!r} -> {canon!r}"
        )
    if raw_clean != canon:
        corrections[raw_clean] = canon
    return canon


def process_clasicos(active_38: set[str]) -> tuple[pd.DataFrame, dict[str, str]]:
    """Actualiza clasicos_chile.csv desde clasicos_intensidad.xlsx preservando metadatos."""
    old_meta = pd.read_csv(CLASICOS_CSV)
    meta_by_pair: dict[frozenset[str], dict[str, str]] = {}
    for row in old_meta.itertuples(index=False):
        pair = frozenset((str(row.equipo_a), str(row.equipo_b)))
        meta_by_pair[pair] = {
            "nombre_clasico": str(row.nombre_clasico),
            "tipo": str(row.tipo),
            "notas": str(row.notas),
        }

    raw_df = pd.read_excel(CLASICOS_XLSX)
    cols_lower = {c.lower().strip(): c for c in raw_df.columns}
    col_a = cols_lower["equipo_a"]
    col_b = cols_lower["equipo_b"]

    # Detectar si existen dos columnas separadas de evaluadores o una columna ya promediada
    eval_cols = [
        c
        for c in raw_df.columns
        if c not in (col_a, col_b)
        and re.search(r"eval|punt|nota|juez|r1|r2|intensidad", str(c), flags=re.I)
    ]
    two_evaluators = len(eval_cols) >= 2 and "intensidad" not in cols_lower

    if two_evaluators:
        e1_col, e2_col = eval_cols[0], eval_cols[1]
        s1 = pd.to_numeric(raw_df[e1_col], errors="coerce")
        s2 = pd.to_numeric(raw_df[e2_col], errors="coerce")
        corr = float(s1.corr(s2))
        logger.info("Detectados 2 evaluadores (%s, %s). Correlación Pearson: %.4f", e1_col, e2_col, corr)
        raw_df["intensidad"] = (s1 + s2) / 2.0
    else:
        int_col = cols_lower["intensidad"]
        raw_df["intensidad"] = pd.to_numeric(raw_df[int_col], errors="coerce")
        logger.info(
            "clasicos_intensidad.xlsx ya viene promediado en columna '%s' (%d filas, rango %.3f–%.3f).",
            int_col,
            len(raw_df),
            float(raw_df["intensidad"].min()),
            float(raw_df["intensidad"].max()),
        )

    corrections: dict[str, str] = {}
    seen_pairs: set[frozenset[str]] = set()
    rows = []

    for row in raw_df.itertuples(index=False):
        a = _strict_normalize_club(getattr(row, col_a), active_38, corrections)
        b = _strict_normalize_club(getattr(row, col_b), active_38, corrections)
        if a == b:
            raise ValueError(f"Clásico inválido con equipo repetido: {a}")
        eq_a, eq_b = sorted((a, b))
        pair = frozenset((eq_a, eq_b))
        if pair in seen_pairs:
            raise ValueError(f"Par duplicado en clasicos_intensidad.xlsx: {eq_a} - {eq_b}")
        seen_pairs.add(pair)

        intens = float(row.intensidad)
        if pd.isna(intens) or not (0.0 <= intens <= 5.0):
            raise ValueError(f"Intensidad fuera de [0.0, 5.0] para {eq_a} - {eq_b}: {intens}")

        meta = meta_by_pair.get(
            pair,
            {"nombre_clasico": f"Clásico {eq_a} - {eq_b}", "tipo": "regional", "notas": "Agregado desde Excel manual."},
        )
        rec = {
            "equipo_a": eq_a,
            "equipo_b": eq_b,
            "nombre_clasico": meta["nombre_clasico"],
            "tipo": meta["tipo"],
            "intensidad": round(intens, 4),
            "notas": meta["notas"],
        }
        if two_evaluators:
            rec[eval_cols[0]] = getattr(row, eval_cols[0])
            rec[eval_cols[1]] = getattr(row, eval_cols[1])
        rows.append(rec)

    out_df = pd.DataFrame(rows)
    out_df.to_csv(CLASICOS_CSV, index=False, encoding="utf-8")
    logger.info("Actualizado %s (%d rivalidades únicas, 0 duplicados).", CLASICOS_CSV, len(out_df))
    return out_df, corrections


def _select_best_values_sheet(xlsx_path: Path) -> str:
    """Elige la hoja con mayor cantidad de filas no vacías (Hoja2 en el Excel manual)."""
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    best_sheet = wb.sheetnames[0]
    best_count = -1
    for sh in wb.sheetnames:
        df = pd.read_excel(xlsx_path, sheet_name=sh)
        non_empty = int(df.dropna(how="all").shape[0])
        if non_empty > best_count:
            best_count = non_empty
            best_sheet = sh
    wb.close()
    return best_sheet


def process_valores_plantel(matches_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, str], list[dict[str, object]]]:
    """Normaliza valor_mercado_planteles_2016_2026.xlsx -> valores_plantel_2016_2026.csv."""
    active_38 = set(matches_df["equipo_local"]) | set(matches_df["equipo_visita"])
    sheet = _select_best_values_sheet(VALORES_XLSX)
    raw = pd.read_excel(VALORES_XLSX, sheet_name=sheet).dropna(how="all")
    logger.info("Leyendo hoja '%s' de %s (%d filas).", sheet, VALORES_XLSX.name, len(raw))

    # Construir mapa real (temporada, equipo) -> division desde partidos_chile_2016_2026.parquet
    real_team_div: dict[tuple[str, str], str] = {}
    for row in matches_df[["temporada", "division", "equipo_local", "equipo_visita"]].itertuples(index=False):
        real_team_div[(str(row.temporada), str(row.equipo_local))] = str(row.division)
        real_team_div[(str(row.temporada), str(row.equipo_visita))] = str(row.division)

    corrections: dict[str, str] = {}
    records: list[dict[str, object]] = []
    for row in raw.itertuples(index=False):
        temp = _normalize_season_label(row.temporada)
        div = str(row.division).strip().lower()
        eq = _strict_normalize_club(str(row.equipo), active_38, corrections)
        val = _parse_numeric_value(row.valor_plantel_eur_m)
        records.append(
            {
                "temporada": temp,
                "division_excel": div,
                "equipo": eq,
                "valor_plantel_eur_m": val,
                "matches_real_div": real_team_div.get((temp, eq)) == div,
            }
        )

    df = pd.DataFrame(records)

    # Resolver duplicados (temporada, equipo) quedándonos estrictamente con la división real en el torneo
    discarded: list[dict[str, object]] = []
    dup_mask = df.duplicated(subset=["temporada", "equipo"], keep=False)
    if dup_mask.any():
        for (temp, eq), grp in df[dup_mask].groupby(["temporada", "equipo"]):
            keep_rows = grp[grp["matches_real_div"]]
            drop_rows = grp[~grp["matches_real_div"]]
            if len(keep_rows) == 1:
                for dr in drop_rows.to_dict("records"):
                    discarded.append(dr)
            else:
                # Si ambos coinciden o ninguno, descartar duplicado manteniendo primero
                for dr in grp.iloc[1:].to_dict("records"):
                    discarded.append(dr)

    df = df.sort_values(["temporada", "equipo", "matches_real_div"], ascending=[True, True, False])
    df = df.drop_duplicates(subset=["temporada", "equipo"], keep="first")

    # Alinear con el universo exacto de (temporada, equipo) presentes en partidos_chile_2016_2026.parquet
    season_rank = {s: idx for idx, s in enumerate(SEASON_ORDER)}
    universe = pd.DataFrame(
        [{"temporada": t, "equipo": eq, "_div_real": d} for (t, eq), d in real_team_div.items()]
    )
    merged = universe.merge(
        df[["temporada", "equipo", "valor_plantel_eur_m"]],
        on=["temporada", "equipo"],
        how="left",
    )

    # Garantizar estrictamente: positivo o NaN (nunca 0)
    merged.loc[merged["valor_plantel_eur_m"] <= 0, "valor_plantel_eur_m"] = np.nan
    merged["_srank"] = merged["temporada"].map(season_rank)
    merged = merged.sort_values(["_srank", "_div_real", "equipo"]).reset_index(drop=True)

    out_df = merged[["temporada", "equipo", "valor_plantel_eur_m"]].copy()
    out_df.to_csv(VALORES_CSV, index=False, encoding="utf-8")
    logger.info(
        "Exportado %s (%d equipo-temporadas; %d con valor positivo, %d NaN).",
        VALORES_CSV,
        len(out_df),
        int(out_df["valor_plantel_eur_m"].notna().sum()),
        int(out_df["valor_plantel_eur_m"].isna().sum()),
    )
    return out_df, corrections, discarded


def main() -> None:
    matches_df = pd.read_parquet(MATCHES_PARQUET)
    active_38 = set(matches_df["equipo_local"]) | set(matches_df["equipo_visita"])

    _, cla_corr = process_clasicos(active_38)
    val_df, val_corr, discarded = process_valores_plantel(matches_df)

    all_corr = {**cla_corr, **val_corr}
    print("\n=== TABLA DE EQUIVALENCIAS DE NOMBRES CORREGIDOS ===")
    if all_corr:
        for raw, canon in sorted(all_corr.items()):
            print(f"  {raw!r} -> {canon!r}")
    else:
        print("  (Sin nombres corregidos)")

    if discarded:
        print("\n=== FILAS DUPLICADAS DESCARTADAS POR DIVISIÓN OBSOLETA ===")
        for d in discarded:
            print(
                f"  temporada={d['temporada']} | equipo={d['equipo']} | "
                f"division_excel={d['division_excel']} | valor={d['valor_plantel_eur_m']}"
            )

    missing_rows = val_df[val_df["valor_plantel_eur_m"].isna()]
    if not missing_rows.empty:
        print("\n=== EQUIPO-TEMPORADAS FALTANTES (QUEDAN COMO NaN) ===")
        print(missing_rows.to_string(index=False))


if __name__ == "__main__":
    main()
