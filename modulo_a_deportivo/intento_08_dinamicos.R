library(readr)
library(dplyr)

# ==============================================================================
# INTENTO 8: MODELOS DINÁMICOS (SGD-POISSON PRI 1, GAS-POISSON, GAS-SKELLAM)
# Evaluación walk-forward estricta 2020-2024 contra benchmark_m5_2020_2024.rds
# ==============================================================================

ruta <- file.path(
  Sys.getenv("USERPROFILE"),
  "Proyectos/observatorio-futbol-chileno/modulo_a_deportivo/data/partidos_features.csv"
)
ruta_bench <- file.path(dirname(ruta), "benchmark_m5_2020_2024.rds")
pred_m5    <- readRDS(ruta_bench)

# 1. Carga y preparación cronológica estricta (2016-2024; 2025 sigue sellado)
raw_8 <- read_csv(ruta, show_col_types = FALSE) |>
  filter(!is.na(fecha_partido), !is.na(estadio), !is.na(goles_local), !is.na(goles_visita)) |>
  mutate(fecha_partido = as.Date(fecha_partido)) |>
  filter(fecha_partido < as.Date("2025-01-01"))

perfil_alt <- raw_8 |>
  group_by(equipo_local) |>
  summarise(alt_base = median(altitud_estadio_msnm, na.rm = TRUE), .groups = "drop")

partidos_8 <- raw_8 |>
  left_join(perfil_alt, by = c("equipo_visita" = "equipo_local")) |>
  mutate(
    temporada_num = suppressWarnings(as.integer(as.character(temporada))),
    choque_altura = as.integer(coalesce(altitud_estadio_msnm, 0) >= 1800 & coalesce(alt_base, 0) < 1500)
  ) |>
  arrange(fecha_partido, division, jornada, equipo_local, equipo_visita)

# Pre-indexación rápida para los filtros recursivos
eq_all <- sort(unique(c(partidos_8$equipo_local, partidos_8$equipo_visita)))
n_eq   <- length(eq_all)
idx_L  <- match(partidos_8$equipo_local, eq_all)
idx_V  <- match(partidos_8$equipo_visita, eq_all)
gL_all <- partidos_8$goles_local
gV_all <- partidos_8$goles_visita
z_all  <- gL_all - gV_all
alt_all <- partidos_8$choque_altura
fec_all <- as.numeric(partidos_8$fecha_partido)
yr_all  <- as.integer(format(partidos_8$fecha_partido, "%Y"))

# Métricas e inferencia robusta (sin name shadowing)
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

probs_desde_tasas <- function(lam_v, mu_v) {
  t(vapply(seq_along(lam_v), function(k) {
    mat <- outer(dpois(0:15, lam_v[k]), dpois(0:15, mu_v[k]))
    c(p_L = sum(mat[lower.tri(mat)]), p_E = sum(diag(mat)), p_V = sum(mat[upper.tri(mat)]))
  }, numeric(3)))
}


# ==============================================================================
# FILTROS RECURSIVOS (ESTADO INICIAL f_1 = 0, SIN SOBREAJUSTE DE 2N PARÁMETROS)
# ==============================================================================

