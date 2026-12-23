library(readr)
library(dplyr)

# ==============================================================================
# EXAMEN FINAL OUT-OF-TIME (BÓVEDA SELLADA 2025)
# Modelos congelados:
#   0. Poisson Base (sin altura, L2 = 5, 365d/240d)
#   1. M5 Campeón (Poisson L2 + choque_altura, 365d/240d)
#   2. MOV-Elo (+ altura) + Ordered Logit (congelado en 2016-2024)
#   3. Linear Pool 50/50 (0.50 M5 + 0.50 MOV-Elo)
#   4. Linear Pool 65/35 (0.65 M5 + 0.35 MOV-Elo)
# ==============================================================================

ruta <- file.path(
  Sys.getenv("USERPROFILE"),
  "Proyectos/observatorio-futbol-chileno/modulo_a_deportivo/data/partidos_features.csv"
)

# 1. Carga completa (2016-2025) y perfil de altitud estrictamente pre-2025
raw_fin <- read_csv(ruta, show_col_types = FALSE) |>
  filter(!is.na(fecha_partido), !is.na(estadio), !is.na(goles_local), !is.na(goles_visita)) |>
  mutate(
    fecha_partido = as.Date(fecha_partido),
    temporada_num = suppressWarnings(as.integer(as.character(temporada))),
    es_B          = as.integer(division == "primera_b")
  ) |>
  filter(fecha_partido < as.Date("2026-01-01"))

perfil_alt_pre25 <- raw_fin |>
  filter(fecha_partido < as.Date("2025-01-01")) |>
  group_by(equipo_local) |>
  summarise(alt_base = median(altitud_estadio_msnm, na.rm = TRUE), .groups = "drop")

partidos_fin <- raw_fin |>
  left_join(perfil_alt_pre25, by = c("equipo_visita" = "equipo_local")) |>
  mutate(
    choque_altura = as.integer(coalesce(altitud_estadio_msnm, 0) >= 1800 & coalesce(alt_base, 0) < 1500),
    res_ord       = factor(
      ifelse(goles_local < goles_visita, "V", ifelse(goles_local == goles_visita, "E", "L")),
      levels = c("V", "E", "L"), ordered = TRUE
    )
  ) |>
  arrange(fecha_partido, division, jornada, equipo_local, equipo_visita)

n_2025 <- sum(partidos_fin$temporada_num == 2025, na.rm = TRUE)
cat(sprintf("Bóveda 2025 abierta: %d partidos oficiales (Primera A: %d | Primera B: %d | Altura: %d)\n\n",
            n_2025,
            sum(partidos_fin$temporada_num == 2025 & partidos_fin$division == "primera_a", na.rm = TRUE),
            sum(partidos_fin$temporada_num == 2025 & partidos_fin$division == "primera_b", na.rm = TRUE),
            sum(partidos_fin$temporada_num == 2025 & partidos_fin$choque_altura == 1L, na.rm = TRUE)))

# Utilidades y métricas
sum_by_idx <- function(val, idx, n) {
  out <- numeric(n)
  s <- rowsum(val, idx, reorder = FALSE)
  out[as.integer(rownames(s))] <- s[, 1]
  out
}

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
  d <- loss_ref - loss_mod # DM > 0 indica mejora sobre referencia
  sd_d <- sd(d)
  if (is.na(sd_d) || sd_d == 0) return(c(dm = 0, p_val = 1))
  dm <- mean(d) / (sd_d / sqrt(length(d)))
  c(dm = dm, p_val = 2 * pnorm(-abs(dm)))
}

boot_cluster_ci <- function(d_vec, clusters, B = 2000, seed = 1897) {
  set.seed(seed)
  idx_list <- split(seq_along(d_vec), clusters)
  n_cl <- length(idx_list)
  if (n_cl < 2) return(c(NA_real_, NA_real_))
  cl_sum <- vapply(idx_list, function(i) sum(d_vec[i]), numeric(1))
  cl_n <- lengths(idx_list)
  boots <- replicate(B, { s <- sample.int(n_cl, n_cl, replace = TRUE); sum(cl_sum[s]) / sum(cl_n[s]) })
  quantile(boots, c(0.025, 0.975), names = FALSE)
}

