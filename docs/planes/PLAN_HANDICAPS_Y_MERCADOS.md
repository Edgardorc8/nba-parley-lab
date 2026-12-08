
# Plan de Implementación: Hándicaps (Spread) y Mercados Faltantes — NBA Parley Lab

> **Proyecto:** `nba-parley-lab` (`NBA_PARLEY_LAB_V1`)  
> **Fecha:** 2026-12-08  
> **Estado actual del motor:** `nba_v2_drtg` (commit `e75873a`)

---

## 1. Diagnóstico del Estado Actual

Hoy `nba-parley-lab` evalúa y liquida automáticamente **3 familias de mercados**:

| Mercado actual | Módulo | Estado | Limitación principal |
| :--- | :--- | :--- | :--- |
| **Ganador (P+) / Moneyline** | `motor.evaluar_lado` | Activo + liquidación ESPN | Cuando un favorito es muy claro, la cuota cae por debajo de `1.15`; cuando el duelo es parejo, no llega al `>= 65%`. |
| **Totales Alternativos (Over / Under ±7.5)** | `motor.evaluar_total` | Activo + doble escenario + liquidación ESPN | Solo cubre totales del partido completo. |
| **Player Props (5 categorías)** | `motor.sugerir_props` | Activo (PTS, REB, AST, R+A, PRA) + liquidación Boxscore | Solo genera **OVER**; no incluye triples (`3PM`), `UNDER`, `P+R`, `P+A` ni Doble-Doble. |

### Lo que ya existe en el código y facilita Hándicaps de inmediato
- `fuentes.py` **ya descarga** `spread_home` y `spread_open` desde ESPN (`scoreboard` y `pickcenter`) y los guarda en `odds_snapshots`.
- `motor.py` **ya proyecta** `proy["margen"]` (`cal_h - cal_a`, incorporando HCA `+2.5`, B2B `-2.0/-3.0` y bajas OUT por BPM/minutos) y define `SIGMA_MARGEN = 12.5`.
- `main.py` **ya calcula** la discrepancia `disc_m = proy["margen"] - (-spread)` y alertas **Steam** de spread (`>= 1.5 pts`).

---

## 2. Diseño Técnico del Mercado de Hándicaps (Spread)

### 2.1 Por qué necesitamos DOS modalidades de Hándicap
1. **Hándicap Estándar (Spread de mercado, ej. `-5.5` / `+5.5`):**
   - Cuota típica `~1.87–1.95` (probabilidad implícita `~51–53%`).
   - Sirve para **apuestas simples de valor (+EV)** cuando el modelo detecta una ventaja real frente a la línea, pero **casi nunca supera el umbral `>= 65%`** exigido para el parley conservador.
2. **Hándicap Alternativo con Colchón (Alt Spread, ej. colchón `+4.5` a `+7.5` pts):**
   - Funciona con la misma filosofía que el **Total Alternativo (`COLCHON = 7.5`)**:
     - **Favorito protegido (hándicap negativo reducido):** si el mercado da Local `-7.5`, evaluar Local `-2.5` o `-1.5` (colchón `+5.0` a `+6.0` pts).
     - **Underdog / Perro ampliado (hándicap positivo reforzado):** si el mercado da Visita `+4.5`, evaluar Visita `+9.5` o `+11.5`.
   - Ubica la probabilidad real en `65%–82%` y la cuota en el rango objetivo `1.15–1.55` (`ODDS_MIN`–`ODDS_MAX`), **encajando directo en la Regla 65% de parleys**.

---

### 2.2 Modelo Matemático de Probabilidades para Hándicap

Sea:
- $\mu_1 = \text{proy["margen"]} = \text{cal}_h - \text{cal}_a$ (escenario principal 65/35 + HCA + B2B + bajas OUT).
- $\mu_2 = (\text{l5}_h - \text{l5}_a) + \text{HCA}/2$ (escenario reciente L5, para aplicar **doble escenario conservador** igual que en totales).
- $\sigma_m$: desviación estándar del margen final, ajustada dinámicamente por ritmo (*pace*):

