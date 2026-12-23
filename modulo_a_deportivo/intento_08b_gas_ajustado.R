# ==============================================================================
# 8B: un par de arreglos

library(readr)
library(dplyr)

ruta <- file.path(
  Sys.getenv("USERPROFILE"),
  "Proyectos/observatorio-futbol-chileno/modulo_a_deportivo/data/partidos_features.csv"
)

pred_m5    <- readRDS(file.path(dirname(ruta), "benchmark_m5_2020_2024.rds"))
res_int8   <- readRDS(file.path(dirname(ruta), "resultados_int8_2020_2024.rds"))

# 1. Carga y preparación cronológica estricta (2016-2024; 2025 sigue sellado)
raw_8b <- read_csv(ruta, show_col_types = FALSE) |>
  filter(!is.na(fecha_partido), !is.na(estadio), !is.na(goles_local), !is.na(goles_visita)) |>
  mutate(fecha_partido = as.Date(fecha_partido)) |>
  filter(fecha_partido < as.Date("2025-01-01"))

perfil_alt <- raw_8b |>
  group_by(equipo_local) |>
  summarise(alt_base = median(altitud_estadio_msnm, na.rm = TRUE), .groups = "drop")

partidos_8b <- raw_8b |>
  left_join(perfil_alt, by = c("equipo_visita" = "equipo_local")) |>
  mutate(
    temporada_num = suppressWarnings(as.integer(as.character(temporada))),
    es_B          = as.integer(division == "primera_b"),
    choque_altura = as.integer(coalesce(altitud_estadio_msnm, 0) >= 1800 & coalesce(alt_base, 0) < 1500)
  ) |>
  arrange(fecha_partido, division, jornada, equipo_local, equipo_visita)

# ==============================================================================
# 2. ESTIMACIÓN DE ESTADOS INICIALES f1 (POISSON L2 = 5 SOBRE 2016-2017)
# ==============================================================================
sum_by_idx <- function(val, idx, n) {
  out <- numeric(n)
  s <- rowsum(val, idx, reorder = FALSE)
  out[as.integer(rownames(s))] <- s[, 1]
  out
}

ajustar_f1_estatico <- function(df, lambda_reg = 5) {
  eq   <- sort(unique(c(df$equipo_local, df$equipo_visita)))
  n_eq <- length(eq)
  iL   <- match(df$equipo_local, eq)
  iV   <- match(df$equipo_visita, eq)
  gL   <- df$goles_local
  gV   <- df$goles_visita
  alt  <- df$choque_altura
  
  obj <- function(p) {
    alpha <- c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)]))
    beta  <- c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)]))
    c0 <- p[2 * n_eq - 1]; gamma <- p[2 * n_eq]; phi <- p[2 * n_eq + 1]
    etaL <- c0 + gamma + alpha[iL] + beta[iV] + phi * alt
    etaV <- c0 + alpha[iV] + beta[iL] - phi * alt
    if (any(etaL > 20 | etaV > 20)) return(1e10)
    -sum(gL * etaL - exp(etaL) + gV * etaV - exp(etaV)) + lambda_reg * (sum(alpha^2) + sum(beta^2))
  }
  
  grad <- function(p) {
    alpha <- c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)]))
    beta  <- c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)]))
    c0 <- p[2 * n_eq - 1]; gamma <- p[2 * n_eq]; phi <- p[2 * n_eq + 1]
    dL <- exp(c0 + gamma + alpha[iL] + beta[iV] + phi * alt) - gL
    dV <- exp(c0 + alpha[iV] + beta[iL] - phi * alt) - gV
    ga_f <- sum_by_idx(dL, iL, n_eq) + sum_by_idx(dV, iV, n_eq) + 2 * lambda_reg * alpha
    gb_f <- sum_by_idx(dL, iV, n_eq) + sum_by_idx(dV, iL, n_eq) + 2 * lambda_reg * beta
    c(ga_f[1:(n_eq - 1)] - ga_f[n_eq], gb_f[1:(n_eq - 1)] - gb_f[n_eq],
      sum(dL + dV), sum(dL), sum(alt * (dL - dV)))
  }
  
  fit <- optim(rep(0, 2 * n_eq + 1), obj, gr = grad, method = "BFGS", control = list(maxit = 500))
  p <- fit$par
  list(
    alpha = setNames(c(p[1:(n_eq - 1)], -sum(p[1:(n_eq - 1)])), eq),
    beta  = setNames(c(p[n_eq:(2 * n_eq - 2)], -sum(p[n_eq:(2 * n_eq - 2)])), eq)
  )
}

df_burnin <- partidos_8b |> filter(fecha_partido < as.Date("2018-01-01"))
f1_fit    <- ajustar_f1_estatico(df_burnin, lambda_reg = 5)
cat(sprintf("Estados iniciales f1 estimados sobre %d partidos (2016-2017, %d clubes).\n",
            nrow(df_burnin), length(f1_fit$alpha)))