# ==============================================================================
# 2. MOTOR POISSON WALK-FORWARD EN 2025 (BASE SIN ALTURA Y M5 CAMPEÓN)
# ==============================================================================
ajustar_poisson_fin <- function(df, pesos, usar_altura = TRUE, lambda_reg = 5, prev_state = NULL) {
  eq   <- sort(unique(c(df$equipo_local, df$equipo_visita)))
  n_eq <- length(eq)
  iL   <- match(df$equipo_local, eq)
  iV   <- match(df$equipo_visita, eq)
  gL   <- df$goles_local
  gV   <- df$goles_visita
  alt  <- df$choque_altura
  n_gl <- if (usar_altura) 3L else 2L
  
  if (!is.null(prev_state)) {
    a0 <- coalesce(as.numeric(prev_state$alpha[eq]), 0); a0 <- a0 - mean(a0)
    b0 <- coalesce(as.numeric(prev_state$beta[eq]),  0); b0 <- b0 - mean(b0)
    p0 <- c(a0[-n_eq], b0[-n_eq], prev_state$glob)
  } else {
    p0 <- rep(0, 2 * (n_eq - 1) + n_gl)
  }
  
  obj <- function(p) {
    alpha <- c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)]))
    beta  <- c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)]))
    c0    <- p[2 * n_eq - 1]
    gamma <- p[2 * n_eq]
    phi   <- if (usar_altura) p[2 * n_eq + 1] else 0
    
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
    phi   <- if (usar_altura) p[2 * n_eq + 1] else 0
    
    dL <- pesos * (exp(c0 + gamma + alpha[iL] + beta[iV] + phi * alt) - gL)
    dV <- pesos * (exp(c0 + alpha[iV] + beta[iL] - phi * alt) - gV)
    
    ga_f <- sum_by_idx(dL, iL, n_eq) + sum_by_idx(dV, iV, n_eq) + 2 * lambda_reg * alpha
    gb_f <- sum_by_idx(dL, iV, n_eq) + sum_by_idx(dV, iL, n_eq) + 2 * lambda_reg * beta
    
    g_out <- c(ga_f[1:(n_eq - 1)] - ga_f[n_eq], gb_f[1:(n_eq - 1)] - gb_f[n_eq],
               sum(dL + dV), sum(dL))
    if (usar_altura) g_out <- c(g_out, sum(alt * (dL - dV)))
    g_out
  }
  
  fit <- optim(p0, obj, gr = grad, method = "BFGS", control = list(maxit = 500))
  p   <- fit$par
  list(
    alpha = setNames(c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)])), eq),
    beta  = setNames(c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)])), eq),
    glob  = p[(2 * n_eq - 1):(2 * n_eq - 2 + n_gl)]
  )
}