$$\sigma_m = \text{clip}\!\left(12.5 + (\text{pace} - \text{pace}_{\text{liga}}) \times 0.18,\; 11.2,\; 13.8\right)$$

#### A. Líneas de medio punto (sin empate / Push, ej. `-3.5`, `+8.5`)
- **Hándicap Local $h_L$** (gana si $\text{margen\_real} + h_L > 0$):
  $$z = \frac{\mu + h_L}{\sigma_m}, \qquad P(\text{Local cubre } h_L) = \Phi(z)$$
- **Hándicap Visita $h_V$** (gana si $-\text{margen\_real} + h_V > 0$):
  $$z = \frac{h_V - \mu}{\sigma_m}, \qquad P(\text{Visita cubre } h_V) = \Phi(z)$$

#### B. Líneas enteras (con Push, ej. `-4.0`, `+6.0`)
Aplicar corrección de continuidad (`±0.5`):
- $P(\text{Win}) = 1 - \Phi\!\left(\frac{-h_L + 0.5 - \mu}{\sigma_m}\right)$
- $P(\text{Push}) = \Phi\!\left(\frac{-h_L + 0.5 - \mu}{\sigma_m}\right) - \Phi\!\left(\frac{-h_L - 0.5 - \mu}{\sigma_m}\right)$
- $P(\text{Loss}) = 1 - P(\text{Win}) - P(\text{Push})$
- **Probabilidad efectiva sin Push:** $P_{\text{no-push}} = \frac{P(\text{Win})}{P(\text{Win}) + P(\text{Loss})}$
- **Valor Esperado (EV):** $\text{EV} = P(\text{Win}) \cdot (\text{cuota} - 1) - P(\text{Loss})$

#### C. Doble Escenario Conservador y Ajuste Situacional (`±3%`)
- Calcular $p_1$ (con $\mu_1$) y $p_2$ (con $\mu_2$), y tomar $p_{\text{real}} = \min(p_1, p_2) + \text{adj}_{\text{sit}}$.
- **Ajustes situacionales sugeridos para hándicap (tope `±0.03`):**
  - `+0.01` si el rival viene en **Back-to-Back** o **3-en-4 noches** (`t34`).
  - `-0.01` si se apuesta a un favorito con línea muy alta (`<= -11.5`) por riesgo de **garbage time / banca en 4Q** (remonte de suplentes rivales que arruina el spread).
  - `+0.01` si se apuesta a un **underdog positivo** en partido de pace lento (menos posesiones = menor margen esperado).

#### D. Escalera de Hándicaps (Tabla de Probabilidades y Cuota Justa)
Para cada partido, generar automáticamente una escalera alrededor del `spread_home` de mercado (ej. desplazamientos `0`, `+2.5`, `+4.5`, `+6.5`, `+8.5` pts):
- Mostrar para cada escalón: **Línea**, **Prob. Real (%)**, **Cuota Justa** (`1 / p`), **Cuota Mínima con +3% Edge** (`1 / (p - 0.03)`), y si **cumple Regla ≥ 65%**.
- Esto te permite abrir TriunfoBet/casa de apuestas, mirar qué cuota ofrecen para ese hándicap alternativo y validar en segundos si tiene valor positivo.

---

### 2.3 Reglas de Riesgo y Correlación para Hándicaps
1. **Discrepancia modelo vs mercado:** mantener bloqueo si `|proy["margen"] - (-spread)| > 5.0` pts (evita apostar a ciegas cuando el mercado sabe de una lesión o descanso que aún no impactó BBRef).
2. **Cuarentena GTD:** bloquear automáticamente si hay jugador GTD clave (`mpg >= 24` o titular).
3. **Anti-correlación en parleys:**
   - **Prohibido** meter en el mismo parley `Ganador (P+)` y `Hándicap` del mismo partido (son el mismo riesgo).
   - **Alerta** si se combina `Hándicap Favorito amplio` + `Over Puntos de estrella` (si hay paliza, la estrella descansa el 4Q).
