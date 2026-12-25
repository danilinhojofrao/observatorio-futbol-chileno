# Observatorio de Fútbol Chileno — Módulo A: Predicción Probabilística en Ligas de Alta Paridad (2016–2025)

**Resumen:** Modelo probabilístico para la Primera División (Primera A) y Primera B de Chile cuya especificación final utiliza únicamente **resultados históricos y altitud geográfica**, combinando un motor generativo Poisson regularizado (`M5`) con `MOV-Elo (+ altura)` mediante un `Linear Pool 65/35` fijado *a priori*. En el examen *out-of-time* limpio sobre la temporada sellada **2025 (`n = 480`)**, el ensamble registró **`RPS = 0.2206`** frente a `0.2213` de `M5` (`ΔRPS = -0.0007`, IC 95 % `[-0.0017, +0.0002]`, `p = 0.1822`), con evidencia sugerente de mejora en Primera B (`p = 0.0465` en RPS; `p = 0.0100` en Log-Loss), y quedó a **`+0.0076` RPS** del consenso de cuotas de cierre del mercado de apuestas (`0.2130`; brecha no significativa en Primera B con `+0.0047`, `p = 0.2268`). Las conclusiones quedan acotadas por el tamaño de la muestra de prueba (una temporada) y por la ausencia de métricas de proceso como *Expected Goals*, remates o bajas/alineaciones.

---

## 1. Arquitectura Oficial de Producción

El sistema adopta una arquitectura dual que separa la modelación de conteos de goles de la predicción ordinal 1X2:

* **Motor Generativo (`M5` — goles esperados, Over/Under, hándicaps y marcadores exactos):**
  Evolución regularizada del marco de Dixon & Coles (1997) sin el parámetro $\rho$, basada en dos tasas de Poisson independientes centradas ($c_0$) con ventaja local ($\gamma$), fuerzas de ataque ($\alpha_i$) y defensa ($\beta_i$) con restricción de suma cero, penalización Ridge $L_2$ ($\lambda_{\text{reg}} = 5$), decaimiento temporal exponencial diferenciado (`vida media = 365 días` en Primera A; `240 días` en Primera B) y choque asimétrico de altitud ($\phi$ para sedes $\ge 1.800\text{ msnm}$ recibiendo visitantes cuya altitud base es $< 1.500\text{ msnm}$):

$$\log \lambda_{ij} = c_0 + \gamma + \alpha_i + \beta_j + \phi \cdot \mathbb{I}(\text{choque altura})$$

$$\log \mu_{ij} = c_0 + \alpha_j + \beta_i - \phi \cdot \mathbb{I}(\text{choque altura})$$

* **Motor Oficial 1X2 (`Linear Pool 65/35`):**
  Combinación lineal convexa —con pesos fijados *a priori* antes de evaluar 2025— de las probabilidades 1X2 de `M5` y de `MOV-Elo (+ altura)` mapeado vía Regresión Logística Ordinal (congelado con parámetros estimados en `2016–2024`: $K_0 = 1.07$, $\delta = 1.500$, $H_0 = 49.6$, $\beta_{\text{alt}} = 122.1$):

$$\hat{P}_{1X2}^{\text{pool}} = 0.65\,\hat{P}_{1X2}^{\text{M5}} + 0.35\,\hat{P}_{1X2}^{\text{MOV-Elo}}$$

---

## 2. Examen Final *Out-of-Time* — Bóveda Sellada 2025 (`n = 480`)

La temporada **2025** (`240` Primera A, `240` Primera B y `32` partidos con choque de altitud) permaneció sellada durante toda la selección de variables, ablación de familias y autopsia de errores (`2020–2024`). Se abrió una única vez con los modelos y el perfil de altitud base congelados al `31-12-2024`. **Estas son las únicas métricas completamente libres de sesgo de selección.**

