library(readr)
library(dplyr)

# ==============================================================================
# INTENTO 9: SISTEMAS DE RATING (PI-RATINGS Y MOV-ELO + ORDERED LOGIT)
# Y ENSAMBLE CONVEXO CON M5 (WALK-FORWARD 2020-2024, 2025 SELLADO)
# ==============================================================================

ruta    <- file.path(
  Sys.getenv("USERPROFILE"),
  "Proyectos/observatorio-futbol-chileno/modulo_a_deportivo/data/partidos_features.csv"
)
pred_m5 <- readRDS(file.path(dirname(ruta), "benchmark_m5_2020_2024.rds"))

# 1. Carga y orden cronológico estricto (2016-2024)
raw_9 <- read_csv(ruta, show_col_types = FALSE) |>
  filter(!is.na(fecha_partido), !is.na(estadio), !is.na(goles_local), !is.na(goles_visita)) |>
  mutate(fecha_partido = as.Date(fecha_partido)) |>
  filter(fecha_partido < as.Date("2025-01-01"))

perfil_alt <- raw_9 |>
  group_by(equipo_local) |>
  summarise(alt_base = median(altitud_estadio_msnm, na.rm = TRUE), .groups = "drop")

partidos_9 <- raw_9 |>
  left_join(perfil_alt, by = c("equipo_visita" = "equipo_local")) |>
  mutate(
    temporada_num = suppressWarnings(as.integer(as.character(temporada))),
    choque_altura = as.integer(coalesce(altitud_estadio_msnm, 0) >= 1800 & coalesce(alt_base, 0) < 1500),
    res_ord       = factor(
      ifelse(goles_local < goles_visita, "V", ifelse(goles_local == goles_visita, "E", "L")),
      levels = c("V", "E", "L"), ordered = TRUE
    )
  ) |>
  arrange(fecha_partido, division, jornada, equipo_local, equipo_visita)

# Pre-indexación rápida
eq_all  <- sort(unique(c(partidos_9$equipo_local, partidos_9$equipo_visita)))
n_eq    <- length(eq_all)
idx_L   <- match(partidos_9$equipo_local, eq_all)
idx_V   <- match(partidos_9$equipo_visita, eq_all)
gL_all  <- partidos_9$goles_local
gV_all  <- partidos_9$goles_visita
gd_all  <- gL_all - gV_all
sH_all  <- ifelse(gd_all > 0, 1, ifelse(gd_all == 0, 0.5, 0))
alt_all <- partidos_9$choque_altura
yr_all  <- as.integer(format(partidos_9$fecha_partido, "%Y"))

# Métricas e inferencia robusta
calcular_rps <- function(p_L, p_E, g_L, g_V) {
  o_L <- as.numeric(g_L > g_V); o_E <- as.numeric(g_L == g_V)
  0.5 * ((p_L - o_L)^2 + ((p_L + p_E) - (o_L + o_E))^2)
}

calcular_logloss <- function(p_L, p_E, p_V, g_L, g_V) {
  p_obs <- ifelse(g_L > g_V, p_L, ifelse(g_L == g_V, p_E, p_V))
  -log(pmax(p_obs, 1e-15))
}

calcular_ece <- function(p, y, n_bins = 10) {
  bins <- cut(p, breaks = seq(0, 1, length.out = n_bins + 1), include.lowest = TRUE)
  n <- length(p)
  sum(tapply(seq_along(p), bins, function(idx) (length(idx) / n) * abs(mean(p[idx]) - mean(y[idx]))), na.rm = TRUE)
}

test_dm <- function(loss_ref, loss_mod) {
  d <- loss_ref - loss_mod
  sd_d <- sd(d)
  if (is.na(sd_d) || sd_d == 0) return(c(dm = 0, p_val = 1))
  dm <- mean(d) / (sd_d / sqrt(length(d)))
  c(dm = dm, p_val = 2 * pnorm(-abs(dm)))
}

