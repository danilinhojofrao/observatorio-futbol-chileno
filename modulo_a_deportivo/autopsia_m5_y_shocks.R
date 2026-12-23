library(readr)
library(dplyr)

# ==============================================================================
# AUTOPSIA M5 (2020-2024): ASCENDIDOS, COPA INTERNACIONAL Y DESCOMPOSICIÓN VAR
# ==============================================================================

ruta    <- file.path(
  Sys.getenv("USERPROFILE"),
  "Proyectos/observatorio-futbol-chileno/modulo_a_deportivo/data/partidos_features.csv"
)
pred_m5 <- readRDS(file.path(dirname(ruta), "benchmark_m5_2020_2024.rds"))

raw_aut <- read_csv(ruta, show_col_types = FALSE) |>
  filter(!is.na(fecha_partido), !is.na(estadio), !is.na(goles_local), !is.na(goles_visita)) |>
  mutate(
    fecha_partido = as.Date(fecha_partido),
    temporada_num = suppressWarnings(as.integer(as.character(temporada)))
  ) |>
  filter(temporada_num %in% 2019:2024)

# 1. Reconstrucción de tablas finales (2019-2023) para clasificar temporada t (2020-2024)
tres_grandes <- c("Colo-Colo", "Universidad de Chile", "Universidad Católica")

tablas_anuales <- bind_rows(
  raw_aut |> transmute(temporada_num, division, equipo = equipo_local,
                       gf = goles_local, gc = goles_visita,
                       pts = ifelse(goles_local > goles_visita, 3L, ifelse(goles_local == goles_visita, 1L, 0L))),
  raw_aut |> transmute(temporada_num, division, equipo = equipo_visita,
                       gf = goles_visita, gc = goles_local,
                       pts = ifelse(goles_visita > goles_local, 3L, ifelse(goles_visita == goles_local, 1L, 0L)))
) |>
  group_by(temporada_num, division, equipo) |>
  summarise(pts = sum(pts), dg = sum(gf - gc), gf = sum(gf), .groups = "drop") |>
  arrange(temporada_num, division, desc(pts), desc(dg), desc(gf)) |>
  group_by(temporada_num, division) |>
  mutate(pos_prev = row_number()) |>
  ungroup()

# Flags por equipo-temporada (t = 2020..2024 usando estrictamente t - 1)
equipos_t <- tablas_anuales |>
  filter(temporada_num %in% 2020:2024) |>
  dplyr::select(temporada_num, division, equipo) |>
  left_join(
    tablas_anuales |> transmute(temporada_num = temporada_num + 1L, equipo,
                                div_prev = division, pos_prev = pos_prev),
    by = c("temporada_num", "equipo")
  ) |>
  mutate(
    asc_A          = as.integer(division == "primera_a" & coalesce(div_prev, "") == "primera_b"),
    asc_B          = as.integer(division == "primera_b" & is.na(div_prev)),
    desc_B         = as.integer(division == "primera_b" & coalesce(div_prev, "") == "primera_a"),
    copa_no_grande = as.integer(division == "primera_a" & coalesce(div_prev, "") == "primera_a" &
                                  coalesce(pos_prev, 99L) <= 7L & !(equipo %in% tres_grandes))
  )

cat("--- AUDITORÍA DE PROXY: CLUBES MARCADOS EN copa_no_grande (TOP 7 t-1) ---\n")
equipos_t |>
  filter(copa_no_grande == 1L) |>
  group_by(temporada_num) |>
  summarise(clubes = paste(equipo, collapse = ", "), .groups = "drop") |>
  as.data.frame() |>
  print(row.names = FALSE)

cat("\n--- AUDITORÍA: RECIÉN ASCENDIDOS DETECTADOS (A y B) ---\n")
equipos_t |>
  filter(asc_A == 1L | asc_B == 1L) |>
  group_by(temporada_num, division) |>
  summarise(ascendidos = paste(equipo, collapse = ", "), .groups = "drop") |>
  as.data.frame() |>
  print(row.names = FALSE)