| Modelo (Congelado pre-2025) | Global RPS | Global LL | Global ECE | Primera A RPS | Primera B RPS | $\Delta\text{RPS}$ vs `M5` (Global) | $\Delta\text{RPS}$ vs `M5` (B) | $p$-valor DM (B: RPS / LL) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `0. Poisson Base (sin altura)` | `0.2218` | `1.0525` | `0.0226` | `0.2187` | `0.2248` | `+0.0004` | `+0.0008` | `0.5534` / `0.5897` |
| `1. M5 Campeón (Poisson L2 + Altura)` | `0.2213` | `1.0515` | `0.0235` | **`0.2187`** | `0.2240` | `0.0000` | `0.0000` | — |
| `2. MOV-Elo (+ altura) + OLR` | **`0.2204`** | **`1.0488`** | `0.0212` | `0.2200` | **`0.2208`** | `-0.0010` | `-0.0032` | `0.1296` / `0.0404` |
| `3. Linear Pool 50/50 (M5 + Elo)` | **`0.2204`** | **`1.0488`** | `0.0197` | `0.2189` | `0.2220` | `-0.0009` | `-0.0020` | `0.0598` / `0.0140` |
| **`4. Linear Pool 65/35 (Oficial 1X2)`** | `0.2206` | `1.0493` | `0.0174` | `0.2188` | `0.2225` | `-0.0007` | `-0.0015` | `0.0465` / `0.0100` |

### Lectura rigurosa de los resultados de 2025
* **Elección *a priori* vs. desempeño observado del `Linear Pool 65/35`:** En RPS y Log-Loss globales de 2025, `MOV-Elo` solo y el `Linear Pool 50/50` (`0.2204` / `1.0488`) superaron levemente al `65/35` (`0.2206` / `1.0493`). La justificación metodológica para retener `65/35` es estrictamente *ex ante*: **sus pesos se fijaron antes de abrir la bóveda de 2025**, ponderando a favor del modelo que dominó de forma consistente el conjunto de desarrollo (`M5`). Como consecuencias observadas *ex post* en 2025 —no como criterios de selección—, el `65/35` mantuvo intacto el rendimiento de `M5` en Primera A (`+0.0001`, `p = 0.9072`, frente a `+0.0013` de `MOV-Elo` solo) y registró la estimación puntual más baja de ECE (`0.0174`). No obstante, dado que el ECE sobre `n = 480` en 10 deciles (~48 partidos por bloque) presenta alta varianza muestral y no se reporta intervalo de confianza, las diferencias entre `0.0174`, `0.0197` y `0.0212` probablemente caben dentro del ruido muestral y **no establecen superioridad en calibración**.
* **Evidencia sugerente en Primera B y mecanismo parcial:** En Primera B (`n = 240`), el `65/35` obtuvo `ΔRPS = -0.0015` (IC 95 % `[-0.0028, -0.0002]`, `p = 0.0465`) y `ΔLL = -0.0058` (`p = 0.0100`). Al haberse evaluado múltiples modelos, dos métricas y tres cortes en una sola temporada de 240 partidos, este resultado se reporta con cautela como **evidencia sugerente** (más robusta en Log-Loss) y no como prueba definitiva. Asimismo, aunque en Primera B 2025 el volumen de goles cayó (`2.34` observados vs. `2.50` esperados por `M5`) y los empates subieron a `30.4 %` (vs. `26.5 %` proyectados), por la propia identidad de la Sección 4 (entre $\Delta_D^2 / 4$ y $\Delta_D^2 / 2$), una brecha de `3.9` puntos porcentuales en empates explica un costo del orden de `0.0004–0.0008` RPS (según si el desajuste se reparte simétricamente o desde un solo lado) —solo una fracción del `-0.0015` (`65/35`) o del `-0.0032` (`MOV-Elo`). Queda como hipótesis que la mayor parte de la brecha en B proviene de diferencias en la ordenación relativa de fuerzas y en la velocidad de actualización partido a partido de `MOV-Elo`, no del ajuste de empates por sí solo.
* **Choque de altitud en 2025 (`n = 32`):** En los partidos jugados sobre `1.800 msnm` contra rivales del llano, `M5` obtuvo `RPS = 0.2040` frente a `0.2224` de `Poisson Base` (`-0.0184`, `p = 0.0819`) y `Log-Loss = 0.9994` vs. `1.0495` (`-0.0501`, `p = 0.0928`). Al no alcanzar significancia al 5 % y concentrarse en pocos clubes locales en altura, el resultado se interpreta como **direccionalmente consistente** con el período de desarrollo.

### 2.1 Contraste *Out-of-Time* contra el Mercado de Apuestas (Cuotas de Cierre 2025, `n = 480`)