boot_cluster_ci <- function(d_vec, clusters, B = 2000, seed = 1897) {
  set.seed(seed)
  idx_list <- split(seq_along(d_vec), clusters)
  n_cl <- length(idx_list)
  cl_sum <- vapply(idx_list, function(i) sum(d_vec[i]), numeric(1))
  cl_n <- lengths(idx_list)
  boots <- replicate(B, { s <- sample.int(n_cl, n_cl, replace = TRUE); sum(cl_sum[s]) / sum(cl_n[s]) })
  quantile(boots, c(0.025, 0.975), names = FALSE)
}

# ==============================================================================
# FILTROS DE RATING: PI-RATINGS (CONSTANTINOU & FENTON) Y MOV-ELO (HVATTUM & ARNTZEN)
# ==============================================================================

# 1. Pi-ratings (c = 3 estándar; si usar_alt = TRUE, descuenta altura antes del catch-up)
correr_pi <- function(par, n_obs, usar_alt = FALSE) {
  lam   <- 0.30 * plogis(par[1])
  gam   <- plogis(par[2])
  b_alt <- if (usar_alt) par[3] else 0
  c_pi  <- 3
  
  rH <- numeric(n_eq)
  rA <- numeric(n_eq)
  diff_R <- numeric(n_obs)
  gd_hat <- numeric(n_obs)
  
  for (t in seq_len(n_obs)) {
    il <- idx_L[t]; iv <- idx_V[t]
    rh <- rH[il]; ra <- rA[iv]
    diff_R[t] <- rh - ra
    
    # Diferencia de goles esperada (escala log10 original de Pi-ratings)
    eH <- ifelse(rh >= 0, 10^(rh / c_pi) - 1, -(10^(-rh / c_pi) - 1))
    eA <- ifelse(ra >= 0, 10^(ra / c_pi) - 1, -(10^(-ra / c_pi) - 1))
    g_hat <- (eH - eA) + b_alt * alt_all[t]
    gd_hat[t] <- g_hat
    
    err <- gd_all[t] - g_hat
    psi <- sign(err) * c_pi * log10(1 + abs(err))
    upd <- lam * psi
    
    rH[il] <- rh + upd
    rA[il] <- rA[il] + gam * upd
    rA[iv] <- ra - upd
    rH[iv] <- rH[iv] - gam * upd
  }
  list(diff_R = diff_R, gd_hat = gd_hat)
}

# 2. MOV-Elo (Hvattum & Arntzen, 2010: K_eff = K0 * (1 + |gd|)^delta)
correr_elo <- function(par, n_obs, usar_alt = FALSE) {
  K0    <- 100 * plogis(par[1])
  delta <- 1.5 * plogis(par[2])
  H0    <- 100 * par[3]
  b_alt <- if (usar_alt) 100 * par[4] else 0
  
  R      <- numeric(n_eq)
  diff_R <- numeric(n_obs)
  e_hat  <- numeric(n_obs)
  
  for (t in seq_len(n_obs)) {
    il <- idx_L[t]; iv <- idx_V[t]
    dR <- R[il] - R[iv]
    diff_R[t] <- dR / 400 # escalado O(1) para estabilidad en Ordered Logit
    
    eH <- 1 / (1 + 10^(-(dR + H0 + b_alt * alt_all[t]) / 400))
    e_hat[t] <- eH
    
    upd <- K0 * ((1 + abs(gd_all[t]))^delta) * (sH_all[t] - eH)
    R[il] <- R[il] + upd
    R[iv] <- R[iv] - upd
  }
  list(diff_R = diff_R, e_hat = e_hat)
}

optimizar_rating <- function(familia, n_train, idx_score, usar_alt = FALSE) {
  if (familia == "pi") {
    p0 <- if (usar_alt) c(qlogis(0.05 / 0.30), qlogis(0.60), 0.40) else c(qlogis(0.05 / 0.30), qlogis(0.60))
    fn <- function(p) {
      f <- correr_pi(p, n_train, usar_alt = usar_alt)
      mean((gd_all[idx_score] - f$gd_hat[idx_score])^2)
    }
  } else {
    p0 <- if (usar_alt) c(qlogis(15 / 100), qlogis(0.5 / 1.5), 0.70, 0.80) else c(qlogis(15 / 100), qlogis(0.5 / 1.5), 0.70)
    fn <- function(p) {
      f <- correr_elo(p, n_train, usar_alt = usar_alt)
      mean((sH_all[idx_score] - f$e_hat[idx_score])^2)
    }
  }
  optim(p0, fn, method = "Nelder-Mead", control = list(maxit = 600))$par
}

