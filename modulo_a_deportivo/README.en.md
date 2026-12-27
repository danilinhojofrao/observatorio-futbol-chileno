[Español](README.md) | **English**

# Chilean Football Observatory — Module A: Probabilistic Forecasting in High-Parity Leagues (2016–2025)

**Summary:** A probabilistic forecasting framework for Chile's top two tiers (Primera División / Primera A and Primera B) whose final specification relies exclusively on **historical match results and geographic altitude**, combining a regularized Poisson generative model (`M5`) with `MOV-Elo (+ altitude)` via an *a priori* `Linear Pool 65/35`. In the clean out-of-time evaluation on the sealed **2025 season (`n = 480`)**, the ensemble achieved **`RPS = 0.2206`** versus `0.2213` for `M5` (`ΔRPS = -0.0007`, 95% CI `[-0.0017, +0.0002]`, `p = 0.1822`), with suggestive evidence of improvement in Primera B (`p = 0.0465` in RPS; `p = 0.0100` in Log-Loss), landing **`+0.0076` RPS** behind the betting market closing consensus (`0.2130`; gap not statistically significant in Primera B at `+0.0047`, `p = 0.2268`). Conclusions are bounded by the single-season test sample and the absence of process metrics such as *Expected Goals*, shots, or injury/lineup data.

---

## 1. Official Production Architecture

The system adopts a dual architecture that separates goal-count modeling from ordinal 1X2 outcome forecasting:

* **Generative Engine (`M5` — expected goals, Over/Under, handicaps, and exact scores):**
  A regularized evolution of the Dixon & Coles (1997) framework without the $\rho$ parameter, based on two centered independent Poisson rates ($c_0$) with home advantage ($\gamma$), sum-to-zero attack ($\alpha_i$) and defense ($\beta_i$) strengths, Ridge $L_2$ penalization ($\lambda_{\text{reg}} = 5$), division-specific exponential time decay (`half-life = 365 days` in Primera A; `240 days` in Primera B), and an asymmetric altitude shock ($\phi$ for venues $\ge 1,800\text{ m}$ above sea level hosting visitors with a home base altitude $< 1,500\text{ m}$):

$$\log \lambda_{ij} = c_0 + \gamma + \alpha_i + \beta_j + \phi \cdot \mathbb{I}(\text{choque altura})$$

$$\log \mu_{ij} = c_0 + \alpha_j + \beta_i - \phi \cdot \mathbb{I}(\text{choque altura})$$

* **Official 1X2 Engine (`Linear Pool 65/35`):**
  A convex linear combination—with weights fixed *a priori* before evaluating 2025—of the 1X2 probabilities from `M5` and `MOV-Elo (+ altitude)` mapped via Ordered Logistic Regression (frozen with parameters estimated on `2016–2024`: $K_0 = 1.07$, $\delta = 1.500$, $H_0 = 49.6$, $\beta_{\text{alt}} = 122.1$):

$$\hat{P}_{1X2}^{\text{pool}} = 0.65\,\hat{P}_{1X2}^{\text{M5}} + 0.35\,\hat{P}_{1X2}^{\text{MOV-Elo}}$$

---

## 2. Final Out-of-Time Test — Sealed 2025 Vault (`n = 480`)

The **2025** season (`240` Primera A, `240` Primera B, and `32` altitude-shock matches) remained strictly sealed throughout feature selection, model-family ablation, and error autopsy (`2020–2024`). It was opened once with all models and baseline team altitudes frozen as of `2024-12-31`. **These are the only metrics completely free of selection bias.**