Para situar el desempeño del sistema frente a la frontera informacional real, se recolectaron las cuotas decimales de cierre promedio de mercado (1X2) de **BetExplorer** para los **480 partidos de la temporada 2025** (`240` Primera A y `240` Primera B; cobertura `100.0 %`, `0` valores faltantes y **`0` discrepancias de marcador** frente a la base de Wikipedia). El *overround* promedio refleja la brecha estructural de liquidez entre categorías: **`1.0752`** en Primera A (`1.0651–1.0824`) frente a **`1.0938`** en Primera B (`1.0839–1.1027`; global `1.0845`).

Las cuotas se convirtieron a probabilidades implícitas justas mediante **normalización proporcional** y mediante el **método de potencia (*Power* `de-vigging`)**, que corrige el sesgo *favorite-longshot*. Los resultados frente al **`Linear Pool 65/35`** (congelado pre-2025) bajo *Power de-vigging* son:

| Segmento (`n`) | Mercado (Power) RPS / LL | `Linear Pool 65/35` RPS / LL | $\Delta\text{RPS}$ (Pool $-$ Mkt) | IC 95 % *Clustered* (RPS) | $p$-valor DM (RPS / LL) | Peso óptimo mercado ($w_{\text{mkt}}$) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Global (`480`)** | **`0.2130`** / **`1.0267`** | `0.2206` / `1.0493` | `+0.0076` | `[+0.0024, +0.0127]` | `0.0056` / `0.0050` | `1.000` (RPS) / `1.000` (LL) |
| **Primera A (`240`)** | **`0.2081`** / **`0.9811`** | `0.2188` / `1.0111` | `+0.0106` | `[+0.0035, +0.0176]` | `0.0070` / `0.0095` | `1.000` (RPS) / `1.000` (LL) |
| **Primera B (`240`)** | **`0.2178`** / **`1.0724`** | `0.2225` / `1.0876` | `+0.0047` | `[-0.0036, +0.0126]` | `0.2268` / `0.1741` | `0.957` (RPS) / `0.995` (LL) |

*(Nota: bajo normalización proporcional, el mercado registra `RPS = 0.2134` / `LL = 1.0283` global; `0.2093` / `0.9854` en Primera A; y `0.2176` / `1.0712` en Primera B).*

* **Brecha acotada y gradiente de liquidez:** El mercado de cierre supera significativamente al modelo globalmente (`+0.0076` RPS, `p = 0.0056`) y en Primera A (`+0.0106` RPS, `p = 0.0070`), donde la mayor liquidez y cobertura mediática incorporan información ausente en los marcadores históricos (alineaciones, bajas, *xG*). En **Primera B** —mercado menos líquido y con mayor margen—, la brecha se reduce a menos de la mitad (`+0.0047` RPS, `p = 0.2268`; `+0.0153` LL, `p = 0.1741`), no resultando estadísticamente distinguible de cero con `n = 240` (aunque con potencia acotada para detectar diferencias pequeñas). La correlación entre probabilidades del `Pool 65/35` y el mercado alcanza `0.692` en victoria local, `0.613` en empate y `0.687` en victoria visitante.
* **Test exploratorio de abarcamiento (*encompassing*):** Al optimizar una combinación convexa $`w \hat{P}_{\text{mkt}} + (1 - w) \hat{P}_{\text{pool}}`$
 sobre 2025, el mercado absorbe prácticamente el 100 % del peso (`w_mkt = 1.000` en Global y Primera A; `0.957` RPS / `0.995` LL en Primera B sin mejora visible al cuarto decimal). Esto es consistente con la **eficiencia informacional del mercado de cierre** respecto a resultados históricos y altitud: el aporte del sistema radica en ofrecer un motor probabilístico abierto, transparente y replicable a menos de `8` milésimos de RPS del consenso global sin datos pagos.
* **Submuestra de choque de altitud (`n = 32`):** En los partidos jugados sobre `1.800 msnm` contra rivales del llano, el `Pool 65/35` marcó `RPS = 0.2001` (`LL = 0.9885`) frente a `0.2117` (`LL = 1.0226`) del mercado (`ΔRPS = -0.0116`, `p = 0.4267`). Dado el tamaño muestral reducido y la ausencia de significancia estadística, este resultado no constituye evidencia de subvaloración de la altitud por parte del mercado.

---

## 3. Protocolo Metodológico y Separación Desarrollo vs. Test