# Unimos flags a las predicciones fuera de muestra de M5
m5_aug <- pred_m5 |>
  mutate(
    jor_num  = suppressWarnings(as.integer(gsub("\\D", "", jornada))),
    tramo    = case_when(jor_num <= 7 ~ "1. Fechas 1-7",
                         jor_num <= 22 ~ "2. Fechas 8-22",
                         TRUE ~ "3. Fechas 23+"),
    es_S1    = as.integer(as.integer(format(fecha_partido, "%m")) <= 6L)
  ) |>
  left_join(
    equipos_t |> dplyr::select(temporada_num, division, equipo_local = equipo,
                               asc_A_L = asc_A, asc_B_L = asc_B, desc_B_L = desc_B, copa_L = copa_no_grande),
    by = c("temporada_num", "division", "equipo_local")
  ) |>
  left_join(
    equipos_t |> dplyr::select(temporada_num, division, equipo_visita = equipo,
                               asc_A_V = asc_A, asc_B_V = asc_B, desc_B_V = desc_B, copa_V = copa_no_grande),
    by = c("temporada_num", "division", "equipo_visita")
  )

# ==============================================================================
# BLOQUE 1: AUTOPSIA DESCRIPTIVA DEL ERROR DE M5 (2020-2024)
# ==============================================================================
cat("\n--- BLOQUE 1a: RPS Y LOG-LOSS DE M5 POR ETAPA DEL TORNEO ---\n")
m5_aug |>
  group_by(tramo) |>
  summarise(
    n         = n(),
    rps       = round(mean(rps), 4),
    logloss   = round(mean(logloss), 4),
    goles_esp = round(mean(lam + mu), 2),
    goles_obs = round(mean(goles_local + goles_visita), 2),
    .groups   = "drop"
  ) |>
  as.data.frame() |>
  print(row.names = FALSE)

# Formato largo (2 filas por partido: 4,992 observaciones equipo-partido)
df_long <- bind_rows(
  m5_aug |> transmute(
    temporada_num, division, tramo, es_S1, goles = goles_local, tasa_m5 = lam,
    asc_A_at = asc_A_L, asc_A_df = asc_A_V,
    asc_B_at = asc_B_L, asc_B_df = asc_B_V,
    desc_B_at = desc_B_L, desc_B_df = desc_B_V,
    copa_at = copa_L, copa_df = copa_V
  ),
  m5_aug |> transmute(
    temporada_num, division, tramo, es_S1, goles = goles_visita, tasa_m5 = mu,
    asc_A_at = asc_A_V, asc_A_df = asc_A_L,
    asc_B_at = asc_B_V, asc_B_df = asc_B_L,
    desc_B_at = desc_B_V, desc_B_df = desc_B_L,
    copa_at = copa_V, copa_df = copa_L
  )
) |>
  mutate(
    # Efecto neto (+1 cuando el equipo ataca, -1 cuando defiende)
    # beta < 0 => M5 SOBREESTIMA al equipo (anota menos y recibe más de lo esperado)
    net_asc_A    = asc_A_at  - asc_A_df,
    net_asc_A_F7 = (asc_A_at - asc_A_df) * as.integer(tramo == "1. Fechas 1-7"),
    net_asc_B    = asc_B_at  - asc_B_df,
    net_desc_B   = desc_B_at - desc_B_df,
    net_copa     = copa_at   - copa_df,
    net_copa_S1  = (copa_at  - copa_df) * es_S1,
    net_copa_S2  = (copa_at  - copa_df) * (1L - es_S1)
  )

cat("\n--- BLOQUE 1b: SESGO DE GOLES A FAVOR (OBS - ESP) POR GRUPO ---\n")
resumen_grupo <- function(cond, nombre) {
  sub <- df_long |> filter({{ cond }})
  tibble(
    grupo      = nombre,
    n_eq_part  = nrow(sub),
    gf_esp     = round(mean(sub$tasa_m5), 3),
    gf_obs     = round(mean(sub$goles), 3),
    sesgo_gf   = round(mean(sub$goles - sub$tasa_m5), 3)
  )
}
bind_rows(
  resumen_grupo(asc_A_at == 1L,              "Recién ascendido a Primera A (todo el año)"),
  resumen_grupo(asc_A_at == 1L & tramo == "1. Fechas 1-7", "Recién ascendido a Primera A (Fechas 1-7)"),
  resumen_grupo(asc_B_at == 1L,              "Recién ascendido a Primera B"),
  resumen_grupo(desc_B_at == 1L,             "Recién descendido a Primera B"),
  resumen_grupo(copa_at == 1L,               "Copa no-grande (todo el año)"),
  resumen_grupo(copa_at == 1L & es_S1 == 1L, "Copa no-grande (Semestre 1: Ene-Jun)"),
  resumen_grupo(copa_at == 1L & es_S1 == 0L, "Copa no-grande (Semestre 2: Jul-Dic)")
) |> as.data.frame() |> print(row.names = FALSE)