correr_wf_2025_poisson <- function(usar_altura, etiqueta) {
  cat(sprintf("Corriendo walk-forward 2025: %s...\n", etiqueta))
  t0   <- Sys.time()
  xi_A <- log(2) / 365
  xi_B <- log(2) / 240
  
  bloques <- partidos_fin |>
    filter(temporada_num == 2025) |>
    group_by(division, jornada) |>
    summarise(fecha_corte = min(fecha_partido), .groups = "drop") |>
    arrange(fecha_corte, division, jornada)
  
  res_list   <- vector("list", nrow(bloques))
  prev_state <- NULL
  prev_fecha <- as.Date(NA)
  
  for (b in seq_len(nrow(bloques))) {
    blq    <- bloques[b, ]
    test_j <- partidos_fin |>
      filter(temporada_num == 2025, division == blq$division, jornada == blq$jornada) |>
      arrange(fecha_partido, equipo_local, equipo_visita)
    
    if (is.na(prev_fecha) || blq$fecha_corte != prev_fecha) {
      train_j <- partidos_fin |> filter(fecha_partido < blq$fecha_corte)
      xi_vec  <- ifelse(train_j$es_B == 1L, xi_B, xi_A)
      pesos   <- exp(-xi_vec * as.numeric(blq$fecha_corte - train_j$fecha_partido))
      
      prev_state <- ajustar_poisson_fin(train_j, pesos, usar_altura = usar_altura,
                                        lambda_reg = 5, prev_state = prev_state)
      prev_fecha <- blq$fecha_corte
    }
    
    c0_h <- prev_state$glob[1]; gamma_h <- prev_state$glob[2]
    phi_h <- if (usar_altura) prev_state$glob[3] else 0
    
    aL <- coalesce(as.numeric(prev_state$alpha[test_j$equipo_local]),  0)
    bV <- coalesce(as.numeric(prev_state$beta[test_j$equipo_visita]),  0)
    aV <- coalesce(as.numeric(prev_state$alpha[test_j$equipo_visita]), 0)
    bL <- coalesce(as.numeric(prev_state$beta[test_j$equipo_local]),   0)
    
    lam_v <- exp(c0_h + gamma_h + aL + bV + phi_h * test_j$choque_altura)
    mu_v  <- exp(c0_h + aV + bL - phi_h * test_j$choque_altura)
    
    probs_mat <- t(vapply(seq_len(nrow(test_j)), function(k) {
      mat <- outer(dpois(0:15, lam_v[k]), dpois(0:15, mu_v[k]))
      c(p_L = sum(mat[lower.tri(mat)]), p_E = sum(diag(mat)), p_V = sum(mat[upper.tri(mat)]))
    }, numeric(3)))
    
    res_list[[b]] <- test_j |>
      transmute(
        modelo = etiqueta, division, jornada,
        cluster_jor = paste("2025", division, jornada, sep = "_"),
        fecha_partido, equipo_local, equipo_visita, choque_altura,
        goles_local, goles_visita, lam = lam_v, mu = mu_v,
        p_L = probs_mat[, "p_L"], p_E = probs_mat[, "p_E"], p_V = probs_mat[, "p_V"],
        rps     = calcular_rps(p_L, p_E, goles_local, goles_visita),
        logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
      )
  }
  cat(sprintf("  -> Completado en %.1f s.\n", as.numeric(difftime(Sys.time(), t0, units = "secs"))))
  bind_rows(res_list)
}

pred_base_25 <- correr_wf_2025_poisson(FALSE, "0. Poisson Base (sin altura)")
pred_m5_25   <- correr_wf_2025_poisson(TRUE,  "1. M5 Campeón (Poisson L2 + Altura)")

# ==============================================================================
# 3. MOV-ELO (+ ALTURA) + ORDERED LOGIT (ENTRENADO EN 2016-2024, CONGELADO EN 2025)
# ==============================================================================
cat("Estimando MOV-Elo (+ altura) en 2016-2024 y evaluando en 2025...\n")
eq_all  <- sort(unique(c(partidos_fin$equipo_local, partidos_fin$equipo_visita)))
n_eq    <- length(eq_all)
idx_L   <- match(partidos_fin$equipo_local, eq_all)
idx_V   <- match(partidos_fin$equipo_visita, eq_all)
gd_all  <- partidos_fin$goles_local - partidos_fin$goles_visita
sH_all  <- ifelse(gd_all > 0, 1, ifelse(gd_all == 0, 0.5, 0))
alt_all <- partidos_fin$choque_altura
yr_all  <- as.integer(format(partidos_fin$fecha_partido, "%Y"))

correr_elo_fin <- function(par, n_obs) {
  K0    <- 100 * plogis(par[1])
  delta <- 1.5 * plogis(par[2])
  H0    <- 100 * par[3]
  b_alt <- 100 * par[4]
  
  R <- numeric(n_eq); diff_R <- numeric(n_obs); e_hat <- numeric(n_obs)
  for (t in seq_len(n_obs)) {
    il <- idx_L[t]; iv <- idx_V[t]
    dR <- R[il] - R[iv]
    diff_R[t] <- dR / 400
    eH <- 1 / (1 + 10^(-(dR + H0 + b_alt * alt_all[t]) / 400))
    e_hat[t] <- eH
    upd <- K0 * ((1 + abs(gd_all[t]))^delta) * (sH_all[t] - eH)
    R[il] <- R[il] + upd; R[iv] <- R[iv] - upd
  }
  list(diff_R = diff_R, e_hat = e_hat)
}

fecha_ini_25 <- min(partidos_fin$fecha_partido[partidos_fin$temporada_num == 2025], na.rm = TRUE)
n_tr_elo     <- sum(partidos_fin$fecha_partido < fecha_ini_25)
idx_tr_elo   <- which(partidos_fin$fecha_partido < fecha_ini_25 & yr_all >= 2017)
idx_te_25    <- which(partidos_fin$temporada_num == 2025)