# ==============================================================================
# BLOQUE 1: TESTS WALD + LRT + AIC PARA choque_altura (2017-2024, n = 3440+)
# ==============================================================================
cat("Corriendo Bloque 1 (Tests Wald + LRT de choque_altura en Pi-ratings y MOV-Elo)...\n")
n_tot      <- nrow(partidos_9)
idx_diag   <- which(yr_all >= 2017)

p_pi_0  <- optimizar_rating("pi",  n_tot, idx_diag, usar_alt = FALSE)
p_elo_0 <- optimizar_rating("elo", n_tot, idx_diag, usar_alt = FALSE)

f_pi_0  <- correr_pi(p_pi_0,   n_tot, usar_alt = FALSE)
f_elo_0 <- correr_elo(p_elo_0, n_tot, usar_alt = FALSE)

testear_altura_olr <- function(diff_R_vec, nombre) {
  df_d <- partidos_9[idx_diag, ] |> mutate(diff_R = diff_R_vec[idx_diag])
  m0   <- MASS::polr(res_ord ~ diff_R, data = df_d, Hess = TRUE)
  m1   <- MASS::polr(res_ord ~ diff_R + choque_altura, data = df_d, Hess = TRUE)
  
  ct   <- coef(summary(m1))
  b_a  <- ct["choque_altura", "Value"]
  se_a <- ct["choque_altura", "Std. Error"]
  z_w  <- ct["choque_altura", "t value"]
  w_st <- z_w^2
  p_w  <- 2 * pnorm(-abs(z_w))
  
  lr   <- deviance(m0) - deviance(m1)
  p_lr <- pchisq(lr, df = 1, lower.tail = FALSE)
  daic <- AIC(m1) - AIC(m0)
  
  tibble(
    familia   = nombre,
    n_obs     = nrow(df_d),
    beta_alt  = round(b_a, 4),
    SE        = round(se_a, 4),
    z_Wald    = round(z_w, 3),
    W_stat    = round(w_st, 3),
    p_Wald    = round(p_w, 4),
    LR_stat   = round(lr, 3),
    p_LRT     = round(p_lr, 4),
    delta_AIC = round(daic, 2),
    sig_5pct  = (p_w < 0.05) & (p_lr < 0.05)
  )
}

tabla_b1 <- bind_rows(
  testear_altura_olr(f_pi_0$diff_R,  "Pi-ratings + OLR"),
  testear_altura_olr(f_elo_0$diff_R, "MOV-Elo + OLR")
)

cat("\n--- BLOQUE 1: WALD Y LRT PARA choque_altura (2017-2024) ---\n")
print(as.data.frame(tabla_b1), row.names = FALSE)