# Filtro 1-parámetro por club (usado por SGD-Poisson PRI 1 y GAS-Skellam)
correr_filtro_1p <- function(par, n_obs) {
  c0        <- par[1]
  gamma     <- par[2]
  phi       <- par[3]
  a         <- 0.5 * plogis(par[4])   # tasa de aprendizaje en (0, 0.5)
  b         <- plogis(par[5])         # persistencia por partido en (0, 1)
  kappa_off <- plogis(par[6])         # retención tras >45 días sin jugar
  
  r <- numeric(n_eq)
  last_f <- rep(NA_real_, n_eq)
  etaL <- numeric(n_obs)
  etaV <- numeric(n_obs)
  
  for (t in seq_len(n_obs)) {
    il <- idx_L[t]; iv <- idx_V[t]; ft <- fec_all[t]
    if (!is.na(last_f[il]) && (ft - last_f[il]) > 45) r[il] <- kappa_off * r[il]
    if (!is.na(last_f[iv]) && (ft - last_f[iv]) > 45) r[iv] <- kappa_off * r[iv]
    
    eL <- c0 + gamma + r[il] - r[iv] + phi * alt_all[t]
    eV <- c0 + r[iv] - r[il] - phi * alt_all[t]
    if (eL > 4) eL <- 4 else if (eL < -4) eL <- -4
    if (eV > 4) eV <- 4 else if (eV < -4) eV <- -4
    
    etaL[t] <- eL; etaV[t] <- eV
    lam <- exp(eL); mu <- exp(eV)
    
    # Score exacto compartido: (gL - lam) - (gV - mu) = z - (lam - mu)
    sc <- (gL_all[t] - lam) - (gV_all[t] - mu)
    r[il] <- b * r[il] + a * sc
    r[iv] <- b * r[iv] - a * sc
    last_f[il] <- ft; last_f[iv] <- ft
  }
  list(etaL = etaL, etaV = etaV)
}

# Filtro 2-parámetros por club (GAS-Poisson: ataque alpha, defensa beta)
correr_filtro_2p <- function(par, n_obs) {
  c0        <- par[1]
  gamma     <- par[2]
  phi       <- par[3]
  a_att     <- 0.5 * plogis(par[4])
  a_def     <- 0.5 * plogis(par[5])
  b_att     <- plogis(par[6])
  b_def     <- plogis(par[7])
  kappa_off <- plogis(par[8])
  
  att <- numeric(n_eq)
  def <- numeric(n_eq)
  last_f <- rep(NA_real_, n_eq)
  etaL <- numeric(n_obs)
  etaV <- numeric(n_obs)
  
  for (t in seq_len(n_obs)) {
    il <- idx_L[t]; iv <- idx_V[t]; ft <- fec_all[t]
    if (!is.na(last_f[il]) && (ft - last_f[il]) > 45) {
      att[il] <- kappa_off * att[il]; def[il] <- kappa_off * def[il]
    }
    if (!is.na(last_f[iv]) && (ft - last_f[iv]) > 45) {
      att[iv] <- kappa_off * att[iv]; def[iv] <- kappa_off * def[iv]
    }
    
    eL <- c0 + gamma + att[il] + def[iv] + phi * alt_all[t]
    eV <- c0 + att[iv] + def[il] - phi * alt_all[t]
    if (eL > 4) eL <- 4 else if (eL < -4) eL <- -4
    if (eV > 4) eV <- 4 else if (eV < -4) eV <- -4
    
    etaL[t] <- eL; etaV[t] <- eV
    sL <- gL_all[t] - exp(eL)
    sV <- gV_all[t] - exp(eV)
    
    att[il] <- b_att * att[il] + a_att * sL
    def[iv] <- b_def * def[iv] + a_def * sL
    att[iv] <- b_att * att[iv] + a_att * sV
    def[il] <- b_def * def[il] + a_def * sV
    last_f[il] <- ft; last_f[iv] <- ft
  }
  list(etaL = etaL, etaV = etaV)
}

# Funciones de pérdida negativa (MLE sobre 2017..anio-1; 2016 = burn-in puro)
nll_poisson <- function(etaL, etaV, idx_eval) {
  eL <- etaL[idx_eval]; eV <- etaV[idx_eval]
  val <- -sum(gL_all[idx_eval] * eL - exp(eL) + gV_all[idx_eval] * eV - exp(eV))
  if (!is.finite(val)) 1e10 else val
}

