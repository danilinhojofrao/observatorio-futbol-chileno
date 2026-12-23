library(readr)
library(dplyr)

ruta <- file.path(
  Sys.getenv("USERPROFILE"),
  "Proyectos/observatorio-futbol-chileno/modulo_a_deportivo/data/partidos_features.csv"
)

raw_glm <- read_csv(ruta, show_col_types = FALSE) |>
  filter(!is.na(fecha_partido), !is.na(estadio), !is.na(goles_local), !is.na(goles_visita)) |>
  mutate(
    fecha_partido   = as.Date(fecha_partido),
    sin_publico_num = ifelse(toupper(as.character(sin_publico)) == "TRUE", 1L, 0L),
    es_covid        = as.integer(fecha_partido >= as.Date("2020-03-14") &
                                   fecha_partido <= as.Date("2021-12-31"))
  ) |>
  filter(fecha_partido < as.Date("2025-01-01"))

# Perfil de altitud base (calculado solo hasta 2024)
perfil_alt <- raw_glm |>
  group_by(equipo_local) |>
  summarise(alt_base = median(altitud_estadio_msnm, na.rm = TRUE), .groups = "drop")

# Contraste limpio: fútbol con público vs ventana COVID (fuera castigos aislados)
df_partidos <- raw_glm |>
  left_join(perfil_alt, by = c("equipo_visita" = "equipo_local")) |>
  mutate(
    choque_altura = as.integer(coalesce(altitud_estadio_msnm, 0) >= 1800 & coalesce(alt_base, 0) < 1500)
  ) |>
  filter(sin_publico_num == 0L | es_covid == 1L)

cat(sprintf("Muestra GLM (2016-2024): %d partidos totales (%d en ventana COVID, %d con público)\n\n",
            nrow(df_partidos), sum(df_partidos$es_covid == 1L), sum(df_partidos$es_covid == 0L)))

# Formato largo (2 filas por partido: equivalente exacto al Poisson independiente)
df_long <- bind_rows(
  df_partidos |> transmute(
    ataca = factor(equipo_local), defiende = factor(equipo_visita),
    goles = goles_local, es_local = 1L, alt_dir = choque_altura, es_covid
  ),
  df_partidos |> transmute(
    ataca = factor(equipo_visita), defiende = factor(equipo_local),
    goles = goles_visita, es_local = 0L, alt_dir = -choque_altura, es_covid
  )
)

# Modelos anidados
m0_base  <- glm(goles ~ ataca + defiende + es_local + alt_dir,
                family = poisson(), data = df_long)
m1_vol   <- glm(goles ~ ataca + defiende + es_local + alt_dir + es_covid,
                family = poisson(), data = df_long)
m2_gamma <- glm(goles ~ ataca + defiende + es_local + alt_dir + es_local:es_covid,
                family = poisson(), data = df_long)
m3_full  <- glm(goles ~ ataca + defiende + es_local + alt_dir + es_covid + es_local:es_covid,
                family = poisson(), data = df_long)

# 1. Tabla LRT (anova Chisq) y delta AIC
lrt_covid <- tibble(
  contraste = c(
    "Volumen goles COVID (es_covid) vs Base",
    "Ventaja local COVID (es_local:es_covid) vs Base",
    "Ambos efectos COVID vs Base",
    "Ventaja local COVID (controlando volumen)"
  ),
  df = c(1, 1, 2, 1),
  LR_stat = round(c(
    deviance(m0_base) - deviance(m1_vol),
    deviance(m0_base) - deviance(m2_gamma),
    deviance(m0_base) - deviance(m3_full),
    deviance(m1_vol)  - deviance(m3_full)
  ), 3),
  p_value = round(pchisq(LR_stat, df = df, lower.tail = FALSE), 4),
  delta_AIC = round(c(
    AIC(m1_vol)   - AIC(m0_base),
    AIC(m2_gamma) - AIC(m0_base),
    AIC(m3_full)  - AIC(m0_base),
    AIC(m3_full)  - AIC(m1_vol)
  ), 2),
  sig_5pct = p_value < 0.05
)