# ==============================================================================
# BLOQUE 2: WALK-FORWARD MULTI-TEMPORADA (2020-2024, 4 VARIANTES vs M5)
# ==============================================================================
evaluar_rating_wf <- function(familia, usar_alt, etiqueta) {
  cat(sprintf("Evaluando %s...\n", etiqueta))
  t0 <- Sys.time()
  preds_anios <- list(); params_log <- list()
  
  for (anio in 2020:2024) {
    fecha_ini <- min(partidos_9$fecha_partido[partidos_9$temporada_num == anio], na.rm = TRUE)
    n_train   <- sum(partidos_9$fecha_partido < fecha_ini)
    idx_tr    <- which(partidos_9$fecha_partido < fecha_ini & yr_all >= 2017)
    
    # 1. Optimiza hiperparámetros del rating estrictamente con pasado
    p_hat <- optimizar_rating(familia, n_train, idx_tr, usar_alt = usar_alt)
    
    if (familia == "pi") {
      params_log[[as.character(anio)]] <- tibble(
        modelo = etiqueta, anio = anio,
        lambda = round(0.30 * plogis(p_hat[1]), 4),
        gamma  = round(plogis(p_hat[2]), 4),
        b_alt  = if (usar_alt) round(p_hat[3], 3) else 0
      )
    } else {
      params_log[[as.character(anio)]] <- tibble(
        modelo = etiqueta, anio = anio,
        K0     = round(100 * plogis(p_hat[1]), 2),
        delta  = round(1.5 * plogis(p_hat[2]), 3),
        H0     = round(100 * p_hat[3], 1),
        b_alt  = if (usar_alt) round(100 * p_hat[4], 1) else 0
      )
    }
    
    # 2. Corre filtro congelado hasta el final de anio
    idx_eval <- which(partidos_9$temporada_num == anio)
    n_hasta  <- max(idx_eval)
    f_all    <- if (familia == "pi") correr_pi(p_hat, n_hasta, usar_alt = usar_alt) else correr_elo(p_hat, n_hasta, usar_alt = usar_alt)
    
    # 3. Ajusta Ordered Logit estrictamente sobre pasado (2017..anio-1)
    df_olr_tr <- partidos_9[idx_tr, ]   |> mutate(diff_R = f_all$diff_R[idx_tr])
    df_olr_te <- partidos_9[idx_eval, ] |> mutate(diff_R = f_all$diff_R[idx_eval])
    
    fit_olr <- if (usar_alt) {
      MASS::polr(res_ord ~ diff_R + choque_altura, data = df_olr_tr, Hess = FALSE)
    } else {
      MASS::polr(res_ord ~ diff_R, data = df_olr_tr, Hess = FALSE)
    }
    
    probs <- predict(fit_olr, newdata = df_olr_te, type = "probs")
    p_L <- as.numeric(probs[, "L"]); p_E <- as.numeric(probs[, "E"]); p_V <- as.numeric(probs[, "V"])
    
    preds_anios[[as.character(anio)]] <- df_olr_te |>
      transmute(
        modelo = etiqueta, temporada_num, division, jornada, fecha_partido,
        equipo_local, equipo_visita, goles_local, goles_visita,
        p_L = p_L, p_E = p_E, p_V = p_V,
        rps     = calcular_rps(p_L, p_E, goles_local, goles_visita),
        logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
      )
  }
  cat(sprintf("  -> Completado en %.1f s.\n", as.numeric(difftime(Sys.time(), t0, units = "secs"))))
  list(preds = bind_rows(preds_anios), params = bind_rows(params_log))
}

cat("\nCorriendo Bloque 2 (Walk-forward 2020-2024)...\n")
res_pi_0  <- evaluar_rating_wf("pi",  FALSE, "1. Pi-ratings (sin altura)")
res_pi_1  <- evaluar_rating_wf("pi",  TRUE,  "2. Pi-ratings (+ altura)")
res_elo_0 <- evaluar_rating_wf("elo", FALSE, "3. MOV-Elo (sin altura)")
res_elo_1 <- evaluar_rating_wf("elo", TRUE,  "4. MOV-Elo (+ altura)")

ruta_int9 <- file.path(dirname(ruta), "resultados_int9_2020_2024.rds")
saveRDS(list(pi_0 = res_pi_0, pi_1 = res_pi_1, elo_0 = res_elo_0, elo_1 = res_elo_1), ruta_int9)

llaves <- c("temporada_num", "division", "jornada", "fecha_partido", "equipo_local", "equipo_visita")
ref_m5 <- pred_m5 |> dplyr::select(all_of(llaves), cluster_jor, rps_m5 = rps, ll_m5 = logloss)

todos_9 <- bind_rows(
  pred_m5 |> mutate(modelo = "0. M5 Benchmark (Poisson L2)") |>
    dplyr::select(modelo, all_of(llaves), goles_local, goles_visita, p_L, p_E, p_V, rps, logloss),
  res_pi_0$preds, res_pi_1$preds, res_elo_0$preds, res_elo_1$preds
) |>
  inner_join(ref_m5, by = llaves)