nll_skellam <- function(etaL, etaV, idx_eval) {
  eL <- etaL[idx_eval]; eV <- etaV[idx_eval]
  lam <- exp(eL); mu <- exp(eV)
  z   <- z_all[idx_eval]
  x   <- 2 * sqrt(lam * mu)
  bI  <- besselI(x, abs(z), expon.scaled = TRUE)
  ll  <- -(sqrt(lam) - sqrt(mu))^2 + 0.5 * z * (eL - eV) + log(pmax(bI, 1e-300))
  val <- -sum(ll)
  if (!is.finite(val)) 1e10 else val
}

# ==============================================================================
# EVALUACIÓN WALK-FORWARD EXPANSIVA ANUAL (2020-2024)
# ==============================================================================
evaluar_dinamico <- function(tipo, etiqueta) {
  cat(sprintf("Estimando y evaluando %s...\n", etiqueta))
  t0 <- Sys.time()
  preds_anios <- list()
  params_log  <- list()
  
  p_init <- if (tipo == "gas_2p") {
    c(0.15, 0.22, 0.30, qlogis(0.05 / 0.5), qlogis(0.05 / 0.5), qlogis(0.98), qlogis(0.98), qlogis(0.85))
  } else {
    c(0.15, 0.22, 0.30, qlogis(0.04 / 0.5), qlogis(0.98), qlogis(0.85))
  }
  
  for (anio in 2020:2024) {
    # Entrenamiento estrictamente hasta el día previo al primer partido de temporada == anio
    fecha_ini_anio <- min(partidos_8$fecha_partido[partidos_8$temporada_num == anio], na.rm = TRUE)
    n_train        <- sum(partidos_8$fecha_partido < fecha_ini_anio)
    idx_mle        <- which(partidos_8$fecha_partido < fecha_ini_anio & yr_all >= 2017)
    
    obj_fn <- function(par) {
      if (tipo == "sgd_1p") {
        f <- correr_filtro_1p(par, n_train)
        nll_poisson(f$etaL, f$etaV, idx_mle)
      } else if (tipo == "skellam_1p") {
        f <- correr_filtro_1p(par, n_train)
        nll_skellam(f$etaL, f$etaV, idx_mle)
      } else {
        f <- correr_filtro_2p(par, n_train)
        nll_poisson(f$etaL, f$etaV, idx_mle)
      }
    }
    
    fit <- optim(p_init, obj_fn, method = "BFGS", control = list(maxit = 300))
    p_hat  <- fit$par
    p_init <- p_hat # warm start para el año siguiente
    
    # Guardamos hiperparámetros interpretables
    if (tipo == "gas_2p") {
      params_log[[as.character(anio)]] <- tibble(
        modelo = etiqueta, anio = anio,
        c0 = round(p_hat[1], 3), gamma = round(p_hat[2], 3), phi_alt = round(p_hat[3], 3),
        a_att = round(0.5 * plogis(p_hat[4]), 4), a_def = round(0.5 * plogis(p_hat[5]), 4),
        b_att = round(plogis(p_hat[6]), 4), b_def = round(plogis(p_hat[7]), 4),
        kappa_off = round(plogis(p_hat[8]), 4)
      )
    } else {
      params_log[[as.character(anio)]] <- tibble(
        modelo = etiqueta, anio = anio,
        c0 = round(p_hat[1], 3), gamma = round(p_hat[2], 3), phi_alt = round(p_hat[3], 3),
        a = round(0.5 * plogis(p_hat[4]), 4), b = round(plogis(p_hat[5]), 4),
        kappa_off = round(plogis(p_hat[6]), 4)
      )
    }
    
    # Corremos el filtro congelado hasta el final de temporada == anio
    idx_eval_anio <- which(partidos_8$temporada_num == anio)
    n_hasta_anio  <- max(idx_eval_anio)
    f_eval <- if (tipo == "gas_2p") correr_filtro_2p(p_hat, n_hasta_anio) else correr_filtro_1p(p_hat, n_hasta_anio)
    
    lam_v <- exp(f_eval$etaL[idx_eval_anio])
    mu_v  <- exp(f_eval$etaV[idx_eval_anio])
    p_mat <- probs_desde_tasas(lam_v, mu_v)
    
    preds_anios[[as.character(anio)]] <- partidos_8[idx_eval_anio, ] |>
      transmute(
        modelo        = etiqueta,
        temporada_num = temporada_num,
        division      = division,
        jornada       = jornada,
        fecha_partido = fecha_partido,
        equipo_local  = equipo_local,
        equipo_visita = equipo_visita,
        goles_local   = goles_local,
        goles_visita  = goles_visita,
        lam           = lam_v,
        mu            = mu_v,
        p_L           = p_mat[, "p_L"],
        p_E           = p_mat[, "p_E"],
        p_V           = p_mat[, "p_V"],
        rps           = calcular_rps(p_L, p_E, goles_local, goles_visita),
        logloss       = calcular_logloss(p_L, p_E, p_V, goles_local, goles_visita)
      )
  }
  
  cat(sprintf("  -> Completado en %.1f s.\n", as.numeric(difftime(Sys.time(), t0, units = "secs"))))
  list(preds = bind_rows(preds_anios), params = bind_rows(params_log))
}

