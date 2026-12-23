library(readr)
library(dplyr)

ruta_dir <- file.path(Sys.getenv("USERPROFILE"),
                      "Proyectos/observatorio-futbol-chileno/modulo_a_deportivo/data")

cuotas <- read_csv(file.path(ruta_dir, "cuotas_2025.csv"), show_col_types = FALSE) |>
  mutate(fecha_partido = as.Date(fecha_partido))

examen <- readRDS(file.path(ruta_dir, "examen_final_2025.rds"))

# Nota: si examen_final_2025.rds es una lista, ajusta aquí al data.frame de predicciones
# (p. ej. df_pred <- examen$preds). Si ya es un data.frame, corre directo.
df_pred <- if (is.data.frame(examen)) examen else examen[[1]]
df_pred <- df_pred |> mutate(fecha_partido = as.Date(fecha_partido))

# --- 1. De-vigging: Proporcional y Método Power ---
devig_power <- function(qL, qE, qV) {
  f <- function(k) qL^k + qE^k + qV^k - 1
  k_opt <- uniroot(f, interval = c(1, 5))$root
  c(qL^k_opt, qE^k_opt, qV^k_opt)
}

cuotas_clean <- cuotas |>
  rowwise() |>
  mutate(
    qL = 1 / cuota_L, qE = 1 / cuota_E, qV = 1 / cuota_V,
    overround = qL + qE + qV,
    # Proporcional
    pL_prop = qL / overround, pE_prop = qE / overround, pV_prop = qV / overround,
    # Power
    pwr = list(devig_power(qL, qE, qV)),
    pL_mkt = pwr[[1]], pE_mkt = pwr[[2]], pV_mkt = pwr[[3]]
  ) |>
  ungroup() |>
  select(-pwr)

# --- 2. Cruce exacto 1-a-1 ---
llaves <- c("fecha_partido", "division", "equipo_local", "equipo_visita")
df <- inner_join(df_pred, cuotas_clean, by = llaves)
cat(sprintf("Partidos emparejados: %d / %d\n\n", nrow(df), nrow(cuotas)))

# --- 3. Métricas RPS, Log-Loss y ECE ---
calc_rps <- function(pL, pE, oL, oE) {
  0.5 * ((pL - oL)^2 + ((pL + pE) - (oL + oE))^2)
}

calc_ll <- function(pL, pE, pV, oL, oE) {
  p_obs <- ifelse(oL == 1, pL, ifelse(oE == 1, pE, pV))
  -log(pmax(p_obs, 1e-15))
}

calc_ece <- function(pL, pE, pV, oL, oE, oV, bins = 10) {
  ece_1d <- function(p, y) {
    g <- cut(p, breaks = quantile(p, probs = seq(0, 1, length.out = bins + 1)),
             include.lowest = TRUE)
    tapply(seq_along(p), g, function(idx) {
      (length(idx) / length(p)) * abs(mean(y[idx]) - mean(p[idx]))
    }) |> sum(na.rm = TRUE)
  }
  mean(c(ece_1d(pL, oL), ece_1d(pE, oE), ece_1d(pV, oV)))
}

df <- df |>
  mutate(
    oL = as.numeric(goles_local > goles_visita),
    oE = as.numeric(goles_local == goles_visita),
    oV = as.numeric(goles_local < goles_visita),
    rps_mkt_prop = calc_rps(pL_prop, pE_prop, oL, oE),
    ll_mkt_prop  = calc_ll(pL_prop, pE_prop, pV_prop, oL, oE),
    rps_mkt_pwr  = calc_rps(pL_mkt, pE_mkt, oL, oE),
    ll_mkt_pwr   = calc_ll(pL_mkt, pE_mkt, pV_mkt, oL, oE)
  )

cat("=== MERCADO DE CIERRE 2025 (BETEXPLORER) ===\n")
for (seg in c("Global", "primera_a", "primera_b")) {
  sub <- if (seg == "Global") df else filter(df, division == seg)
  cat(sprintf(
    "%-10s (n=%3d) | Prop: RPS=%.4f LL=%.4f ECE=%.4f | Power: RPS=%.4f LL=%.4f ECE=%.4f\n",
    seg, nrow(sub),
    mean(sub$rps_mkt_prop), mean(sub$ll_mkt_prop),
    calc_ece(sub$pL_prop, sub$pE_prop, sub$pV_prop, sub$oL, sub$oE, sub$oV),
    mean(sub$rps_mkt_pwr), mean(sub$ll_mkt_pwr),
    calc_ece(sub$pL_mkt, sub$pE_mkt, sub$pV_mkt, sub$oL, sub$oE, sub$oV)
  ))
}

# Verificación rápida de columnas de df_pred
cat("Columnas de df_pred:", paste(names(df_pred), collapse = ", "), "\n")
if ("modelo" %in% names(df_pred)) {
  cat("Modelos en df_pred:", paste(unique(df_pred$modelo), collapse = " | "), "\n\n")
}

# --- Función DM + Bootstrap agrupado por jornada (B = 2000, seed = 1897) ---
test_dm_boot <- function(loss_mod, loss_ref, cluster_id, B = 2000, seed = 1897) {
  d_diff <- loss_mod - loss_ref          # < 0 indica que mod mejora a ref
  d_gain <- loss_ref - loss_mod          # > 0 indica mejora (convención DM)
  dm_stat <- mean(d_gain) / (sd(d_gain) / sqrt(length(d_gain)))
  p_val   <- 2 * pnorm(-abs(dm_stat))
  
  set.seed(seed)
  cl_list <- split(d_diff, cluster_id)
  n_cl    <- length(cl_list)
  boot_m  <- replicate(B, {
    idx <- sample.int(n_cl, n_cl, replace = TRUE)
    mean(unlist(cl_list[idx], use.names = FALSE))
  })
  ci <- quantile(boot_m, c(0.025, 0.975), names = FALSE)
  c(delta = mean(d_diff), dm = dm_stat, p = p_val, ci_lo = ci[1], ci_hi = ci[2])
}