armar_resumen <- function(df_sub, segmento) {
  df_sub |>
    group_by(modelo) |>
    summarise(
      seg      = segmento,
      n        = n(),
      rps_m    = round(mean(rps), 4),
      d_rps    = round(mean(rps - rps_m5), 4),
      CI95_lo  = round(boot_cluster_ci(rps - rps_m5, cluster_jor)[1], 4),
      CI95_hi  = round(boot_cluster_ci(rps - rps_m5, cluster_jor)[2], 4),
      DM_rps   = round(test_dm(rps_m5, rps)[["dm"]], 2),
      p_rps    = round(test_dm(rps_m5, rps)[["p_val"]], 4),
      ll_m     = round(mean(logloss), 4),
      d_ll     = round(mean(logloss - ll_m5), 4),
      DM_ll    = round(test_dm(ll_m5, logloss)[["dm"]], 2),
      p_ll     = round(test_dm(ll_m5, logloss)[["p_val"]], 4),
      ece_prom = round((calcular_ece(p_L, as.numeric(goles_local > goles_visita)) +
                          calcular_ece(p_E, as.numeric(goles_local == goles_visita)) +
                          calcular_ece(p_V, as.numeric(goles_local < goles_visita))) / 3, 4),
      .groups  = "drop"
    )
}

cat("\n--- BLOQUE 2: RATINGS + OLR vs M5 (2020-2024 | d < 0 y DM > 0 = MEJORA) ---\n")
tabla_b2 <- bind_rows(
  armar_resumen(todos_9, "GLOBAL (A+B)"),
  armar_resumen(todos_9 |> filter(division == "primera_a"), "Primera A"),
  armar_resumen(todos_9 |> filter(division == "primera_b"), "Primera B")
)
print(as.data.frame(tabla_b2), row.names = FALSE)

# ==============================================================================
# BLOQUE 3: ENSAMBLE CONVEXO (M5 + MEJOR RATING-OLR) — LINEAR & LOG OPINION POOL
# ==============================================================================
cands_rat <- list(res_pi_0$preds, res_pi_1$preds, res_elo_0$preds, res_elo_1$preds)
rps_cands <- vapply(cands_rat, function(d) mean(d$rps), numeric(1))
best_rat  <- cands_rat[[which.min(rps_cands)]]
nom_best  <- unique(best_rat$modelo)

cat(sprintf("\n--- BLOQUE 3: ENSAMBLE M5 + [%s] ---\n", nom_best))

pair_df <- pred_m5 |>
  dplyr::select(all_of(llaves), cluster_jor, goles_local, goles_visita,
                pL_m = p_L, pE_m = p_E, pV_m = p_V, rps_m5 = rps, ll_m5 = logloss) |>
  inner_join(
    best_rat |> dplyr::select(all_of(llaves), pL_r = p_L, pE_r = p_E, pV_r = p_V, rps_r = rps, ll_r = logloss),
    by = llaves
  )

cat(sprintf("Correlación entre predicciones p_L (M5 vs Rating): %.3f\n", cor(pair_df$pL_m, pair_df$pL_r)))

mezclar_probs <- function(df, w_m5, tipo = "linear") {
  P1 <- as.matrix(df[, c("pL_m", "pE_m", "pV_m")])
  P2 <- as.matrix(df[, c("pL_r", "pE_r", "pV_r")])
  if (tipo == "linear") {
    Pm <- w_m5 * P1 + (1 - w_m5) * P2
  } else {
    Pm <- (pmax(P1, 1e-15)^w_m5) * (pmax(P2, 1e-15)^(1 - w_m5))
    Pm <- Pm / rowSums(Pm)
  }
  Pm
}

# 3a. Pesos fijos 50/50 sobre los 5 años completos (2020-2024, n = 2496)
Pm_lin50 <- mezclar_probs(pair_df, 0.50, "linear")
Pm_log50 <- mezclar_probs(pair_df, 0.50, "log")