* **Separación estricta de conjuntos:**
  * **Historial inicial (*burn-in*, `2016–2019`):** Incluidos los `450` partidos del formato `2016-17`, provee base histórica para inicializar parámetros; los equipos debutantes arrancan centrados en `0` bajo penalización $L_2$.
  * **Conjunto de desarrollo y ablación (`2020–2024`, `n = 2.496`):** Aunque se evaluó en modalidad *walk-forward* (`fecha_partido < fecha_corte`), las cifras de `2020–2024` deben leerse como métricas de desarrollo con ligero optimismo de selección.
  * **Examen *out-of-time* (`2025`, `n = 480`):** Bóveda sellada abierta una única vez al finalizar la etapa de desarrollo.
* **Origen de los hiperparámetros:**
  * **Fijados por ablación en desarrollo (`M5`):** penalización $\lambda_{\text{reg}} = 5$, vidas medias `365d` (Primera A) / `240d` (Primera B) y umbrales de altitud `>= 1.800 m` / `< 1.500 m`.
  * **Estimados en ventana expansiva anual estrictamente con pasado:** hiperparámetros de filtros dinámicos (`SGD-Poisson`, `GAS-Poisson`, `GAS-Skellam`), sistemas de rating (`Pi-ratings`, `MOV-Elo`), capas *Ordered Logit*, calibradores (`T`, `b_D`) y meta-pesos dinámicos (`w`).

---

## 4. Marco Matemático y Pruebas de Validación

* **Ranked Probability Score (RPS):** Regla de puntuación estrictamente propia para resultados ordinales $Y \in \{L, E, V\}$ (Constantinou & Fenton, 2012):

$$\text{RPS}(p, a) = \frac{1}{2}\left[(p_L - a_L)^2 + ((p_L + p_E) - (a_L + a_E))^2\right]$$

  Su descomposición $\mathbb{E}[\text{RPS}] = \text{UNC} + \text{MCB} - \text{DSC}$ separa incertidumbre intrínseca, descalibración y discriminación. Algebraicamente, un sesgo de magnitud $\Delta_D$ en empates cuesta entre $\Delta_D^2/4$ (si es simétrico entre local y visita) y $\Delta_D^2/2$ (si proviene de un solo lado) —es decir, del orden de `0.0004–0.0008` RPS para un error de 4 puntos porcentuales—, lo que explica la baja sensibilidad del RPS a $\rho$ de Dixon-Coles y a la inflación de empates.

* **Log-Loss (Ignorance Score) y ECE:** El Log-Loss complementa al RPS por su mayor potencia discriminativa en muestras medianas al ser una regla estrictamente local (Wheatcroft, 2021). El **Expected Calibration Error (ECE)** en 10 deciles y las pendientes logísticas auditan la calibración por clase ($L, E, V$).

* **Diebold-Mariano (DM) y Bootstrap Agrupado por Jornada:** Las diferencias emparejadas partido a partido ($`\Delta\text{RPS} = \text{RPS}_{\text{mod}} - \text{RPS}_{\text{ref}}`$, con `DM > 0` indicando mejora) se acompañan de intervalos de confianza al 95 % por **bootstrap no paramétrico agrupado (*clustered*) por temporada-división-jornada** (`B = 2.000`, `seed = 1897`), respetando la correlación contemporánea entre encuentros de una misma fecha.

* **Contraste Conjunto Wald + LRT y $\Delta\text{AIC}$:** En modelos anidados estimados por máxima verosimilitud (GLM Poisson y *Ordered Logit*), se exige concordancia entre el **LRT** ($LR = 2(\ell_1 - \ell_0) \sim \chi^2_k$, robusto ante asimetrías de curvatura), el **test de Wald** ($W = (\hat{\beta}/\text{SE})^2 \sim \chi^2_1$) y $\Delta\text{AIC} < -2$.

* **Dispersión de Pearson ($\chi^2/\text{gl}$) y Ley de la Varianza Total:** Se evalúa la equidispersión condicional ($\chi^2/\text{gl} \approx 1.0$) y se descompone la varianza de goles observados en:

$$\text{Var}(G) = \underbrace{\mathbb{E}[\lambda]}_{\text{Ruido irreducible Poisson}} + \underbrace{\text{Var}(\lambda)}_{\text{Señal explicada}}$$

  Un valor cercano a `1.0` indica que **no se detecta sobredispersión residual**, aunque la prueba tiene potencia acotada para capturar heterogeneidad omitida de magnitud moderada (con $n \approx 5.000$, el error estándar de la dispersión ronda `~0.024`).