p0_elo <- c(qlogis(15 / 100), qlogis(0.5 / 1.5), 0.70, 0.80)
p_hat_elo <- optim(p0_elo, function(p) {
  f <- correr_elo_fin(p, n_tr_elo)
  mean((sH_all[idx_tr_elo] - f$e_hat[idx_tr_elo])^2)
}, method = "Nelder-Mead", control = list(maxit = 600))$par

cat(sprintf("  -> Parámetros MOV-Elo congelados pre-2025: K0=%.2f | delta=%.3f | H0=%.1f | b_alt=%.1f\n",
            100 * plogis(p_hat_elo[1]), 1.5 * plogis(p_hat_elo[2]),
            100 * p_hat_elo[3], 100 * p_hat_elo[4]))

# Filtro causal completo hasta fin de 2025 (cada partido t solo ve 1..t-1)
f_elo_full <- correr_elo_fin(p_hat_elo, nrow(partidos_fin))
df_olr_tr  <- partidos_fin[idx_tr_elo, ] |> mutate(diff_R = f_elo_full$diff_R[idx_tr_elo])
df_olr_te  <- partidos_fin[idx_te_25, ]  |> mutate(diff_R = f_elo_full$diff_R[idx_te_25])

fit_olr_25 <- MASS::polr(res_ord ~ diff_R + choque_altura, data = df_olr_tr, Hess = FALSE)
pr_elo_25  <- predict(fit_olr_25, newdata = df_olr_te, type = "probs")

pred_elo_25 <- df_olr_te |>
  transmute(
    modelo = "2. MOV-Elo (+ altura)", division, jornada,
    cluster_jor = paste("2025", division, jornada, sep = "_"),
    fecha_partido, equipo_local, equipo_visita, choque_altura,
    goles_local, goles_visita, lam = NA_real_, mu = NA_real_,
    p_L = as.numeric(pr_elo_25[, "L"]),
    p_E = as.numeric(pr_elo_25[, "E"]),
    p_V = as.numeric(pr_elo_25[, "V"]),
    rps     = calcular_rps(p_L, p_E, goles_local, goles_visita),
    logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
  )

# ==============================================================================
# 4. ENSAMBLES LINEALES CONGELADOS (50/50 Y 65/35 A FAVOR DE M5 CAMPEÓN)
# ==============================================================================
llaves <- c("division", "jornada", "fecha_partido", "equipo_local", "equipo_visita")

armar_pool <- function(df_m5, df_elo, w_m5, etiqueta) {
  df_m5 |>
    dplyr::select(all_of(llaves), cluster_jor, choque_altura, goles_local, goles_visita,
                  pL_m = p_L, pE_m = p_E, pV_m = p_V) |>
    inner_join(
      df_elo |> dplyr::select(all_of(llaves), pL_e = p_L, pE_e = p_E, pV_e = p_V),
      by = llaves
    ) |>
    transmute(
      modelo = etiqueta, division, jornada, cluster_jor, fecha_partido,
      equipo_local, equipo_visita, choque_altura, goles_local, goles_visita,
      lam = NA_real_, mu = NA_real_,
      p_L = w_m5 * pL_m + (1 - w_m5) * pL_e,
      p_E = w_m5 * pE_m + (1 - w_m5) * pE_e,
      p_V = w_m5 * pV_m + (1 - w_m5) * pV_e,
      rps     = calcular_rps(p_L, p_E, goles_local, goles_visita),
      logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
    )
}

pred_pool50_25 <- armar_pool(pred_m5_25, pred_elo_25, 0.50, "3. Linear Pool 50/50 (M5 + Elo)")
pred_pool65_25 <- armar_pool(pred_m5_25, pred_elo_25, 0.65, "4. Linear Pool 65/35 (M5 + Elo)")

todos_25 <- bind_rows(pred_base_25, pred_m5_25, pred_elo_25, pred_pool50_25, pred_pool65_25)

# Guardamos el examen final oficial en disco
ruta_fin <- file.path(dirname(ruta), "examen_final_2025.rds")
saveRDS(todos_25, ruta_fin)
cat("Resultados oficiales 2025 guardados en:", ruta_fin, "\n")