ens_50_all <- bind_rows(
  pair_df |> transmute(modelo = "0. M5 Benchmark", division, cluster_jor, goles_local, goles_visita,
                       p_L = pL_m, p_E = pE_m, p_V = pV_m, rps = rps_m5, logloss = ll_m5, rps_m5, ll_m5),
  pair_df |> transmute(modelo = paste0("1. ", nom_best), division, cluster_jor, goles_local, goles_visita,
                       p_L = pL_r, p_E = pE_r, p_V = pV_r, rps = rps_r, logloss = ll_r, rps_m5, ll_m5),
  pair_df |> transmute(modelo = "2. Linear Pool 50/50 (fijo)", division, cluster_jor, goles_local, goles_visita,
                       p_L = Pm_lin50[, 1], p_E = Pm_lin50[, 2], p_V = Pm_lin50[, 3],
                       rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
                       logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita), rps_m5, ll_m5),
  pair_df |> transmute(modelo = "3. Log Pool 50/50 (fijo)", division, cluster_jor, goles_local, goles_visita,
                       p_L = Pm_log50[, 1], p_E = Pm_log50[, 2], p_V = Pm_log50[, 3],
                       rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
                       logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita), rps_m5, ll_m5)
)

cat("\n[3a. Ensamble 50/50 a priori — 2020-2024 (n = 2496)]\n")
print(as.data.frame(bind_rows(
  armar_resumen(ens_50_all, "GLOBAL (A+B)"),
  armar_resumen(ens_50_all |> filter(division == "primera_a"), "Primera A"),
  armar_resumen(ens_50_all |> filter(division == "primera_b"), "Primera B")
)), row.names = FALSE)

# 3b. Peso w optimizado en ventana expansiva anual sin fuga (evaluado en 2021-2024, n = 1980)
ens_exp_list <- list(); w_log <- list()

for (anio in 2021:2024) {
  tr <- pair_df |> filter(temporada_num < anio)
  te <- pair_df |> filter(temporada_num == anio)
  
  w_lin <- optimize(function(w) {
    Pm <- mezclar_probs(tr, w, "linear")
    mean(calcular_rps(Pm[, 1], Pm[, 2], tr$goles_local, tr$goles_visita))
  }, interval = c(0, 1))$minimum
  
  w_log_opt <- optimize(function(w) {
    Pm <- mezclar_probs(tr, w, "log")
    mean(calcular_rps(Pm[, 1], Pm[, 2], tr$goles_local, tr$goles_visita))
  }, interval = c(0, 1))$minimum
  
  w_log[[as.character(anio)]] <- tibble(
    anio_eval = anio, n_train = nrow(tr),
    w_M5_linear = round(w_lin, 3), w_M5_log = round(w_log_opt, 3)
  )
  
  Pm_l50 <- mezclar_probs(te, 0.50, "linear")
  Pm_lopt <- mezclar_probs(te, w_lin, "linear")
  Pm_gopt <- mezclar_probs(te, w_log_opt, "log")
  
  ens_exp_list[[as.character(anio)]] <- bind_rows(
    te |> transmute(modelo = "0. M5 Benchmark", division, cluster_jor, goles_local, goles_visita,
                    p_L = pL_m, p_E = pE_m, p_V = pV_m, rps = rps_m5, logloss = ll_m5, rps_m5, ll_m5),
    te |> transmute(modelo = "1. Linear Pool 50/50 (fijo)", division, cluster_jor, goles_local, goles_visita,
                    p_L = Pm_l50[, 1], p_E = Pm_l50[, 2], p_V = Pm_l50[, 3],
                    rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
                    logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita), rps_m5, ll_m5),
    te |> transmute(modelo = "2. Linear Pool w_opt (exp.)", division, cluster_jor, goles_local, goles_visita,
                    p_L = Pm_lopt[, 1], p_E = Pm_lopt[, 2], p_V = Pm_lopt[, 3],
                    rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
                    logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita), rps_m5, ll_m5),
    te |> transmute(modelo = "3. Log Pool w_opt (exp.)", division, cluster_jor, goles_local, goles_visita,
                    p_L = Pm_gopt[, 1], p_E = Pm_gopt[, 2], p_V = Pm_gopt[, 3],
                    rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
                    logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita), rps_m5, ll_m5)
  )
}

cat("\n[Pesos w asignados a M5 por ventana expansiva (1-w va al Rating)]\n")
print(as.data.frame(bind_rows(w_log)), row.names = FALSE)

cat("\n[3b. Ensamble w optimizado vs 50/50 — 2021-2024 (n = 1980)]\n")
print(as.data.frame(armar_resumen(bind_rows(ens_exp_list), "GLOBAL 2021-24")), row.names = FALSE)