* **GLM Poisson con `offset(log(tasa_M5))` y *Linear Opinion Pool*:** El término `offset` congela las tasas fuera de muestra de `M5` para auditar sesgos residuales sin reestimar fuerzas de clubes. Por la convexidad estricta del RPS (desigualdad de Jensen), combinar modelos con errores parcialmente ortogonales (correlación `0.828` entre `M5` y `MOV-Elo`) tiende a reducir varianza sin recurrir a meta-aprendices propensos al *forecast-combination puzzle*.

---

## 5. Bitácora de Desarrollo y Ablación (`2016–2024`)

Como marco empírico de referencia en literatura arbitrada, las cuotas de mercado europeas registran una brecha estructural entre primera y segunda división —por ejemplo, `0.1921` en la Premier League frente a `0.2156` en la Championship inglesa sobre siete temporadas (Constantinou & Fenton, 2013, *JGBE*, Tabla 2)—, mientras que en el benchmark multi-liga de Hubáček, Šourek & Železný (2022, Sección 5), los mejores modelos basados únicamente en marcadores históricos convergen en **`0.2101–0.2103`** RPS.

| Etapa / Intento | Hipótesis o Familia Evaluada | Resultado Empírico Principal (Desarrollo) | Decisión |
| :--- | :--- | :--- | :--- |
| **Intentos 1–6** | Baseline Dixon-Coles + ablación de $\rho$, valor de plantel Transfermarkt (**98.6 %** cobertura `2016–2026`; **100.0 %** en prueba Primera B 2024 `117/117`), superficie sintética, descanso/congestión, **escala de impredicibilidad de clásicos (`0–5`)** y altitud | $\rho$, Transfermarkt, sintética, descanso y escala de clásicos (`0–5`) no aportan ganancia OOS. El **choque de altitud ($\ge 1.800\text{ m}$)** y el decaimiento `365d/240d` con $L_2 = 5$ consolidan a **`M5`** | **`M5`** elegido como modelo base de desarrollo |
| **Diagnóstico COVID (GLM)** | Quiebre estructural de ventaja local y volumen de goles en pandemia (`2020–2021`, `n = 4.017`; `945` COVID vs. `3.072` con público) | **No se detecta evidencia de quiebre estructural** (LRT ventaja local `p = 0.2632`, volumen `p = 0.5552`, $\Delta\text{AIC} > 0$). Dispersión global $\chi^2/\text{gl} = 0.9505$ | Se retiene `2020–2024` completo; se descarta Binomial Negativa |
| **Intento 7 (Etapa 1)** | Benchmark multi-temporada de **`M5`** (`2020–2024`, `n = 2.496`) + calibración Temperatura ($T$) y Dirichlet ($T, b_D$) en `2021–2024` (`n = 1.980`) | **`M5`**: `RPS = 0.2232`, `LL = 1.0683`, `ECE = 0.0143` (goles `2.61` vs. `2.62` en A; `2.46` vs. `2.49` en B). Recalibrar empeora RPS (`0.2240` vs. `0.2236`) y LL (`1.0665–1.0675` vs. `1.0655`) | **`M5`** fijado como piso oficial; se descarta recalibración post-hoc |
| **Intentos 8 y 8b (Etapa 2)** | Modelos dinámicos *score-driven*: `SGD-Poisson (PRI 1)`, `GAS-Poisson` (Att/Def, $f_1=0$, $f_1$ estático y tasas A/B) y `GAS-Skellam` | Ninguno supera a `M5` globalmente (`0.2237–0.2252` vs. `0.2232`). El encogimiento de pretemporada (`kappa_off`) converge a `~1.0`; variantes más flexibles (`8b`) colapsan persistencia (`b_def = 0.0002`) | Descartados; la estimación simultánea $L_2$ domina en alta paridad |
| **Intento 9 (Etapa 3)** | `Pi-ratings` y `MOV-Elo` (+ Ordered Logit) con test Wald+LRT de altura + Ensamble Linear/Log Pool con `M5` | Altitud significativa al 1 % en ambas familias (`Pi`: `LR = 10.00, p = 0.0016`; `Elo`: `LR = 19.50, p < 0.0001`). Ratings solos pierden vs. `M5` (`0.2243–0.2246`). **Linear Pool 50/50** empata RPS (`0.2232`) y baja `ECE` a `0.0108`; meta-peso dinámico sobreajusta (`0.2241`) | **`MOV-Elo (+ altura)`** retenido como segundo pilar de ensamble fijo |
| **Autopsia `M5` + Varianza** | Tramos de fechas, recién ascendidos, resaca internacional (Top 7 no-grandes) y descomposición de varianza OOS (`n = 4.992` eq-partido) | El error se concentra en Fechas 1–7 (`RPS = 0.2317` vs. `0.2204` en Fechas 8–22). Ascendidos A: sesgo defensivo ($\hat{\beta} = -0.0789$, `p = 0.0355`, exploratorio). Resaca copa S2: `p = 0.0767` (NS). $\text{Var}(G) = 1.2696 \approx \mathbb{E}[\lambda] = 1.2691$, disp. OOS `0.9885`, Pseudo-$R^2 = 0.78\%$ | No se detecta sobredispersión residual con la potencia disponible; `M5` se congela para `2025` |