cat("--- TESTS LRT: QUIEBRE ESTRUCTURAL COVID (2020-2021) ---\n")
print(as.data.frame(lrt_covid), row.names = FALSE)

# 2. Coeficientes estructurales del modelo completo
cat("\n--- COEFICIENTES CLAVE (m3_full) ---\n")
coefs <- summary(m3_full)$coefficients
vars_interes <- c("es_local", "alt_dir", "es_covid", "es_local:es_covid")
print(round(coefs[vars_interes, ], 4))

# 3. Índice de dispersión residual (Pearson chi2 / df) -> chequeo Etapa 1
res_p <- residuals(m3_full, type = "pearson")
disp_global <- sum(res_p^2) / df.residual(m3_full)
disp_normal <- mean(res_p[df_long$es_covid == 0L]^2)
disp_covid  <- mean(res_p[df_long$es_covid == 1L]^2)

cat("\n--- DIAGNÓSTICO DE DISPERSIÓN RESIDUAL (Umbral NB ~ 1.10) ---\n")
cat(sprintf("Dispersión global (chi2/df): %.4f\n", disp_global))
cat(sprintf("Media res^2 -> Con público: %.4f | COVID: %.4f\n", disp_normal, disp_covid))

# ==============================================================================
# INTENTO 7: BENCHMARK MULTI-TEMPORADA M5 (2020-2024) + CALIBRACIÓN (ETAPA 1)

partidos_7 <- raw_glm |>
  left_join(perfil_alt, by = c("equipo_visita" = "equipo_local")) |>
  mutate(
    temporada_num = as.integer(as.character(temporada)),
    es_B          = as.integer(division == "primera_b"),
    choque_altura = as.integer(coalesce(altitud_estadio_msnm, 0) >= 1800 & coalesce(alt_base, 0) < 1500)
  )
table(partidos_7$temporada[is.na(partidos_7$temporada_num)], useNA = "ifany")


sum_by_idx <- function(val, idx, n) {
  out <- numeric(n)
  s <- rowsum(val, idx, reorder = FALSE)
  out[as.integer(rownames(s))] <- s[, 1]
  out
}

calcular_rps <- function(p_L, p_E, g_L, g_V) {
  o_L <- as.numeric(g_L > g_V)
  o_E <- as.numeric(g_L == g_V)
  0.5 * ((p_L - o_L)^2 + ((p_L + p_E) - (o_L + o_E))^2)
}

calcular_logloss <- function(p_L, p_E, p_V, g_L, g_V) {
  p_obs <- ifelse(g_L > g_V, p_L, ifelse(g_L == g_V, p_E, p_V))
  -log(pmax(p_obs, 1e-15))
}

calcular_ece <- function(p, y, n_bins = 10) {
  bins <- cut(p, breaks = seq(0, 1, length.out = n_bins + 1), include.lowest = TRUE)
  n <- length(p)
  sum(tapply(seq_along(p), bins, function(idx) {
    (length(idx) / n) * abs(mean(p[idx]) - mean(y[idx]))
  }), na.rm = TRUE)
}

test_dm <- function(loss_ref, loss_mod) {
  d <- loss_ref - loss_mod # DM > 0 indica mejora sobre referencia
  sd_d <- sd(d)
  if (is.na(sd_d) || sd_d == 0) return(c(dm = 0, p_val = 1))
  dm <- mean(d) / (sd_d / sqrt(length(d)))
  c(dm = dm, p_val = 2 * pnorm(-abs(dm)))
}

boot_cluster_ci <- function(d_vec, clusters, B = 2000, seed = 1897) {
  set.seed(seed)
  idx_list <- split(seq_along(d_vec), clusters)
  n_cl     <- length(idx_list)
  cl_sum   <- vapply(idx_list, function(i) sum(d_vec[i]), numeric(1))
  cl_n     <- lengths(idx_list)
  boots    <- replicate(B, {
    s <- sample.int(n_cl, n_cl, replace = TRUE)
    sum(cl_sum[s]) / sum(cl_n[s])
  })
  quantile(boots, c(0.025, 0.975), names = FALSE)
}