4. **De-vig y CLV de Spread:**
   - Extraer `spread_home_odds` y `spread_away_odds` de ESPN para calcular `devig_spread` (`prob_novig` y `vig`).
   - Medir **CLV de spread** comparando la línea tomada contra el cierre en `odds_snapshots`.

---

### 2.4 Plan de Cambios por Archivo (Hoja de Ruta)

| Fase | Archivo(s) | Cambios concretos |
| :--- | :--- | :--- |
| **Fase 1: Datos y Cuotas** | `fuentes.py`, `main.py` | 1) En `partidos()` y `cuotas_resumen()`, capturar `spread_home_odds` y `spread_away_odds` desde `pointSpread`.<br>2) Ampliar `CAMPOS` del CSV `triunfobet_AAAAMMDD.csv` con `hcap_local_linea`, `hcap_local_cuota`, `hcap_visita_linea`, `hcap_visita_cuota`. |
| **Fase 2: Motor Cuantitativo** | `motor.py` | 1) Agregar `sigma_margen_dinamica()`, `devig_spread()`, `ajuste_situacional_handicap()`.<br>2) Implementar `evaluar_handicap(lado, spread_mercado, proy, ...)` (soporta estándar y alternativo con `COLCHON_HCAP = 5.5` y corrección de push).<br>3) Implementar `escalera_handicaps(g, proy, ...)` para devolver la tabla completa de líneas y cuotas justas. |
| **Fase 3: Persistencia y Liquidación** | `historial.py` | 1) Registrar picks con `mercado` en `("Hándicap Estándar", "Hándicap Alt. Local", "Hándicap Alt. Visita")`.<br>2) En `verificar_resultados()`, liquidar automáticamente usando `(sh - sa) + linea_alt` (local) o `(sa - sh) + linea_alt` (visita), diferenciando `GANADA`, `PERDIDA` y `PUSH`.<br>3) Guardar `spread_home_odds` y `spread_away_odds` en `odds_snapshots` (migración `ALTER TABLE` segura). |
| **Fase 4: API, UI y Excel** | `server.py`, `static/index.html`, `excel.py` | 1) Incluir hándicaps y la escalera en `/api/jornada`.<br>2) Mostrar pestaña/bloque de **Hándicaps + Escalera** en la tarjeta de cada partido e integrarlo al generador de parley `>= 65%` con validación anti-correlación.<br>3) Agregar columnas de Hándicap al Excel diario y desglose por mercado en `/api/historial`. |
| **Fase 5: Tests y Calibración** | `tests/test_handicaps_nba.py` | Pruebas unitarias de `evaluar_handicap`, líneas enteras (push), escalera, liquidación automática en SQLite y regla anti-correlación. |

---

## 3. ¿Qué Otras Apuestas / Mercados Faltan en NBA Parley Lab?

Ordenados por **prioridad (impacto real + facilidad con los datos gratuitos que ya tenemos de ESPN y Basketball-Reference)**:

### Prioridad Alta (datos ya disponibles en el proyecto)
1. **Totales por Equipo (*Team Totals* — Over/Under de Local o Visita)**
   - **Por qué vale la pena:** El motor **ya calcula** `cal_h`, `cal_a`, `l5_h` y `l5_a` por separado. Muchas veces un equipo tiene gran ventaja ofensiva o defensiva individual aunque el total combinado del partido sea incierto.
   - **Modelo:** Normal con $\sigma_{\text{equipo}} \approx 11.2$ (ajustada por pace) y colchón alternativo `±4.5` pts para buscar `>= 65%`.
   - **Liquidación:** directa con `sh` (local) o `sa` (visita) desde ESPN scoreboard.