*Nota sobre el peso `65/35`:* No se realizó búsqueda en grilla de pesos en desarrollo; solo se evaluó `50/50` y la ventana expansiva (que en las dos últimas ventanas `2023–2024` asignó `61.7 %–67.1 %` a `M5`), motivando fijar `65/35` *a priori* antes de abrir 2025 (en desarrollo `2020–2024`, `65/35` marca `RPS = 0.2230` y `LL = 1.0677`).

---

## 6. Auditoría de Rigor Colaborativo (Validación Humano–IA)

Este módulo fue construido mediante iteración crítica continua entre **Danilo Jofré** y **Gemini 4 Neon**, con controles metodológicos cruzados:

* **Controles y proposiciones del investigador (Danilo Jofré):**
  * Exigió verificar mediante GLM el supuesto de quiebre COVID antes de excluir `2020–2021`, rescatando `945` partidos y descartando sobredispersión (`0.9505`).
  * Exigió validar `choque_altura` con **Wald + LRT** al migrar a `Pi-ratings` y `MOV-Elo`, confirmando significancia al 1 % en ambas familias.
  * Cuestionó asumir reseteos fijos de pretemporada; al dejar libre `kappa_off`, los datos lo empujaron a `~1.0`.
  * Detuvo el Intento 7 ante el *warning* de coerción de `NA` en `450` partidos de `2016-17`, verificando que el filtro cronológico mantenía íntegro el entrenamiento.
  * Formuló las hipótesis de dominio chileno (escala de clásicos `0–5`, recién ascendidos y resaca internacional en clubes no-grandes) y propuso la ponderación asimétrica `65/35` a favor de `M5`.
* **Contrapesos técnicos y correcciones econométricas (Gemini 4 Neon):**
  * Ejecutó la revisión sistemática de literatura 2010–2026 (**Deep Research**) para priorizar GAS, ratings ordinales y pools convexos sobre distribuciones complejas de bajo retorno OOS.
  * Detectó y corrigió un error silencioso de *name shadowing* en `dplyr::summarise()` en el Intento 7 (`DM = 0.02` en la referencia), asegurando inferencia exacta en Intentos 8, 9 y 2025.
  * Corrigió la formulación algebraica del `65/35` (de una mezcla anidada equivalente a `82.5/17.5` hacia la mezcla directa `0.65 M5 + 0.35 MOV-Elo`).
  * Aplicó la descomposición de varianza OOS para contextualizar el Pseudo-$`R^2`$ (`0.78 %`) frente al ruido de Poisson, manteniendo disciplina anti-*p-hacking* antes de abrir `2025`.

---

## 7. Limitaciones Estructurales

* **Frontera de datos (sin *xG*, remates ni información de bajas/alineaciones):** Aunque no se detecta sobredispersión residual con la potencia disponible (`0.9885`, $\text{SE} \approx 0.024$), eso no descarta variables omitidas de magnitud moderada; reducciones adicionales relevantes en RPS probablemente requieran métricas de proceso ofensivo/defensivo (tiros al arco, *xG*, posesiones peligrosas) e información de bajas/alineaciones, difíciles de recolectar de forma estable y gratuita en ambas categorías chilenas.
* **Distancia de viaje general no modelada:** La literatura presenta **evidencia mixta** sobre el impacto de los traslados largos en fútbol; en este módulo se modeló únicamente el choque fisiológico de altitud (`>= 1.800 msnm`), dejando la distancia de viaje general al nivel del mar como trabajo futuro.
* **Alta volatilidad intrínseca del fútbol chileno:** Episodios atípicos (Colo-Colo jugando promoción en 2021, Huachipato campeón y Cobresal subcampeón en 2023 —año más difícil para `M5` con `RPS = 0.2319`—, o descensos tras campañas internacionales) elevan estructuralmente el piso de incertidumbre ($\text{UNC}$).
* **Proxy de participación internacional y ausencia de Copa Chile:** La identificación vía Top 7 de la temporada previa omite clasificados por Copa Chile fuera de ese corte (p. ej., Magallanes 2023), y el panel no incluye partidos de Copa Chile como puente inter-divisional.