# --- Seleccionar Pool 65/35 y M5 (1 fila por partido -> n = 480 exacto) ---
mod_pool <- grep("65/35", unique(df_pred$modelo), value = TRUE)[1]
mod_m5   <- grep("M5", unique(df_pred$modelo), value = TRUE)[1]
mod_elo  <- grep("MOV-Elo", unique(df_pred$modelo), value = TRUE)[1]

df_base <- df_pred |>
  filter(modelo == mod_pool) |>
  inner_join(cuotas_clean, by = llaves) |>
  mutate(
    oL = as.numeric(goles_local > goles_visita),
    oE = as.numeric(goles_local == goles_visita),
    oV = as.numeric(goles_local < goles_visita),
    cluster = paste(division, jornada, sep = "_"),
    rps_pool = calc_rps(p_L, p_E, oL, oE),
    ll_pool  = calc_ll(p_L, p_E, p_V, oL, oE),
    rps_mkt  = calc_rps(pL_mkt, pE_mkt, oL, oE),
    ll_mkt   = calc_ll(pL_mkt, pE_mkt, pV_mkt, oL, oE)
  )

cat(sprintf("Cruce limpio 1-a-1: n = %d partidos\n\n", nrow(df_base)))

# 1. Comparación Pool 65/35 vs Mercado (Power) por segmento
cat("=== POOL 65/35 vs MERCADO DE CIERRE (POWER) ===\n")
for (seg in c("Global", "primera_a", "primera_b")) {
  sub <- if (seg == "Global") df_base else filter(df_base, division == seg)
  r_rps <- test_dm_boot(sub$rps_pool, sub$rps_mkt, sub$cluster)
  r_ll  <- test_dm_boot(sub$ll_pool,  sub$ll_mkt,  sub$cluster)
  cat(sprintf(
    "%-10s (n=%3d) | RPS: Pool=%.4f vs Mkt=%.4f (Δ=%+.4f, IC95%%=[%+.4f,%+.4f], p=%.4f)\n",
    seg, nrow(sub), mean(sub$rps_pool), mean(sub$rps_mkt),
    r_rps["delta"], r_rps["ci_lo"], r_rps["ci_hi"], r_rps["p"]
  ))
  cat(sprintf(
    "%-10s         | LL : Pool=%.4f vs Mkt=%.4f (Δ=%+.4f, IC95%%=[%+.4f,%+.4f], p=%.4f)\n",
    "", mean(sub$ll_pool), mean(sub$ll_mkt),
    r_ll["delta"], r_ll["ci_lo"], r_ll["ci_hi"], r_ll["p"]
  ))
}

# 2. Correlación de probabilidades (Pool 65/35 vs Mercado)
cat(sprintf(
  "\nCorrelación Pool 65/35 vs Mercado -> p_L: %.3f | p_E: %.3f | p_V: %.3f\n",
  cor(df_base$p_L, df_base$pL_mkt),
  cor(df_base$p_E, df_base$pE_mkt),
  cor(df_base$p_V, df_base$pV_mkt)
))

# 3. Submuestra de choque de altitud (si la columna existe en df_base)
if ("choque_altura" %in% names(df_base)) {
  sub_alt <- filter(df_base, choque_altura == 1)
  r_alt <- test_dm_boot(sub_alt$rps_pool, sub_alt$rps_mkt, sub_alt$cluster)
  cat(sprintf(
    "Altitud (n=%d)   | RPS: Pool=%.4f vs Mkt=%.4f (Δ=%+.4f, p=%.4f) | LL: Pool=%.4f vs Mkt=%.4f\n",
    nrow(sub_alt), mean(sub_alt$rps_pool), mean(sub_alt$rps_mkt),
    r_alt["delta"], r_alt["p"], mean(sub_alt$ll_pool), mean(sub_alt$ll_mkt)
  ))
}

# 4. Test exploratorio de abarcamiento (encompassing): w * Mercado + (1-w) * Pool
opt_w <- function(sub, metrica = "rps") {
  fn <- function(w) {
    pL <- w * sub$pL_mkt + (1 - w) * sub$p_L
    pE <- w * sub$pE_mkt + (1 - w) * sub$p_E
    pV <- w * sub$pV_mkt + (1 - w) * sub$p_V
    if (metrica == "rps") mean(calc_rps(pL, pE, sub$oL, sub$oE))
    else mean(calc_ll(pL, pE, pV, sub$oL, sub$oE))
  }
  res <- optimize(fn, interval = c(0, 1))
  c(w_mkt = res$minimum, loss_comb = res$objective)
}

cat("\n=== TEST EXPLORATORIO DE ABARCAMIENTO (w*Mercado + (1-w)*Pool) ===\n")
for (seg in c("Global", "primera_a", "primera_b")) {
  sub <- if (seg == "Global") df_base else filter(df_base, division == seg)
  wr <- opt_w(sub, "rps"); wl <- opt_w(sub, "ll")
  cat(sprintf(
    "%-10s | Óptimo RPS: w_mkt=%.3f (RPS=%.4f vs Mkt=%.4f) | Óptimo LL: w_mkt=%.3f (LL=%.4f vs Mkt=%.4f)\n",
    seg, wr["w_mkt"], wr["loss_comb"], mean(sub$rps_mkt),
    wl["w_mkt"], wl["loss_comb"], mean(sub$ll_mkt)
  ))
}