# Motor oficial M5: Poisson centrado (c0) + choque_altura + L2 = 5 (365d A / 240d B)
ajustar_m5 <- function(df, pesos, lambda_reg = 5, prev_state = NULL) {
  eq   <- sort(unique(c(df$equipo_local, df$equipo_visita)))
  n_eq <- length(eq)
  iL   <- match(df$equipo_local, eq)
  iV   <- match(df$equipo_visita, eq)
  gL   <- df$goles_local
  gV   <- df$goles_visita
  alt  <- df$choque_altura
  
  # Warm start inteligente incluso si ingresan equipos recién ascendidos
  if (!is.null(prev_state)) {
    a0 <- coalesce(as.numeric(prev_state$alpha[eq]), 0); a0 <- a0 - mean(a0)
    b0 <- coalesce(as.numeric(prev_state$beta[eq]),  0); b0 <- b0 - mean(b0)
    p0 <- c(a0[-n_eq], b0[-n_eq], prev_state$glob)
  } else {
    p0 <- rep(0, 2 * n_eq + 1)
  }
  
  obj <- function(p) {
    alpha <- c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)]))
    beta  <- c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)]))
    c0    <- p[2 * n_eq - 1]
    gamma <- p[2 * n_eq]
    phi   <- p[2 * n_eq + 1]
    
    etaL <- c0 + gamma + alpha[iL] + beta[iV] + phi * alt
    etaV <- c0 + alpha[iV] + beta[iL] - phi * alt
    if (any(etaL > 20 | etaV > 20)) return(1e10)
    
    -sum(pesos * (gL * etaL - exp(etaL) + gV * etaV - exp(etaV))) +
      lambda_reg * (sum(alpha^2) + sum(beta^2))
  }
  
  grad <- function(p) {
    alpha <- c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)]))
    beta  <- c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)]))
    c0    <- p[2 * n_eq - 1]
    gamma <- p[2 * n_eq]
    phi   <- p[2 * n_eq + 1]
    
    dL <- pesos * (exp(c0 + gamma + alpha[iL] + beta[iV] + phi * alt) - gL)
    dV <- pesos * (exp(c0 + alpha[iV] + beta[iL] - phi * alt) - gV)
    
    ga_full <- sum_by_idx(dL, iL, n_eq) + sum_by_idx(dV, iV, n_eq) + 2 * lambda_reg * alpha
    ga <- ga_full[1:(n_eq - 1)] - ga_full[n_eq]
    
    gb_full <- sum_by_idx(dL, iV, n_eq) + sum_by_idx(dV, iL, n_eq) + 2 * lambda_reg * beta
    gb <- gb_full[1:(n_eq - 1)] - gb_full[n_eq]
    
    c(ga, gb, sum(dL + dV), sum(dL), sum(alt * (dL - dV)))
  }
  
  fit <- optim(p0, obj, gr = grad, method = "BFGS", control = list(maxit = 500))
  p   <- fit$par
  list(
    alpha = setNames(c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)])), eq),
    beta  = setNames(c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)])), eq),
    glob  = p[(2 * n_eq - 1):(2 * n_eq + 1)] # c0, gamma, phi
  )
}

# ==============================================================================
# BLOQUE 1: WALK-FORWARD MULTI-TEMPORADA DE M5 (2020-2024, PRIMERA A + B)
# ==============================================================================
xi_A <- log(2) / 365
xi_B <- log(2) / 240

bloques_eval <- partidos_7 |>
  filter(temporada_num %in% 2020:2024) |>
  group_by(temporada_num, division, jornada) |>
  summarise(fecha_corte = min(fecha_partido), .groups = "drop") |>
  arrange(fecha_corte, division, jornada)

cat(sprintf("Corriendo walk-forward M5 sobre %d bloques jornada-división (2020-2024)...\n",
            nrow(bloques_eval)))

resultados_m5   <- vector("list", nrow(bloques_eval))
prev_state      <- NULL
prev_fecha_fit  <- as.Date(NA)
t_ini           <- Sys.time()