---

## 8. Estructura, Cómo Ejecutarlo y Licencias

### Estructura del módulo (`modulo_a_deportivo/`)
```text
modulo_a_deportivo/
├── LICENSE                             # Licencia MIT para el código fuente
├── README.md
├── data/
│   ├── partidos_features.csv           # Base histórica 2016–2025 (sin columna Transfermarkt en versión pública)
│   ├── cuotas_2025.csv                 # Cuotas reales de cierre BetExplorer 2025 (n = 480)
│   ├── benchmark_m5_2020_2024.rds      # Generado por Intento 7
│   ├── resultados_int8_2020_2024.rds   # Generado por Intento 8
│   ├── resultados_int8b_2020_2024.rds  # Generado por Intento 8b
│   ├── resultados_int9_2020_2024.rds   # Generado por Intento 9
│   └── examen_final_2025.rds           # Generado por Examen Final 2025
├── src/
│   ├── catalogs.py                     # Catálogo y normalización de nombres de clubes
│   └── fetch_odds_2025.py              # Extractor reproducible de cuotas de cierre 2025 (BetExplorer)
├── diagnostico_covid_glm.R             # GLM COVID + Intento 7 (Benchmark M5 + Calibración)
├── intento_08_dinamicos.R              # SGD-Poisson PRI 1, GAS-Poisson y GAS-Skellam
├── intento_08b_gas_ajustado.R          # GAS-Poisson con f1 estático y tasas A/B
├── intento_09_ratings_ensamble.R       # Pi-ratings, MOV-Elo + OLR y ensambles convexos
├── autopsia_m5_y_shocks.R              # Autopsia de errores, shocks y descomposición de varianza
├── examen_final_2025.R                 # Bóveda sellada 2025 (resultado oficial out-of-time)
└── benchmark_mercado_2025.R            # Contraste Pool 65/35 vs. mercado de cierre 2025 (Sección 2.1)
```

### Cómo ejecutarlo
* **Requisitos:** R ($\ge 4.1$) con `tidyverse` (o `readr` + `dplyr`) y `MASS`. *(Opcional: Python 3 solo si se desea volver a ejecutar `src/fetch_odds_2025.py` para regenerar las cuotas desde BetExplorer).*
* **Orden de ejecución:** Ajustar la ruta a `data/partidos_features.csv` y correr secuencialmente:
  1. `diagnostico_covid_glm.R` (genera `benchmark_m5_2020_2024.rds`, ~80 s).
  2. `intento_08_dinamicos.R` → `intento_08b_gas_ajustado.R` → `intento_09_ratings_ensamble.R` (~15–30 s cada uno).
  3. `autopsia_m5_y_shocks.R` (~3 s).
  4. `examen_final_2025.R` (reproduce íntegramente la tabla de la Sección 2, ~20 s).
  5. `benchmark_mercado_2025.R` (reproduce el contraste contra cuotas de cierre de la Sección 2.1, ~3 s; opcionalmente, ejecutar antes `python src/fetch_odds_2025.py` para regenerar `data/cuotas_2025.csv`).