| Model (Frozen pre-2025) | Global RPS | Global LL | Global ECE | Primera A RPS | Primera B RPS | $\Delta\text{RPS}$ vs `M5` (Global) | $\Delta\text{RPS}$ vs `M5` (B) | DM $p$-value (B: RPS / LL) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `0. Baseline Poisson (no altitude)` | `0.2218` | `1.0525` | `0.0226` | `0.2187` | `0.2248` | `+0.0004` | `+0.0008` | `0.5534` / `0.5897` |
| `1. M5 Champion (Poisson L2 + Altitude)` | `0.2213` | `1.0515` | `0.0235` | **`0.2187`** | `0.2240` | `0.0000` | `0.0000` | — |
| `2. MOV-Elo (+ altitude) + OLR` | **`0.2204`** | **`1.0488`** | `0.0212` | `0.2200` | **`0.2208`** | `-0.0010` | `-0.0032` | `0.1296` / `0.0404` |
| `3. Linear Pool 50/50 (M5 + Elo)` | **`0.2204`** | **`1.0488`** | `0.0197` | `0.2189` | `0.2220` | `-0.0009` | `-0.0020` | `0.0598` / `0.0140` |
| **`4. Linear Pool 65/35 (Official 1X2)`** | `0.2206` | `1.0493` | `0.0174` | `0.2188` | `0.2225` | `-0.0007` | `-0.0015` | `0.0465` / `0.0100` |

### Rigorous Reading of the 2025 Results
* ***Ex ante* choice vs. observed performance of `Linear Pool 65/35`:** In global 2025 RPS and Log-Loss, standalone `MOV-Elo` and `Linear Pool 50/50` (`0.2204` / `1.0488`) slightly outperformed `65/35` (`0.2206` / `1.0493`). The methodological justification for retaining `65/35` is strictly *ex ante*: **its weights were locked before opening the 2025 vault**, tilting toward the model that consistently led during development (`M5`). As *ex post* observed outcomes in 2025—not selection criteria—`65/35` preserved `M5`'s accuracy in Primera A (`+0.0001`, `p = 0.9072`, versus `+0.0013` for standalone `MOV-Elo`) and posted the lowest point estimate for ECE (`0.0174`). However, because ECE over `n = 480` across 10 deciles (~48 matches per bin) carries high sampling variance and no confidence interval is reported, the differences among `0.0174`, `0.0197`, and `0.0212` likely fall within sampling noise and **do not establish superior calibration**.
* **Suggestive evidence in Primera B and partial mechanism:** In Primera B (`n = 240`), `65/35` recorded `ΔRPS = -0.0015` (95% CI `[-0.0028, -0.0002]`, `p = 0.0465`) and `ΔLL = -0.0058` (`p = 0.0100`). Given multiple models, two metrics, and three slices evaluated on a single 240-match season, this is reported cautiously as **suggestive evidence** (stronger in Log-Loss) rather than definitive proof. Furthermore, although Primera B 2025 saw a drop in goal volume (`2.34` observed vs. `2.50` expected by `M5`) and a rise in draws to `30.4%` (vs. `26.5%` projected), by the Section 4 identity (between $\Delta_D^2 / 4$ and $\Delta_D^2 / 2$), a `3.9` percentage-point draw gap accounts for a cost on the order of `0.0004–0.0008` RPS (depending on whether the shift is symmetric or one-sided)—only a fraction of the `-0.0015` (`65/35`) or `-0.0032` (`MOV-Elo`) gain. It remains a hypothesis that most of the B-tier gap stems from differences in relative team-strength ordering and `MOV-Elo`'s match-by-match update speed rather than draw-rate adjustment alone.
* **Altitude shock in 2025 (`n = 32`):** In matches played above `1,800 m` against low-altitude visitors, `M5` achieved `RPS = 0.2040` versus `0.2224` for `Baseline Poisson` (`-0.0184`, `p = 0.0819`) and `Log-Loss = 0.9994` vs. `1.0495` (`-0.0501`, `p = 0.0928`). Since it does not reach 5% significance and is concentrated in a small number of high-altitude home venues, the result is interpreted as **directionally consistent** with the development period.

### 2.1 Out-of-Time Benchmark Against the Betting Market (2025 Closing Odds, `n = 480`)

To benchmark the system against the real-world informational frontier, average market closing decimal odds (1X2) were collected from **BetExplorer** for all **480 matches of the 2025 season** (`240` Primera A and `240` Primera B; `100.0%` coverage, `0` missing values, and **`0` scoreline discrepancies** against the Wikipedia dataset). Mean overround reflects the structural liquidity gap between divisions: **`1.0752`** in Primera A (`1.0651–1.0824`) versus **`1.0938`** in Primera B (`1.0839–1.1027`; global `1.0845`).