for (b in seq_len(nrow(bloques_eval))) {
  blq    <- bloques_eval[b, ]
  test_j <- partidos_7 |>
    filter(temporada_num == blq$temporada_num, division == blq$division, jornada == blq$jornada) |>
    arrange(fecha_partido, equipo_local, equipo_visita)
  
  # Re-entrena solo si avanzó la fecha de corte
  if (is.na(prev_fecha_fit) || blq$fecha_corte != prev_fecha_fit) {
    train_j <- partidos_7 |> filter(fecha_partido < blq$fecha_corte)
    xi_vec  <- ifelse(train_j$es_B == 1L, xi_B, xi_A)
    pesos   <- exp(-xi_vec * as.numeric(blq$fecha_corte - train_j$fecha_partido))
    
    prev_state     <- ajustar_m5(train_j, pesos, lambda_reg = 5, prev_state = prev_state)
    prev_fecha_fit <- blq$fecha_corte
  }
  
  c0_h <- prev_state$glob[1]; gamma_h <- prev_state$glob[2]; phi_h <- prev_state$glob[3]
  aL   <- coalesce(as.numeric(prev_state$alpha[test_j$equipo_local]),  0)
  bV   <- coalesce(as.numeric(prev_state$beta[test_j$equipo_visita]),  0)
  aV   <- coalesce(as.numeric(prev_state$alpha[test_j$equipo_visita]), 0)
  bL   <- coalesce(as.numeric(prev_state$beta[test_j$equipo_local]),   0)
  
  lam_v <- exp(c0_h + gamma_h + aL + bV + phi_h * test_j$choque_altura)
  mu_v  <- exp(c0_h + aV + bL - phi_h * test_j$choque_altura)
  
  probs_mat <- t(vapply(seq_len(nrow(test_j)), function(idx) {
    mat <- outer(dpois(0:15, lam_v[idx]), dpois(0:15, mu_v[idx]))
    c(p_L = sum(mat[lower.tri(mat)]), p_E = sum(diag(mat)), p_V = sum(mat[upper.tri(mat)]))
  }, numeric(3)))
  
  resultados_m5[[b]] <- tibble(
    temporada_num = test_j$temporada_num,
    division      = test_j$division,
    jornada       = test_j$jornada,
    cluster_jor   = paste(test_j$temporada_num, test_j$division, test_j$jornada, sep = "_"),
    fecha_partido = test_j$fecha_partido,
    equipo_local  = test_j$equipo_local,
    equipo_visita = test_j$equipo_visita,
    choque_altura = test_j$choque_altura,
    goles_local   = test_j$goles_local,
    goles_visita  = test_j$goles_visita,
    lam           = lam_v,
    mu            = mu_v,
    p_L           = probs_mat[, "p_L"],
    p_E           = probs_mat[, "p_E"],
    p_V           = probs_mat[, "p_V"],
    rps           = calcular_rps(probs_mat[, "p_L"], probs_mat[, "p_E"], test_j$goles_local, test_j$goles_visita),
    logloss       = calcular_logloss(probs_mat[, "p_L"], probs_mat[, "p_E"], probs_mat[, "p_V"],
                                     test_j$goles_local, test_j$goles_visita)
  )
}

pred_m5 <- bind_rows(resultados_m5)
cat(sprintf("Walk-forward completado en %.1f s (%d partidos evaluados).\n",
            as.numeric(difftime(Sys.time(), t_ini, units = "secs")), nrow(pred_m5)))

# Guardamos el piso oficial en disco para comparaciones futuras (Intentos 8, 9, 10...)
ruta_bench <- file.path(dirname(ruta), "benchmark_m5_2020_2024.rds")
saveRDS(pred_m5, ruta_bench)
cat("Benchmark guardado en:", ruta_bench, "\n\n")

# Resumen del piso oficial M5 por temporada y por división
resumen_anio <- pred_m5 |>
  group_by(temporada_num) |>
  summarise(
    n         = n(),
    rps       = round(mean(rps), 4),
    logloss   = round(mean(logloss), 4),
    goles_esp = round(mean(lam + mu), 2),
    goles_obs = round(mean(goles_local + goles_visita), 2),
    .groups   = "drop"
  )