### Fuente de datos, integridad y licencias
* **Código fuente:** Disponible bajo licencia **MIT** (ver archivo [`LICENSE`](./LICENSE)).
* **Resultados históricos (Wikipedia — CC BY-SA 4.0):** Los resultados de partidos (`2016–2025`) y sedes fueron extraídos de artículos de **Wikipedia** (contribuidores de Wikipedia) mediante el agente de código **Antigravity**. La redistribución de este dataset derivado se rige por **[Creative Commons Atribución-CompartirIgual 4.0 Internacional (CC BY-SA 4.0)](https://creativecommons.org/licenses/by-sa/4.0/)**. Dado el carácter colaborativo de Wikipedia, el archivo constituye una captura puntual (*snapshot*) y debe usarse con cautela ante la posibilidad —aunque baja— de erratas o ediciones vandálicas transitorias al momento de la extracción. Como verificación independiente, el cruce contra BetExplorer en la temporada 2025 (`n = 480`) arrojó `0` discrepancias de marcador.
* **Valoraciones de plantel (Transfermarkt — solo ablación Intento 4):** Tras bloqueos HTTP 403 en la extracción automática, las valoraciones de Transfermarkt (`2016–17` a `2026`) fueron transcritas manualmente club por club a Excel y posteriormente verificadas e integradas por Antigravity (`98.6 %` de cobertura histórica; `100.0 %` en la muestra de prueba de Primera B 2024). Al no formar parte del modelo final y por términos de uso del proveedor, esa columna no se redistribuye en la versión pública del dataset.
* **Cuotas de cierre 2025 (BetExplorer — solo benchmark Sección 2.1):** Extraídas mediante `src/fetch_odds_2025.py` exclusivamente con fines de evaluación académica y comparación fuera de muestra (no empleadas en el entrenamiento de ningún modelo).

### Transparencia en el uso de IA
* **Gemini 4 Neon (Google):** Piedra angular en el diseño econométrico, especificación matemática, análisis estadístico, auditoría de supuestos, programación en R y revisión sistemática de literatura 2010–2026 mediante **Deep Research**.
* **Antigravity (Agente de código):** Extracción automatizada (*web scraping*), verificación y estructuración del dataset base y de cuotas de cierre 2025.

---

## 9. Referencias Verificadas

1. Constantinou, A. C., & Fenton, N. E. (2012). Solving the Problem of Inadequate Scoring Rules for Assessing Probabilistic Football Forecast Models. *Journal of Quantitative Analysis in Sports*, 8(1), 1–14. https://doi.org/10.1515/1559-0410.1418
2. Constantinou, A. C., & Fenton, N. E. (2013). Determining the level of ability of football teams by dynamic ratings based on the relative discrepancies in scores between adversaries. *Journal of Quantitative Analysis in Sports*, 9(1), 37–50. https://doi.org/10.1515/jqas-2012-0036
3. Constantinou, A. C., & Fenton, N. E. (2013). Profiting from arbitrage and odds biases of the European football gambling market. *The Journal of Gambling Business and Economics*, 7(2), 41–70. https://doi.org/10.5750/jgbe.v7i2.630
4. Dixon, M. J., & Coles, S. G. (1997). Modelling Association Football Scores and Inefficiencies in the Football Betting Market. *Journal of the Royal Statistical Society Series C: Applied Statistics*, 46(2), 265–280. https://doi.org/10.1111/1467-9876.00065
5. Hubáček, O., Šourek, G., & Železný, F. (2022). Forty years of score-based soccer match outcome prediction: an experimental review. *IMA Journal of Management Mathematics*, 33(1), 1–18. https://doi.org/10.1093/imaman/dpab029
6. Hvattum, L. M., & Arntzen, H. (2010). Using ELO ratings for match result prediction in association football. *International Journal of Forecasting*, 26(3), 460–470. https://doi.org/10.1016/j.ijforecast.2009.10.002
7. Koopman, S. J., & Lit, R. (2015). A Dynamic Bivariate Poisson Model for Analysing and Forecasting Match Results in the English Premier League. *Journal of the Royal Statistical Society Series A: Statistics in Society*, 178(1), 167–186. https://doi.org/10.1111/rssa.12042
8. Koopman, S. J., & Lit, R. (2019). Forecasting football match results in national league competitions using score-driven time series models. *International Journal of Forecasting*, 35(2), 797–809. https://doi.org/10.1016/j.ijforecast.2018.10.011
9. Lasek, J., & Gagolewski, M. (2021). Interpretable sports team rating models based on the gradient descent algorithm. *International Journal of Forecasting*, 37(3), 1061–1071. https://doi.org/10.1016/j.ijforecast.2020.11.008
10. Ley, C., Van de Wiele, T., & Van Eetvelde, H. (2019). Ranking soccer teams on the basis of their current strength: A comparison of maximum likelihood approaches. *Statistical Modelling*, 19(1), 55–73. https://doi.org/10.1177/1471082X18817650
11. Wheatcroft, E. (2021). Evaluating probabilistic forecasts of football matches: the case against the ranked probability score. *Journal of Quantitative Analysis in Sports*, 17(4), 273–287. https://doi.org/10.1515/jqas-2019-0089