Odds were converted to fair implied probabilities via **proportional normalization** and the **Power de-vigging method** (which adjusts for the favorite-longshot bias). Results against the frozen **`Linear Pool 65/35`** under Power de-vigging are:

| Segment (`n`) | Market (Power) RPS / LL | `Linear Pool 65/35` RPS / LL | $\Delta\text{RPS}$ (Pool $-$ Mkt) | 95% Clustered CI (RPS) | DM $p$-value (RPS / LL) | Optimal Market Weight ($w_{\text{mkt}}$) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Global (`480`)** | **`0.2130`** / **`1.0267`** | `0.2206` / `1.0493` | `+0.0076` | `[+0.0024, +0.0127]` | `0.0056` / `0.0050` | `1.000` (RPS) / `1.000` (LL) |
| **Primera A (`240`)** | **`0.2081`** / **`0.9811`** | `0.2188` / `1.0111` | `+0.0106` | `[+0.0035, +0.0176]` | `0.0070` / `0.0095` | `1.000` (RPS) / `1.000` (LL) |
| **Primera B (`240`)** | **`0.2178`** / **`1.0724`** | `0.2225` / `1.0876` | `+0.0047` | `[-0.0036, +0.0126]` | `0.2268` / `0.1741` | `0.957` (RPS) / `0.995` (LL) |

*(Note: under proportional normalization, the market records `RPS = 0.2134` / `LL = 1.0283` globally; `0.2093` / `0.9854` in Primera A; and `0.2176` / `1.0712` in Primera B).*

* **Bounded gap and liquidity gradient:** The closing market significantly outperforms the model globally (`+0.0076` RPS, `p = 0.0056`) and in Primera A (`+0.0106` RPS, `p = 0.0070`), where higher liquidity and media coverage price in information absent from historical scorelines (lineups, injuries, *xG*). In **Primera B**—a less liquid market with wider margins—the gap shrinks by more than half (`+0.0047` RPS, `p = 0.2268`; `+0.0153` LL, `p = 0.1741`) and is not statistically distinguishable from zero at `n = 240` (albeit with limited power to detect small differences). Correlations between `Pool 65/35` and market probabilities reach `0.692` for home win, `0.613` for draw, and `0.687` for away win.
* **Exploratory encompassing test:** Optimizing a convex combination $`w\,\hat{P}_{\text{mkt}} + (1 - w)\,\hat{P}_{\text{pool}}`$ on 2025 assigns virtually 100% weight to the market (`w_mkt = 1.000` globally and in Primera A; `0.957` RPS / `0.995` LL in Primera B with no visible gain at the fourth decimal). This is consistent with **informational efficiency of closing odds** with respect to historical results and altitude: the system's contribution is providing an open, transparent, and replicable probabilistic engine within `8` thousandths of RPS of the global market consensus without paid data.
* **Altitude-shock subsample (`n = 32`):** In matches played above `1,800 m` against low-altitude visitors, `Pool 65/35` posted `RPS = 0.2001` (`LL = 0.9885`) versus `0.2117` (`LL = 1.0226`) for the market (`ΔRPS = -0.0116`, `p = 0.4267`). Given the small sample size and lack of statistical significance, this does not constitute evidence that the market underprices altitude.

---

## 3. Methodological Protocol & Development vs. Test Split

* **Strict split of datasets:**
  * **Burn-in history (`2016–2019`):** Including the `450` matches from the `2016-17` split-season format, used to initialize team strengths; newly promoted or debuting teams start centered at `0` under $L_2$ regularization.
  * **Development and ablation set (`2020–2024`, `n = 2,496`):** Although evaluated in walk-forward mode (`match_date < cutoff_date`), `2020–2024` figures should be read as development metrics subject to mild selection optimism.
  * **Out-of-time test (`2025`, `n = 480`):** Sealed vault opened once after development concluded.