resumen_div <- pred_m5 |>
  group_by(division) |>
  summarise(
    n         = n(),
    rps       = round(mean(rps), 4),
    logloss   = round(mean(logloss), 4),
    ece_L     = round(calcular_ece(p_L, as.numeric(goles_local > goles_visita)), 4),
    ece_E     = round(calcular_ece(p_E, as.numeric(goles_local == goles_visita)), 4),
    ece_V     = round(calcular_ece(p_V, as.numeric(goles_local < goles_visita)), 4),
    goles_esp = round(mean(lam + mu), 2),
    goles_obs = round(mean(goles_local + goles_visita), 2),
    .groups   = "drop"
  )

cat("--- PISO OFICIAL M5 POR TEMPORADA (2020-2024) ---\n")
print(as.data.frame(resumen_anio), row.names = FALSE)

cat("\n--- PISO OFICIAL M5 POR DIVISIÓN (2020-2024) ---\n")
print(as.data.frame(resumen_div), row.names = FALSE)

# Pendientes logísticas de calibración (ideal = 1.00; >1 = subconfianza por L2, <1 = sobreconfianza)
slope_L <- coef(glm(as.numeric(goles_local > goles_visita)  ~ qlogis(pmin(pmax(p_L, 1e-6), 1 - 1e-6)),
                    family = binomial(), data = pred_m5))[2]
slope_E <- coef(glm(as.numeric(goles_local == goles_visita) ~ qlogis(pmin(pmax(p_E, 1e-6), 1 - 1e-6)),
                    family = binomial(), data = pred_m5))[2]
slope_V <- coef(glm(as.numeric(goles_local < goles_visita)  ~ qlogis(pmin(pmax(p_V, 1e-6), 1 - 1e-6)),
                    family = binomial(), data = pred_m5))[2]

cat(sprintf("\n--- CALIBRACIÓN GLOBAL M5 (2020-2024, n=%d) ---\n", nrow(pred_m5)))
cat(sprintf("RPS: %.4f | Log-Loss: %.4f\n", mean(pred_m5$rps), mean(pred_m5$logloss)))
cat(sprintf("Pendiente logística (ideal=1.00) -> Local: %.3f | Empate: %.3f | Visita: %.3f\n",
            slope_L, slope_E, slope_V))
cat(sprintf("Frecuencias Empate -> Predicho: %.2f%% | Observado: %.2f%%\n",
            mean(pred_m5$p_E) * 100, mean(pred_m5$goles_local == pred_m5$goles_visita) * 100))

# ==============================================================================
# BLOQUE 2: CALIBRACIÓN POST-ESTIMACIÓN SIN FUGA (VENTANA EXPANSIVA 2021-2024)
# ==============================================================================
aplicar_cal <- function(p_mat, inv_T, b_D = 0) {
  lp <- log(pmax(p_mat, 1e-15)) * inv_T
  lp[, 2] <- lp[, 2] + b_D
  lp <- lp - apply(lp, 1, max)
  ex <- exp(lp)
  ex / rowSums(ex)
}

ll_cal <- function(p_mat, y_idx) {
  -mean(log(pmax(p_mat[cbind(seq_along(y_idx), y_idx)], 1e-15)))
}

cal_preds <- list()
params_cal <- list()