# Universo dinámico 2018-2024 (estrictamente posterior al burn-in de f1)
partidos_dyn <- partidos_8b |> filter(fecha_partido >= as.Date("2018-01-01"))
eq_all  <- sort(unique(c(partidos_8b$equipo_local, partidos_8b$equipo_visita)))
n_eq    <- length(eq_all)
att_0   <- coalesce(as.numeric(f1_fit$alpha[eq_all]), 0)
def_0   <- coalesce(as.numeric(f1_fit$beta[eq_all]),  0)

idx_L   <- match(partidos_dyn$equipo_local, eq_all)
idx_V   <- match(partidos_dyn$equipo_visita, eq_all)
gL_dyn  <- partidos_dyn$goles_local
gV_dyn  <- partidos_dyn$goles_visita
alt_dyn <- partidos_dyn$choque_altura
esB_dyn <- partidos_dyn$es_B

# ==============================================================================
# 3. FILTROS GAS-POISSON CON f1 ESTÁTICO (ÚNICO vs SEPARADO A/B)
# ==============================================================================
correr_gas_8b <- function(par, n_obs, modo = "unico") {
  c0    <- par[1]
  gamma <- par[2]
  phi   <- par[3]
  
  if (modo == "unico") {
    a_att_A <- 0.5 * plogis(par[4]); a_def_A <- 0.5 * plogis(par[5])
    b_att_A <- plogis(par[6]);       b_def_A <- plogis(par[7])
    a_att_B <- a_att_A; a_def_B <- a_def_A; b_att_B <- b_att_A; b_def_B <- b_def_A
  } else {
    a_att_A <- 0.5 * plogis(par[4]); a_def_A <- 0.5 * plogis(par[5]); b_att_A <- plogis(par[6]); b_def_A <- b_att_A
    a_att_B <- 0.5 * plogis(par[7]); a_def_B <- 0.5 * plogis(par[8]); b_att_B <- plogis(par[9]); b_def_B <- b_att_B
  }
  
  att  <- att_0
  def  <- def_0
  etaL <- numeric(n_obs)
  etaV <- numeric(n_obs)
  
  for (t in seq_len(n_obs)) {
    il <- idx_L[t]; iv <- idx_V[t]
    eL <- c0 + gamma + att[il] + def[iv] + phi * alt_dyn[t]
    eV <- c0 + att[iv] + def[il] - phi * alt_dyn[t]
    if (eL > 4) eL <- 4 else if (eL < -4) eL <- -4
    if (eV > 4) eV <- 4 else if (eV < -4) eV <- -4
    
    etaL[t] <- eL; etaV[t] <- eV
    sL <- gL_dyn[t] - exp(eL)
    sV <- gV_dyn[t] - exp(eV)
    
    if (esB_dyn[t] == 0L) {
      att[il] <- b_att_A * att[il] + a_att_A * sL
      def[iv] <- b_def_A * def[iv] + a_def_A * sL
      att[iv] <- b_att_A * att[iv] + a_att_A * sV
      def[il] <- b_def_A * def[il] + a_def_A * sV
    } else {
      att[il] <- b_att_B * att[il] + a_att_B * sL
      def[iv] <- b_def_B * def[iv] + a_def_B * sL
      att[iv] <- b_att_B * att[iv] + a_att_B * sV
      def[il] <- b_def_B * def[il] + a_def_B * sV
    }
  }
  list(etaL = etaL, etaV = etaV)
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

probs_desde_tasas <- function(lam_v, mu_v) {
  t(vapply(seq_along(lam_v), function(k) {
    mat <- outer(dpois(0:15, lam_v[k]), dpois(0:15, mu_v[k]))
    c(p_L = sum(mat[lower.tri(mat)]), p_E = sum(diag(mat)), p_V = sum(mat[upper.tri(mat)]))
  }, numeric(3)))
}

# ==============================================================================
# 4. EVALUACIÓN WALK-FORWARD EXPANSIVA ANUAL (2020-2024)
# ==============================================================================
evaluar_8b <- function(modo, etiqueta) {
  cat(sprintf("Estimando y evaluando %s...\n", etiqueta))
  t0 <- Sys.time()
  preds_anios <- list(); params_log <- list()
  
  p_init <- if (modo == "unico") {
    c(0.11, 0.23, 0.30, qlogis(0.012 / 0.5), qlogis(0.008 / 0.5), qlogis(0.985), qlogis(0.988))
  } else {
    c(0.11, 0.23, 0.30,
      qlogis(0.010 / 0.5), qlogis(0.008 / 0.5), qlogis(0.988),
      qlogis(0.014 / 0.5), qlogis(0.010 / 0.5), qlogis(0.980))
  }
  
  for (anio in 2020:2024) {
    fecha_ini_anio <- min(partidos_dyn$fecha_partido[partidos_dyn$temporada_num == anio], na.rm = TRUE)
    n_train        <- sum(partidos_dyn$fecha_partido < fecha_ini_anio)
    idx_mle        <- seq_len(n_train)
    
    obj_fn <- function(par) {
      f <- correr_gas_8b(par, n_train, modo = modo)
      val <- -sum(gL_dyn[idx_mle] * f$etaL - exp(f$etaL) + gV_dyn[idx_mle] * f$etaV - exp(f$etaV))
      if (!is.finite(val)) 1e10 else val
    }
    
    fit    <- optim(p_init, obj_fn, method = "BFGS", control = list(maxit = 350))
    p_hat  <- fit$par
    p_init <- p_hat
    
    if (modo == "unico") {
      params_log[[as.character(anio)]] <- tibble(
        anio = anio, c0 = round(p_hat[1], 3), gamma = round(p_hat[2], 3), phi_alt = round(p_hat[3], 3),
        a_att = round(0.5 * plogis(p_hat[4]), 4), a_def = round(0.5 * plogis(p_hat[5]), 4),
        b_att = round(plogis(p_hat[6]), 4), b_def = round(plogis(p_hat[7]), 4)
      )
    } else {
      params_log[[as.character(anio)]] <- tibble(
        anio = anio, c0 = round(p_hat[1], 3), gamma = round(p_hat[2], 3), phi_alt = round(p_hat[3], 3),
        a_att_A = round(0.5 * plogis(p_hat[4]), 4), a_def_A = round(0.5 * plogis(p_hat[5]), 4), b_A = round(plogis(p_hat[6]), 4),
        a_att_B = round(0.5 * plogis(p_hat[7]), 4), a_def_B = round(0.5 * plogis(p_hat[8]), 4), b_B = round(plogis(p_hat[9]), 4)
      )
    }
    
    idx_eval <- which(partidos_dyn$temporada_num == anio)
    f_eval   <- correr_gas_8b(p_hat, max(idx_eval), modo = modo)
    lam_v    <- exp(f_eval$etaL[idx_eval])
    mu_v     <- exp(f_eval$etaV[idx_eval])
    p_mat    <- probs_desde_tasas(lam_v, mu_v)
    
    preds_anios[[as.character(anio)]] <- partidos_dyn[idx_eval, ] |>
      transmute(
        modelo = etiqueta, temporada_num, division, jornada, fecha_partido,
        equipo_local, equipo_visita, goles_local, goles_visita,
        lam = lam_v, mu = mu_v,
        p_L = p_mat[, "p_L"], p_E = p_mat[, "p_E"], p_V = p_mat[, "p_V"],
        rps = calcular_rps(p_L, p_E, goles_local, goles_visita),
        logloss = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
      )
  }
  cat(sprintf("  -> Completado en %.1f s.\n", as.numeric(difftime(Sys.time(), t0, units = "secs"))))
  list(preds = bind_rows(preds_anios), params = bind_rows(params_log))
}

res_8b1 <- evaluar_8b("unico", "2. GAS 8b-1 (f1 estático)")
res_8b2 <- evaluar_8b("ab",    "3. GAS 8b-2 (f1 estático + A/B)")

saveRDS(list(gas_8b1 = res_8b1, gas_8b2 = res_8b2),
        file.path(dirname(ruta), "resultados_int8b_2020_2024.rds"))

# ==============================================================================
# 5. TABLA COMPARATIVA EMPAREJADA CONTRA M5 Y GAS 8a (2020-2024, n = 2496)
# ==============================================================================
llaves <- c("temporada_num", "division", "jornada", "fecha_partido", "equipo_local", "equipo_visita")
ref_m5 <- pred_m5 |> select(all_of(llaves), cluster_jor, rps_m5 = rps, ll_m5 = logloss)

todos_8b <- bind_rows(
  pred_m5 |> mutate(modelo = "0. M5 Benchmark (Estático L2)") |>
    select(modelo, all_of(llaves), goles_local, goles_visita, lam, mu, p_L, p_E, p_V, rps, logloss),
  res_int8$gas2$preds |> mutate(modelo = "1. GAS 8a (f1=0, único)"),
  res_8b1$preds,
  res_8b2$preds
) |>
  inner_join(ref_m5, by = llaves)

armar_resumen_8b <- function(df_sub, segmento) {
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

cat("\n--- EVALUACIÓN INTENTO 8b (2020-2024 | d < 0 y DM > 0 = MEJORA SOBRE M5) ---\n")
tabla_8b <- bind_rows(
  armar_resumen_8b(todos_8b, "GLOBAL (A+B)"),
  armar_resumen_8b(todos_8b |> filter(division == "primera_a"), "Primera A"),
  armar_resumen_8b(todos_8b |> filter(division == "primera_b"), "Primera B")
)
print(as.data.frame(tabla_8b), row.names = FALSE)

cat("\n--- HIPERPARÁMETROS 8b-1 (f1 estático) ---\n")
print(as.data.frame(res_8b1$params), row.names = FALSE)
cat("\n--- HIPERPARÁMETROS 8b-2 (f1 estático + A/B) ---\n")
print(as.data.frame(res_8b2$params), row.names = FALSE)