* **Origin of hyperparameters:**
  * **Fixed via development ablation (`M5`):** regularization $\lambda_{\text{reg}} = 5$, half-lives `365d` (Primera A) / `240d` (Primera B), and altitude thresholds `>= 1,800 m` / `< 1,500 m`.
  * **Estimated via annual expanding window strictly on past data:** hyperparameters for dynamic filters (`SGD-Poisson`, `GAS-Poisson`, `GAS-Skellam`), rating systems (`Pi-ratings`, `MOV-Elo`), Ordered Logit layers, post-hoc calibrators (`T`, `b_D`), and dynamic meta-weights (`w`).

---

## 4. Mathematical Framework & Validation Tests

* **Ranked Probability Score (RPS):** Strictly proper scoring rule for ordinal outcomes $Y \in \{H, D, A\}$ (Constantinou & Fenton, 2012):

$$\text{RPS}(p, a) = \frac{1}{2}\left[(p_H - a_H)^2 + ((p_H + p_D) - (a_H + a_D))^2\right]$$

  Its decomposition $\mathbb{E}[\text{RPS}] = \text{UNC} + \text{MCB} - \text{DSC}$ separates intrinsic uncertainty, miscalibration, and discrimination. Algebraically, a draw bias of magnitude $\Delta_D$ costs between $\Delta_D^2/4$ (if symmetric across home and away) and $\Delta_D^2/2$ (if one-sided)—on the order of `0.0004–0.0008` RPS for a 4 percentage-point error—explaining the low sensitivity of RPS to Dixon-Coles $\rho$ and draw inflation.

* **Log-Loss (Ignorance Score) & ECE:** Log-Loss complements RPS with higher discriminative power in medium samples as a strictly local scoring rule (Wheatcroft, 2021). **Expected Calibration Error (ECE)** across 10 deciles and logistic calibration slopes audit class-wise reliability ($H, D, A$).

* **Diebold-Mariano (DM) & Matchday-Clustered Bootstrap:** Match-by-match paired loss differentials ($`\Delta\text{RPS} = \text{RPS}_{\text{mod}} - \text{RPS}_{\text{ref}}`$, with `DM > 0` indicating improvement) are paired with 95% confidence intervals via **non-parametric block bootstrap clustered by season-division-matchday** (`B = 2,000`, `seed = 1897`), preserving contemporaneous correlation within matchdays.

* **Joint Wald + LRT & $\Delta\text{AIC}$:** For nested maximum-likelihood models (Poisson GLM and Ordered Logit), inclusion requires agreement across the **Likelihood Ratio Test** ($LR = 2(\ell_1 - \ell_0) \sim \chi^2_k$, robust to curvature asymmetries), the **Wald test** ($W = (\hat{\beta}/\text{SE})^2 \sim \chi^2_1$), and $\Delta\text{AIC} < -2$.

* **Pearson Dispersion ($\chi^2/\text{df}$) & Law of Total Variance:** Conditional equidispersion ($\chi^2/\text{df} \approx 1.0$) is checked alongside the variance decomposition of observed goals:

$$\text{Var}(G) = \underbrace{\mathbb{E}[\lambda]}_{\text{Irreducible Poisson noise}} + \underbrace{\text{Var}(\lambda)}_{\text{Explained signal}}$$

  A value near `1.0` indicates that **no residual overdispersion is detected**, though the test has bounded power to detect moderate omitted heterogeneity (at $n \approx 5,000$, the standard error of dispersion is `~0.024`).