# ==============================================================================
# BLOQUE 2: TESTS WALD + LRT EN GLM POISSON CON OFFSET(LOG(TASA_M5))
# ==============================================================================
m0_off <- glm(goles ~ 1, offset = log(tasa_m5), family = poisson(), data = df_long)

testear_shock <- function(var_col, etiqueta) {
  f1 <- as.formula(paste("goles ~ 1 +", var_col))
  m1 <- glm(f1, offset = log(tasa_m5), family = poisson(), data = df_long)
  ct <- summary(m1)$coefficients[var_col, ]
  lr <- deviance(m0_off) - deviance(m1)
  p_lr <- pchisq(lr, df = 1, lower.tail = FALSE)
  tibble(
    hipotesis = etiqueta,
    beta_neto = round(ct["Estimate"], 4),
    SE        = round(ct["Std. Error"], 4),
    z_Wald    = round(ct["z value"], 3),
    p_Wald    = round(ct["Pr(>|z|)"], 4),
    LR_stat   = round(lr, 3),
    p_LRT     = round(p_lr, 4),
    delta_AIC = round(AIC(m1) - AIC(m0_off), 2),
    sig_5pct  = (ct["Pr(>|z|)"] < 0.05) & (p_lr < 0.05)
  )
}

cat("\n--- BLOQUE 2: WALD + LRT SOBRE RESIDUOS DE M5 (beta < 0 => M5 sobreestima) ---\n")
bind_rows(
  testear_shock("net_asc_A",    "Ascendido Primera A (año completo)"),
  testear_shock("net_asc_A_F7", "Ascendido Primera A (solo Fechas 1-7)"),
  testear_shock("net_asc_B",    "Ascendido Primera B"),
  testear_shock("net_desc_B",   "Descendido a Primera B"),
  testear_shock("net_copa",     "Copa internacional no-grande (año completo)"),
  testear_shock("net_copa_S1",  "Copa internacional no-grande (Semestre 1)"),
  testear_shock("net_copa_S2",  "Copa internacional no-grande (Semestre 2)")
) |> as.data.frame() |> print(row.names = FALSE)

# ==============================================================================
# BLOQUE 3: DESCOMPOSICIÓN DE VARIANZA Y PSEUDO-R2 DE M5 (FUERA DE MUESTRA)
# ==============================================================================
m_null    <- glm(goles ~ 1, family = poisson(), data = df_long)
ll_null   <- as.numeric(logLik(m_null))
ll_m5     <- sum(dpois(df_long$goles, df_long$tasa_m5, log = TRUE))
pseudo_r2 <- 1 - (ll_m5 / ll_null)

var_obs       <- var(df_long$goles)
ruido_poisson <- mean(df_long$tasa_m5)
senal_m5      <- var(df_long$tasa_m5)
disp_oos      <- mean((df_long$goles - df_long$tasa_m5)^2 / df_long$tasa_m5)

cat("\n--- BLOQUE 3: RADIÓGRAFA ECONOMÉTRICA DEL ERROR (M5 OOS, n = 4992) ---\n")
cat(sprintf("Pseudo-R2 de McFadden (OOS):              %.2f%%\n", pseudo_r2 * 100))
cat(sprintf("Varianza total observada Var(G):          %.4f\n", var_obs))
cat(sprintf("  -> Ruido irreducible Poisson E[lam]:    %.4f (%.1f%% de Var total)\n",
            ruido_poisson, 100 * ruido_poisson / var_obs))
cat(sprintf("  -> Señal explicada por M5 Var(lam):     %.4f (%.1f%% de Var total)\n",
            senal_m5, 100 * senal_m5 / var_obs))
cat(sprintf("Dispersión residual OOS (Pearson chi2/n): %.4f (ideal = 1.00)\n", disp_oos))