res_sgd1 <- evaluar_dinamico("sgd_1p",     "1. SGD-Poisson (PRI 1)")
res_gas2 <- evaluar_dinamico("gas_2p",     "2. GAS-Poisson (Att/Def)")
res_skel <- evaluar_dinamico("skellam_1p", "3. GAS-Skellam (1-param)")

# Guardamos en disco para reutilizar en Etapa 3 (Ensamble)
ruta_int8 <- file.path(dirname(ruta), "resultados_int8_2020_2024.rds")
saveRDS(list(sgd1 = res_sgd1, gas2 = res_gas2, skel = res_skel), ruta_int8)
cat("\nResultados guardados en:", ruta_int8, "\n")

# ==============================================================================
# TABLAS COMPARATIVAS EMPAREJADAS CONTRA M5 (2020-2024, n = 2496)
# ==============================================================================
llaves <- c("temporada_num", "division", "jornada", "fecha_partido", "equipo_local", "equipo_visita")

ref_m5 <- pred_m5 |>
  select(all_of(llaves), cluster_jor, rps_m5 = rps, ll_m5 = logloss)

todos_8 <- bind_rows(
  pred_m5 |> mutate(modelo = "0. M5 Benchmark (Estático L2)") |>
    select(modelo, all_of(llaves), goles_local, goles_visita, lam, mu, p_L, p_E, p_V, rps, logloss),
  res_sgd1$preds,
  res_gas2$preds,
  res_skel$preds
) |>
  inner_join(ref_m5, by = llaves)

armar_resumen_8 <- function(df_sub, segmento) {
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

cat("\n--- EVALUACIÓN GLOBAL Y POR DIVISIÓN (2020-2024 | d < 0 y DM > 0 = MEJORA SOBRE M5) ---\n")
tabla_8 <- bind_rows(
  armar_resumen_8(todos_8, "GLOBAL (A+B)"),
  armar_resumen_8(todos_8 |> filter(division == "primera_a"), "Primera A"),
  armar_resumen_8(todos_8 |> filter(division == "primera_b"), "Primera B")
)
print(as.data.frame(tabla_8), row.names = FALSE)

cat("\n--- HIPERPARÁMETROS ESTIMADOS POR AÑO (FÍJATE EN kappa_off Y phi_alt) ---\n")
cat("\n[SGD-Poisson PRI 1]\n"); print(as.data.frame(res_sgd1$params), row.names = FALSE)
cat("\n[GAS-Poisson Att/Def]\n"); print(as.data.frame(res_gas2$params), row.names = FALSE)
cat("\n[GAS-Skellam 1-param]\n"); print(as.data.frame(res_skel$params), row.names = FALSE)