2. **Player Props — Lado UNDER**
   - **Por qué vale la pena:** Hoy `sugerir_props()` solo genera `OVER`. Sin embargo, en partidos con **pace lento**, **defensa élite rival (DRtg bajo)**, **Back-to-Back** o **spread `>= 11.5` (riesgo de banca en 4Q)**, los **UNDER** de puntos/PRA suelen tener mejor valor y menos sobreprecio del público.
   - **Liquidación:** ya soportada por `_boxscore_stats()` (solo añadir lógica `< linea_alt`).

3. **Player Props — Triples Anotados (`3PM`) y Combinados (`P+R`, `P+A`)**
   - **Por qué vale la pena:** Basketball-Reference ya provee `fg3_per_g` y `opp_3p`, y el boxscore de ESPN trae `3PT`.
   - **Modelo:** Para `3PM` usar **distribución Poisson / Binomial Negativa** (no Normal, porque es conteo discreto pequeño: 1, 2, 3, 4 triples). Para `P+R` y `P+A` usar Normal calibrada igual que `R+A` y `PRA`.

### Prioridad Media (requiere ampliar extracción de ESPN `summary`)
4. **Mercados de 1ra Mitad (`1H`) y 1er Cuarto (`1Q`): Ganador, Hándicap y Total**
   - **Por qué vale la pena:** Elimina el factor *garbage time* del 4Q y las faltas intencionales al final del partido. Muy útil cuando un equipo arranca fuerte con titulares pero tiene mala banca.
   - **Datos necesarios:** ESPN `summary` ya incluye `linescores` por cuarto (ya lo usas en `ultimos5()` para prórrogas); solo falta acumular promedios L5 de `1Q` y `1H`.

5. **Doble-Doble (Sí/No) y Props Defensivos (`STL`, `BLK`, `STL+BLK`)**
   - **Por qué vale la pena:** En pivots y bases élite (`RPG >= 9.5` o `APG >= 8.5`), el Doble-Doble suele cotizarse en el rango `1.25–1.60` y encaja bien en parleys.
   - **Modelo:** Probabilidad conjunta aproximada de superar `>= 10` en dos categorías (PTS + REB o PTS + AST) usando distribución Normal bivariada o producto ajustado por correlación positiva.

### Prioridad Baja / Opcional (alto vig o mayor varianza)
6. **Margen de Victoria por Bandas (1–5, 6–10, 11–15, 16+)**
   - Derivable gratis de `N(margen, sigma_margen)`, pero las casas cobran vig muy alto (`10%–15%`) y rara vez superan `65%`.
7. **Prórroga (Sí/No) y Carrera a X Puntos (Race to 20 / 50)**
   - Alta varianza y vig elevado; no recomendados para estrategia conservadora de parleys.
8. **Constructor de SGP (*Same Game Parlay*) con Correlación Explícita**
   - Permitir combinar mercados del mismo partido (ej. `Favorito Hándicap Alt.` + `Over Puntos de estrella`, o `Under Total` + `Underdog Hándicap +`) calculando la probabilidad conjunta **correlacionada** (no simplemente $p_1 \times p_2$).

---

## 4. Roadmap Recomendado

1. **Bloque A (Inmediato):** Implementar **Hándicaps (Estándar + Alternativo + Escalera de probabilidades)** en `nba-parley-lab` con liquidación automática y filtro anti-correlación.
2. **Bloque B:** Añadir **Team Totals (Totales por Equipo)** aprovechando `cal_h` y `cal_a` que ya existen.
3. **Bloque C:** Ampliar **Player Props** con **UNDER**, **Triples (`3PM` con Poisson)** y **`P+R` / `P+A`**.
4. **Bloque D:** Incorporar **1ra Mitad (`1H`) / 1er Cuarto (`1Q`)** usando los `linescores` de ESPN y el módulo de correlación para parleys.