for (anio in 2021:2024) {
  tr <- pred_m5 |> filter(temporada_num < anio)
  te <- pred_m5 |> filter(temporada_num == anio)
  
  p_tr <- as.matrix(tr[, c("p_L", "p_E", "p_V")])
  p_te <- as.matrix(te[, c("p_L", "p_E", "p_V")])
  y_tr <- ifelse(tr$goles_local > tr$goles_visita, 1L, ifelse(tr$goles_local == tr$goles_visita, 2L, 3L))
  
  # 1. Escalado de Temperatura (1 parámetro: T = 1 / inv_T)
  fit_T   <- optimize(function(inv_T) ll_cal(aplicar_cal(p_tr, inv_T, 0), y_tr), interval = c(0.2, 5))
  invT_1  <- fit_T$minimum
  p_te_T  <- aplicar_cal(p_te, invT_1, 0)
  
  # 2. Dirichlet restringida (2 parámetros: T y sesgo de empate b_D)
  fit_D   <- optim(c(invT_1, 0), function(par) ll_cal(aplicar_cal(p_tr, par[1], par[2]), y_tr), method = "BFGS")
  invT_2  <- fit_D$par[1]
  bD_2    <- fit_D$par[2]
  p_te_D  <- aplicar_cal(p_te, invT_2, bD_2)
  
  params_cal[[as.character(anio)]] <- tibble(
    anio_eval = anio, n_cal_train = nrow(tr),
    T_temp = round(1 / invT_1, 4),
    T_dir  = round(1 / invT_2, 4),
    bD_dir = round(bD_2, 4)
  )
  
  cal_preds[[as.character(anio)]] <- bind_rows(
    te |> mutate(modelo = "0. M5 Crudo"),
    te |> mutate(
      modelo = "1. M5 + Temperatura (T)",
      p_L = p_te_T[, 1], p_E = p_te_T[, 2], p_V = p_te_T[, 3],
      rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
      logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
    ),
    te |> mutate(
      modelo = "2. M5 + Dirichlet (T, bD)",
      p_L = p_te_D[, 1], p_E = p_te_D[, 2], p_V = p_te_D[, 3],
      rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
      logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
    )
  )
}

cat("\n--- PARÁMETROS DE CALIBRACIÓN ESTIMADOS POR VENTANA EXPANSIVA ---\n")
print(as.data.frame(bind_rows(params_cal)), row.names = FALSE)

df_cal <- bind_rows(cal_preds)
ref_cal <- df_cal |> filter(modelo == "0. M5 Crudo")

tabla_cal <- df_cal |>
  group_by(modelo) |>
  summarise(
    n           = n(),
    rps         = round(mean(rps), 4),
    d_rps       = round(mean(rps - ref_cal$rps), 4),
    CI95_lo     = round(boot_cluster_ci(rps - ref_cal$rps, cluster_jor)[1], 4),
    CI95_hi     = round(boot_cluster_ci(rps - ref_cal$rps, cluster_jor)[2], 4),
    DM_rps      = round(test_dm(ref_cal$rps, rps)[["dm"]], 2),
    p_rps       = round(test_dm(ref_cal$rps, rps)[["p_val"]], 4),
    logloss     = round(mean(logloss), 4),
    d_ll        = round(mean(logloss - ref_cal$logloss), 4),
    DM_ll       = round(test_dm(ref_cal$logloss, logloss)[["dm"]], 2),
    p_ll        = round(test_dm(ref_cal$logloss, logloss)[["p_val"]], 4),
    ece_prom    = round((calcular_ece(p_L, as.numeric(goles_local > goles_visita)) +
                           calcular_ece(p_E, as.numeric(goles_local == goles_visita)) +
                           calcular_ece(p_V, as.numeric(goles_local < goles_visita))) / 3, 4),
    .groups     = "drop"
  )

cat("\n--- EVALUACIÓN CALIBRACIÓN (2021-2024 | d < 0 y DM > 0 indican mejora) ---\n")
print(as.data.frame(tabla_cal), row.names = FALSE)

tabla_cal_fix <- df_cal |>
  group_by(modelo) |>
  summarise(
    n         = n(),
    rps_m     = round(mean(rps), 4),
    d_rps     = round(mean(rps - ref_cal$rps), 4),
    CI95_lo   = round(boot_cluster_ci(rps - ref_cal$rps, cluster_jor)[1], 4),
    CI95_hi   = round(boot_cluster_ci(rps - ref_cal$rps, cluster_jor)[2], 4),
    DM_rps    = round(test_dm(ref_cal$rps, rps)[["dm"]], 2),
    p_rps     = round(test_dm(ref_cal$rps, rps)[["p_val"]], 4),
    ll_m      = round(mean(logloss), 4),
    d_ll      = round(mean(logloss - ref_cal$logloss), 4),
    DM_ll     = round(test_dm(ref_cal$logloss, logloss)[["dm"]], 2),
    p_ll      = round(test_dm(ref_cal$logloss, logloss)[["p_val"]], 4),
    .groups   = "drop"
  )
print(as.data.frame(tabla_cal_fix), row.names = FALSE)