# ==============================================================================
# 5. TABLAS OFICIALES DEL EXAMEN FINAL 2025
# ==============================================================================
armar_tabla_ref <- function(df_all, nombre_ref, segmento) {
  ref_df <- df_all |>
    filter(modelo == nombre_ref) |>
    dplyr::select(all_of(llaves), rps_ref = rps, ll_ref = logloss)
  
  df_all |>
    inner_join(ref_df, by = llaves) |>
    group_by(modelo) |>
    summarise(
      seg      = segmento,
      n        = n(),
      rps_m    = round(mean(rps), 4),
      d_rps    = round(mean(rps - rps_ref), 4),
      CI95_lo  = round(boot_cluster_ci(rps - rps_ref, cluster_jor)[1], 4),
      CI95_hi  = round(boot_cluster_ci(rps - rps_ref, cluster_jor)[2], 4),
      DM_rps   = round(test_dm(rps_ref, rps)[["dm"]], 2),
      p_rps    = round(test_dm(rps_ref, rps)[["p_val"]], 4),
      ll_m     = round(mean(logloss), 4),
      d_ll     = round(mean(logloss - ll_ref), 4),
      DM_ll    = round(test_dm(ll_ref, logloss)[["dm"]], 2),
      p_ll     = round(test_dm(ll_ref, logloss)[["p_val"]], 4),
      ece_prom = round((calcular_ece(p_L, as.numeric(goles_local > goles_visita)) +
                          calcular_ece(p_E, as.numeric(goles_local == goles_visita)) +
                          calcular_ece(p_V, as.numeric(goles_local < goles_visita))) / 3, 4),
      .groups  = "drop"
    )
}

# Contraste A: Validación out-of-time del efecto Altura (M5 vs Poisson Base)
sub_alt <- todos_25 |> filter(modelo %in% c("0. Poisson Base (sin altura)", "1. M5 Campeón (Poisson L2 + Altura)"))
cat("\n=== CONTRASTE A: VALIDACIÓN DE choque_altura EN 2025 (vs Poisson Base) ===\n")
tabla_alt_25 <- bind_rows(
  armar_tabla_ref(sub_alt, "0. Poisson Base (sin altura)", "GLOBAL 2025"),
  armar_tabla_ref(sub_alt |> filter(division == "primera_a"), "0. Poisson Base (sin altura)", "Primera A"),
  armar_tabla_ref(sub_alt |> filter(division == "primera_b"), "0. Poisson Base (sin altura)", "Primera B"),
  armar_tabla_ref(sub_alt |> filter(choque_altura == 1L),     "0. Poisson Base (sin altura)", "Solo Altura")
)
print(as.data.frame(tabla_alt_25), row.names = FALSE)

# Contraste B: Ranking completo 2025 contra M5 Campeón (d < 0 y DM > 0 = supera a M5)
cat("\n=== CONTRASTE B: TODOS LOS MODELOS EN 2025 (vs M5 Campeón) ===\n")
tabla_main_25 <- bind_rows(
  armar_tabla_ref(todos_25, "1. M5 Campeón (Poisson L2 + Altura)", "GLOBAL 2025"),
  armar_tabla_ref(todos_25 |> filter(division == "primera_a"), "1. M5 Campeón (Poisson L2 + Altura)", "Primera A"),
  armar_tabla_ref(todos_25 |> filter(division == "primera_b"), "1. M5 Campeón (Poisson L2 + Altura)", "Primera B")
)
print(as.data.frame(tabla_main_25), row.names = FALSE)

# Radiografía de volumen y calibración de M5 en 2025
cat("\n=== RADIOGRAFÍA M5 CAMPEÓN EN 2025 ===\n")
pred_m5_25 |>
  group_by(division) |>
  summarise(
    n         = n(),
    rps       = round(mean(rps), 4),
    logloss   = round(mean(logloss), 4),
    goles_esp = round(mean(lam + mu), 2),
    goles_obs = round(mean(goles_local + goles_visita), 2),
    emp_pred  = round(mean(p_E) * 100, 1),
    emp_obs   = round(mean(goles_local == goles_visita) * 100, 1),
    .groups   = "drop"
  ) |>
  as.data.frame() |>
  print(row.names = FALSE)