* **Poisson GLM with `offset(log(rate_M5))` & Linear Opinion Pool:** The `offset` term freezes `M5` out-of-sample rates to audit residual biases without re-estimating club strengths. By the strict convexity of RPS (Jensen's inequality), combining models with partially orthogonal errors (`0.828` correlation between `M5` and `MOV-Elo`) tends to reduce variance without relying on meta-learners prone to the *forecast-combination puzzle*.

---

## 5. Development & Ablation Log (`2016–2024`)

As an empirical benchmark from peer-reviewed literature, European betting markets exhibit a structural gap between first and second tiers—for instance, `0.1921` in the English Premier League versus `0.2156` in the English Championship over seven seasons (Constantinou & Fenton, 2013, *JGBE*, Table 2)—while in the multi-league benchmark of Hubáček, Šourek & Železný (2022, Section 5), top score-based models converge around **`0.2101–0.2103`** RPS.

| Stage / Iteration | Hypothesis or Model Family Tested | Main Empirical Result (Development) | Decision |
| :--- | :--- | :--- | :--- |
| **Iterations 1–6** | Dixon-Coles baseline + ablation of $\rho$, Transfermarkt squad value (**98.6%** coverage `2016–2026`; **100.0%** on Primera B 2024 test `117/117`), artificial turf, rest/congestion, **derby unpredictability scale (`0–5`)**, and altitude | $\rho$, Transfermarkt, turf, rest, and derby scale (`0–5`) yield no OOS gain. **Altitude shock ($\ge 1,800\text{ m}$)** and `365d/240d` decay with $L_2 = 5$ establish **`M5`** | **`M5`** selected as development base model |
| **COVID Diagnostic (GLM)** | Structural break in home advantage and goal volume during pandemic (`2020–2021`, `n = 4,017`; `945` COVID vs. `3,072` with crowds) | **No evidence of structural break detected** (LRT home advantage `p = 0.2632`, goal volume `p = 0.5552`, $\Delta\text{AIC} > 0$). Global dispersion $\chi^2/\text{df} = 0.9505$ | Full `2020–2024` retained; Negative Binomial discarded |
| **Iteration 7 (Stage 1)** | Multi-season **`M5`** benchmark (`2020–2024`, `n = 2,496`) + Temperature ($T$) and Dirichlet ($T, b_D$) calibration on `2021–2024` (`n = 1,980`) | **`M5`**: `RPS = 0.2232`, `LL = 1.0683`, `ECE = 0.0143` (goals `2.61` vs. `2.62` in A; `2.46` vs. `2.49` in B). Post-hoc recalibration worsens RPS (`0.2240` vs. `0.2236`) and LL (`1.0665–1.0675` vs. `1.0655`) | **`M5`** set as official floor; post-hoc recalibration discarded |
| **Iterations 8 & 8b (Stage 2)** | Score-driven dynamic models: `SGD-Poisson (PRI 1)`, `GAS-Poisson` (Att/Def, $f_1=0$, static $f_1$, A/B rates), and `GAS-Skellam` | None beats `M5` globally (`0.2237–0.2252` vs. `0.2232`). Off-season shrinkage (`kappa_off`) converges to `~1.0`; more flexible variants (`8b`) collapse persistence (`b_def = 0.0002`) | Discarded; simultaneous $L_2$ estimation dominates under high parity |
| **Iteration 9 (Stage 3)** | `Pi-ratings` and `MOV-Elo` (+ Ordered Logit) with Wald+LRT altitude test + Linear/Log Pool ensemble with `M5` | Altitude significant at 1% in both families (`Pi`: `LR = 10.00, p = 0.0016`; `Elo`: `LR = 19.50, p < 0.0001`). Standalone ratings trail `M5` (`0.2243–0.2246`). **Linear Pool 50/50** ties RPS (`0.2232`) and lowers `ECE` to `0.0108`; dynamic meta-weight overfits (`0.2241`) | **`MOV-Elo (+ altitude)`** retained as second pillar for fixed ensemble |
| **`M5` Autopsy + Variance** | Matchday windows, newly promoted clubs, international hangover (Top-7 non-giants), and OOS variance decomposition (`n = 4,992` team-matches) | Errors concentrate in Matchdays 1–7 (`RPS = 0.2317` vs. `0.2204` in Matchdays 8–22). Promoted A: defensive bias ($\hat{\beta} = -0.0789$, `p = 0.0355`, exploratory). Cup hangover S2: `p = 0.0767` (NS). $\text{Var}(G) = 1.2696 \approx \mathbb{E}[\lambda] = 1.2691$, OOS disp. `0.9885`, Pseudo-$R^2 = 0.78\%$ | No residual overdispersion detected at available power; `M5` frozen for `2025` |

*Note on the `65/35` weight:* No grid search over weights was performed in development; only `50/50` and the expanding-window meta-weight (which assigned `61.7%–67.1%` to `M5` in the last two windows `2023–2024`) were inspected, motivating locking `65/35` *a priori* before opening 2025 (on `2020–2024` development, `65/35` scores `RPS = 0.2230` and `LL = 1.0677`).

---

## 6. Collaborative Rigor Audit (Human–AI Validation)

This module was built through continuous critical iteration between **Danilo Jofré** and **Gemini 4 Neon**, with cross-checked methodological controls:

* **Researcher controls and proposals (Danilo Jofré):**
  * Required formal GLM testing of the COVID structural-break assumption before excluding `2020–2021`, rescuing `945` matches and ruling out overdispersion (`0.9505`).
  * Required **Wald + LRT** validation of `altitude_shock` when migrating to `Pi-ratings` and `MOV-Elo`, confirming 1% significance in both families.
  * Challenged fixed off-season resets; freeing `kappa_off` let the data push it to `~1.0`.
  * Halted Iteration 7 upon spotting an `NA` coercion warning on `450` matches from `2016-17`, verifying that chronological filtering preserved training integrity.
  * Formulated Chilean domain hypotheses (derby scale `0–5`, newly promoted clubs, and international hangover in non-giant clubs) and proposed the asymmetric `65/35` weighting in favor of `M5`.
* **Technical counterweights and econometric corrections (Gemini 4 Neon):**
  * Conducted a systematic 2010–2026 literature review (**Deep Research**) to prioritize GAS, ordinal ratings, and convex pools over complex distributions with low OOS return.
  * Detected and fixed a silent `dplyr::summarise()` name-shadowing bug in Iteration 7 (`DM = 0.02` on the reference), ensuring exact inference across Iterations 8, 9, and 2025.
  * Corrected the algebraic formulation of `65/35` (from a nested mixture equivalent to `82.5/17.5` to the direct mixture `0.65 M5 + 0.35 MOV-Elo`).
  * Applied OOS variance decomposition to contextualize Pseudo-$`R^2`$ (`0.78%`) against Poisson noise while maintaining anti-*p-hacking* discipline before opening `2025`.

---

## 7. Structural Limitations

* **Data frontier (no *xG*, shots, or injury/lineup data):** Although no residual overdispersion is detected at available power (`0.9885`, $\text{SE} \approx 0.024$), this does not rule out moderate omitted variables; further meaningful RPS gains likely require offensive/defensive process metrics (shots on target, *xG*, dangerous possessions) and lineup/injury data, which are difficult to collect reliably and freely across both Chilean tiers.
* **General travel distance not modeled:** The literature reports **mixed evidence** on the impact of long-distance travel in football; this module modeled only the physiological altitude shock (`>= 1,800 m`), leaving sea-level travel distance as future work.
* **High intrinsic volatility of Chilean football:** Atypical episodes (Colo-Colo in the 2021 relegation playoff, Huachipato winning the title and Cobresal finishing runner-up in 2023—the hardest year for `M5` at `RPS = 0.2319`—or relegations following international campaigns) structurally raise the uncertainty floor ($\text{UNC}$).
* **International-participation proxy and absence of Copa Chile:** Identifying international contenders via the previous season's Top 7 omits Copa Chile qualifiers outside that cutoff (e.g., Magallanes 2023), and the panel excludes Copa Chile matches as an inter-divisional bridge.

---

## 8. Structure, How to Run & Licenses

### Module Structure (`modulo_a_deportivo/`)
```text
modulo_a_deportivo/
├── LICENSE                             # MIT License for source code
├── README.md                           # Spanish documentation
├── README.en.md                        # English documentation
├── data/
│   ├── partidos_features.csv           # Historical dataset 2016–2025 (Transfermarkt column omitted in public version)
│   ├── cuotas_2025.csv                 # Real 2025 closing odds from BetExplorer (n = 480)
│   ├── benchmark_m5_2020_2024.rds      # Generated by Iteration 7
│   ├── resultados_int8_2020_2024.rds   # Generated by Iteration 8
│   ├── resultados_int8b_2020_2024.rds  # Generated by Iteration 8b
│   ├── resultados_int9_2020_2024.rds   # Generated by Iteration 9
│   └── examen_final_2025.rds           # Generated by Final 2025 Test
├── src/
│   ├── catalogs.py                     # Club-name catalog and normalization
│   └── fetch_odds_2025.py              # Reproducible 2025 closing-odds extractor (BetExplorer)
├── diagnostico_covid_glm.R             # COVID GLM + Iteration 7 (M5 Benchmark + Calibration)
├── intento_08_dinamicos.R              # SGD-Poisson PRI 1, GAS-Poisson, and GAS-Skellam
├── intento_08b_gas_ajustado.R          # GAS-Poisson with static f1 and A/B rates
├── intento_09_ratings_ensamble.R       # Pi-ratings, MOV-Elo + OLR, and convex ensembles
├── autopsia_m5_y_shocks.R              # Error autopsy, shocks, and variance decomposition
├── examen_final_2025.R                 # Sealed 2025 vault (official out-of-time test)
└── benchmark_mercado_2025.R            # Pool 65/35 vs. 2025 closing market benchmark (Section 2.1)
```

### How to Run
* **Requirements:** R ($\ge 4.1$) with `tidyverse` (or `readr` + `dplyr`) and `MASS`. *(Optional: Python 3 only if you wish to re-run `src/fetch_odds_2025.py` to regenerate the odds from BetExplorer).*
* **Execution order:** Point the script path to `data/partidos_features.csv` and run sequentially:
  1. `diagnostico_covid_glm.R` (generates `benchmark_m5_2020_2024.rds`, ~80 s).
  2. `intento_08_dinamicos.R` → `intento_08b_gas_ajustado.R` → `intento_09_ratings_ensamble.R` (~15–30 s each).
  3. `autopsia_m5_y_shocks.R` (~3 s).
  4. `examen_final_2025.R` (fully reproduces the Section 2 table, ~20 s).
  5. `benchmark_mercado_2025.R` (reproduces the closing-odds benchmark in Section 2.1, ~3 s; optionally run `python src/fetch_odds_2025.py` beforehand to regenerate `data/cuotas_2025.csv`).

### Data Sources, Integrity & Licenses
* **Source code:** Available under the **MIT** license (see [`LICENSE`](./LICENSE)).
* **Historical results (Wikipedia — CC BY-SA 4.0):** Match results (`2016–2025`) and venues were extracted from **Wikipedia** articles (Wikipedia contributors) using the coding agent **Antigravity**. Redistribution of this derived dataset is governed by **[Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)](https://creativecommons.org/licenses/by-sa/4.0/)**. Given Wikipedia's collaborative nature, the file represents a point-in-time *snapshot* and should be used with caution due to the possibility—albeit low—of typos or transient vandalism at the time of extraction. As an independent check, cross-referencing against BetExplorer for the 2025 season (`n = 480`) yielded `0` scoreline discrepancies.
* **Squad valuations (Transfermarkt — Iteration 4 ablation only):** Following HTTP 403 blocks on automated scraping, Transfermarkt squad valuations (`2016–17` to `2026`) were manually transcribed club by club into Excel and subsequently verified and integrated by Antigravity (`98.6%` historical coverage; `100.0%` on the Primera B 2024 test sample). Since they are not part of the final model and due to the provider's terms of use, this column is not redistributed in the public dataset.
* **2025 closing odds (BetExplorer — Section 2.1 benchmark only):** Extracted via `src/fetch_odds_2025.py` exclusively for academic evaluation and out-of-sample benchmarking (not used to train any model).

### AI Transparency
* **Gemini 4 Neon (Google):** Core collaborator in econometric design, mathematical specification, statistical analysis, assumption auditing, R programming, and systematic 2010–2026 literature review via **Deep Research**.
* **Antigravity (Coding Agent):** Automated web scraping, verification, and structuring of the base dataset and 2025 closing odds.

---

## 9. Verified References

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
