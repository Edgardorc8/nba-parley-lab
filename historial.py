"""Historial y Backtesting automático en SQLite (Partidos + Player Props verificados vía Boxscore ESPN)."""
import datetime as dt
import math
import re
import shutil
import sqlite3
from pathlib import Path

import fuentes as F
import motor as M
from infrastructure.db_guard import (
    DB_CANONICA,
    verificar_aislamiento_entorno,
    verificar_identidad_bd,
)

verificar_aislamiento_entorno()
DB = DB_CANONICA
BACKUPS = Path(__file__).parent / "backups"
MODEL_VERSION = "nba_v3_handicaps_mercados"
verificar_identidad_bd(DB)


def _backup_diario(fecha):
    """Copia de seguridad automática diaria de historial.db (mantiene últimos 14 días)."""
    if not DB.exists():
        return
    BACKUPS.mkdir(exist_ok=True)
    dst = BACKUPS / f"historial_{fecha:%Y%m%d}.db"
    if not dst.exists():
        shutil.copy2(DB, dst)
        viejos = sorted(BACKUPS.glob("historial_*.db"))[:-14]
        for v in viejos:
            v.unlink(missing_ok=True)


def _conn():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS picks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha TEXT, game_id TEXT, partido TEXT, hora TEXT,
        mercado TEXT, seleccion TEXT, cuota REAL, prob_real REAL,
        linea_alt REAL, home_nombre TEXT, away_nombre TEXT,
        estado TEXT, resultado TEXT DEFAULT 'PENDIENTE', marcador TEXT DEFAULT '',
        model_version TEXT DEFAULT 'v1',
        UNIQUE(fecha, game_id, mercado)
    )""")
    # Migración segura si la tabla ya existía sin model_version
    cols = {r[1] for r in c.execute("PRAGMA table_info(picks)").fetchall()}
    if "model_version" not in cols:
        c.execute("ALTER TABLE picks ADD COLUMN model_version TEXT DEFAULT 'v1'")
    c.execute("""CREATE TABLE IF NOT EXISTS odds_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha TEXT, game_id TEXT, partido TEXT, captured_at TEXT,
        ml_home REAL, ml_away REAL, total_line REAL, spread_home REAL,
        spread_home_odds REAL, spread_away_odds REAL
    )""")
    o_cols = {r[1] for r in c.execute("PRAGMA table_info(odds_snapshots)").fetchall()}
    for col_def in (("spread_home_odds", "REAL"), ("spread_away_odds", "REAL")):
        if col_def[0] not in o_cols:
            c.execute(f"ALTER TABLE odds_snapshots ADD COLUMN {col_def[0]} {col_def[1]}")
    c.execute("""CREATE TABLE IF NOT EXISTS boletos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha TEXT, autor TEXT, tipo TEXT, stake REAL DEFAULT 1.0,
        cuota_total REAL DEFAULT 1.0, nota TEXT DEFAULT '',
        estado TEXT DEFAULT 'PENDIENTE',
        created_at TEXT DEFAULT (datetime('now'))
    )""")
    b_cols = {r[1] for r in c.execute("PRAGMA table_info(boletos)").fetchall()}
    for col_def in (
        ("autor", "TEXT DEFAULT 'Usuario'"),
        ("tipo", "TEXT DEFAULT 'Parley'"),
        ("stake", "REAL DEFAULT 1.0"),
        ("cuota_total", "REAL DEFAULT 1.0"),
        ("nota", "TEXT DEFAULT ''"),
        ("estado", "TEXT DEFAULT 'PENDIENTE'"),
    ):
        if col_def[0] not in b_cols:
            c.execute(f"ALTER TABLE boletos ADD COLUMN {col_def[0]} {col_def[1]}")
    c.execute("""CREATE TABLE IF NOT EXISTS boletos_patas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        boleto_id INTEGER, partido TEXT, seleccion TEXT,
        cuota REAL DEFAULT 1.0, resultado TEXT DEFAULT 'PENDIENTE',
        FOREIGN KEY(boleto_id) REFERENCES boletos(id) ON DELETE CASCADE
    )""")
    bp_cols = {r[1] for r in c.execute("PRAGMA table_info(boletos_patas)").fetchall()}
    for col_def in (
        ("partido", "TEXT DEFAULT 'NBA'"),
        ("seleccion", "TEXT DEFAULT ''"),
        ("cuota", "REAL DEFAULT 1.0"),
        ("resultado", "TEXT DEFAULT 'PENDIENTE'"),
    ):
        if col_def[0] not in bp_cols:
            c.execute(f"ALTER TABLE boletos_patas ADD COLUMN {col_def[0]} {col_def[1]}")
    c.execute("CREATE INDEX IF NOT EXISTS idx_picks_fecha ON picks(fecha)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_odds_game ON odds_snapshots(game_id)")
    return c


def recuperar_odds_snapshot(fecha, game_id, partido=None):
    """Recupera cuotas pre-partido desde odds_snapshots o picks en SQLite."""
    with _conn() as c:
        r = c.execute(
            """SELECT total_line, spread_home, spread_home_odds, spread_away_odds, ml_home, ml_away
               FROM odds_snapshots
               WHERE (game_id=? OR (fecha=? AND partido=?)) AND total_line IS NOT NULL
               ORDER BY id DESC LIMIT 1""",
            (str(game_id), str(fecha), str(partido or "")),
        ).fetchone()
        if r and r["total_line"] is not None:
            return dict(
                total=float(r["total_line"]),
                total_open=float(r["total_line"]),
                spread_home=float(r["spread_home"]) if r["spread_home"] is not None else 0.0,
                spread_open=float(r["spread_home"]) if r["spread_home"] is not None else 0.0,
                spread_home_odds=float(r["spread_home_odds"]) if r["spread_home_odds"] is not None else None,
                spread_away_odds=float(r["spread_away_odds"]) if r["spread_away_odds"] is not None else None,
                ml_home=float(r["ml_home"]) if r["ml_home"] is not None else None,
                ml_away=float(r["ml_away"]) if r["ml_away"] is not None else None,
                ml_home_open=float(r["ml_home"]) if r["ml_home"] is not None else None,
            )
        rows = c.execute(
            """SELECT mercado, cuota, linea_alt FROM picks
               WHERE game_id=? OR (fecha=? AND partido=?)""",
            (str(game_id), str(fecha), str(partido or "")),
        ).fetchall()
        if rows:
            tot_val = None
            ml_h = None
            for pr in rows:
                if "UNDER" in (pr["mercado"] or "") and pr["linea_alt"]:
                    tot_val = round(float(pr["linea_alt"]) - M.COLCHON, 1)
                elif "OVER" in (pr["mercado"] or "") and pr["linea_alt"] and tot_val is None:
                    tot_val = round(float(pr["linea_alt"]) + M.COLCHON, 1)
                elif pr["mercado"] == "Ganador (P+)" and pr["cuota"]:
                    ml_h = float(pr["cuota"])
            if tot_val is not None:
                return dict(
                    total=tot_val,
                    total_open=tot_val,
                    spread_home=0.0,
                    spread_open=0.0,
                    ml_home=ml_h,
                    ml_away=None,
                    ml_home_open=ml_h,
                )
    return {}


def _linea_de(texto):
    m = re.search(r"(\d+(?:\.\d+)?)", str(texto or ""))
    return float(m.group(1)) if m else None


def registrar_jornada(fecha, partidos):
    """Guarda automáticamente todas las selecciones elegibles del día (Partidos + Player Props) y snapshot de cuotas."""
    _backup_diario(fecha)
    ahora = dt.datetime.now(F.VET).isoformat(timespec="seconds")
    with _conn() as c:
        for a in partidos:
            g = a["g"]
            dk = g.get("dk") or {}
            if dk.get("total") is not None:
                c.execute("""INSERT INTO odds_snapshots
                    (fecha, game_id, partido, captured_at, ml_home, ml_away, total_line, spread_home,
                     spread_home_odds, spread_away_odds)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (str(fecha), g["id"], g["partido"], ahora, dk.get("ml_home"), dk.get("ml_away"),
                     dk.get("total"), dk.get("spread_home"),
                     dk.get("spread_home_odds"), dk.get("spread_away_odds")))
            for s in a["sel"]:
                if M.bloqueado(s["estado"]):
                    continue
                c.execute("""INSERT INTO picks
                    (fecha, game_id, partido, hora, mercado, seleccion, cuota, prob_real,
                     linea_alt, home_nombre, away_nombre, estado, model_version)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(fecha, game_id, mercado) DO UPDATE SET
                      seleccion=excluded.seleccion, cuota=excluded.cuota,
                      prob_real=excluded.prob_real, linea_alt=excluded.linea_alt,
                      estado=excluded.estado, model_version=excluded.model_version
                    WHERE resultado='PENDIENTE'""",
                    (str(fecha), g["id"], g["partido"], g["hora"], s["tipo"], s["seleccion"],
                     s["cuota"], s["prob"], s.get("linea_alt"), g["home"]["nombre"],
                     g["away"]["nombre"], s["estado"], MODEL_VERSION))

            # Guardar también los Player Props sugeridos (Puntos, Rebotes, Asistencias, R+A, PRA)
            for p in a.get("props", []):
                if p.get("cuarentena"):
                    continue
                mercado = f"Prop {p['cat']} · {p['jugador']}"
                seleccion = f"{p['jugador']} — {p['prop']}"
                linea = _linea_de(p["prop"])
                c.execute("""INSERT INTO picks
                    (fecha, game_id, partido, hora, mercado, seleccion, cuota, prob_real,
                     linea_alt, home_nombre, away_nombre, estado, model_version)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(fecha, game_id, mercado) DO UPDATE SET
                      seleccion=excluded.seleccion, cuota=excluded.cuota,
                      prob_real=excluded.prob_real, linea_alt=excluded.linea_alt,
                      model_version=excluded.model_version
                    WHERE resultado='PENDIENTE'""",
                    (str(fecha), g["id"], g["partido"], g["hora"], mercado, seleccion,
                     p["cuota"], p["prob"], linea, g["home"]["nombre"],
                     g["away"]["nombre"], "LUZ VERDE", MODEL_VERSION))


def _boxscore_stats(game_id):
    """Descarga el boxscore de ESPN y devuelve {norm(nombre): {PTS, REB, AST}}."""
    try:
        sm = F.http(f"{F.ESPN}/summary?event={game_id}", ttl=86400 * 30)
    except Exception:
        return {}
    stats = {}
    for team_blk in sm.get("boxscore", {}).get("players", []):
        for cat in team_blk.get("statistics", []):
            hdrs = [k.upper() for k in (cat.get("labels") or cat.get("names") or cat.get("keys") or [])]
            if not hdrs:
                continue
            def _idx(*cands):
                for c_name in cands:
                    if c_name in hdrs:
                        return hdrs.index(c_name)
                return None
            i_pts = _idx("PTS", "POINTS")
            i_reb = _idx("REB", "REBOUNDS")
            i_ast = _idx("AST", "ASSISTS")
            i_3pt = _idx("3PT", "3PM", "FG3M")
            for ath in cat.get("athletes", []):
                nom = ath.get("athlete", {}).get("displayName", "")
                vals = ath.get("stats", [])
                if not nom or not vals:
                    continue
                def _v(idx):
                    if idx is None or idx >= len(vals):
                        return 0
                    raw = str(vals[idx]).strip()
                    if "-" in raw:
                        raw = raw.split("-", 1)[0]
                    try:
                        return int(float(raw))
                    except ValueError:
                        return 0
                stats[F.norm(nom)] = dict(PTS=_v(i_pts), REB=_v(i_reb), AST=_v(i_ast), FG3M=_v(i_3pt))
    return stats


def _linescores_resumen(game_id):
    """Fallback para obtener parciales por cuarto desde ESPN summary."""
    try:
        sm = F.http(f"{F.ESPN}/summary?event={game_id}", ttl=86400 * 30)
        comps = sm.get("header", {}).get("competitions", [{}])[0].get("competitors", [])
        res = {"home": [], "away": []}
        for x in comps:
            side = x.get("homeAway")
            if side in res:
                res[side] = [float(l.get("displayValue", 0) or 0) for l in x.get("linescores", [])]
        return res["away"], res["home"]
    except Exception:
        return [], []


def verificar_resultados():
    """Consulta ESPN (marcadores + parciales por cuarto + boxscore) y liquida GANADA/PERDIDA/PUSH."""
    liquidados = 0
    box_cache = {}
    ls_cache = {}
    with _conn() as c:
        fechas = [r["fecha"] for r in c.execute("SELECT DISTINCT fecha FROM picks WHERE resultado='PENDIENTE'")]
        for f_str in fechas:
            f = dt.date.fromisoformat(f_str)
            try:
                sb = F.http(f"{F.ESPN}/scoreboard?dates={f:%Y%m%d}", ttl=300)
            except Exception:
                continue
            finales = {}
            for e in sb.get("events", []):
                comp = e["competitions"][0]
                if not comp["status"]["type"].get("completed"):
                    continue
                teams = {x["homeAway"]: x for x in comp["competitors"]}
                sh = int(float(teams["home"]["score"]))
                sa = int(float(teams["away"]["score"]))
                ls_h = [float(l.get("value", l.get("displayValue", 0)) or 0) for l in teams["home"].get("linescores", [])]
                ls_a = [float(l.get("value", l.get("displayValue", 0)) or 0) for l in teams["away"].get("linescores", [])]
                finales[e["id"]] = (sa, sh, sa + sh, ls_a, ls_h)
            if not finales:
                continue
            for r in c.execute("SELECT * FROM picks WHERE fecha=? AND resultado='PENDIENTE'", (f_str,)).fetchall():
                gid = r["game_id"]
                if gid not in finales:
                    continue
                sa, sh, tot, ls_a, ls_h = finales[gid]
                marc = f"{sa}-{sh} ({tot})"
                res = "PENDIENTE"
                mkt = r["mercado"] or ""
                sel_txt = r["seleccion"] or ""

                if mkt == "Ganador (P+)":
                    eligio_home = r["home_nombre"] in sel_txt
                    gano = (sh > sa) if eligio_home else (sa > sh)
                    res = "GANADA" if gano else "PERDIDA"
                elif mkt in ("Hándicap Estándar", "Hándicap Alt. Local", "Hándicap Alt. Visita") and r["linea_alt"] is not None:
                    eligio_home = (mkt == "Hándicap Alt. Local") or (r["home_nombre"] in sel_txt)
                    diff = ((sh - sa) if eligio_home else (sa - sh)) + float(r["linea_alt"])
                    res = "GANADA" if diff > 0 else ("PUSH" if diff == 0 else "PERDIDA")
                elif mkt == "Total Alt. UNDER" and r["linea_alt"] is not None:
                    res = "GANADA" if tot < r["linea_alt"] else ("PUSH" if tot == r["linea_alt"] else "PERDIDA")
                elif mkt == "Total Alt. OVER" and r["linea_alt"] is not None:
                    res = "GANADA" if tot > r["linea_alt"] else ("PUSH" if tot == r["linea_alt"] else "PERDIDA")
                elif mkt in ("Total Equipo Local Alt.", "Total Equipo Visita Alt.") and r["linea_alt"] is not None:
                    pts_eq = sh if "Local" in mkt else sa
                    es_under = "Under" in sel_txt
                    marc = f"{pts_eq} pts ({sa}-{sh})"
                    if es_under:
                        res = "GANADA" if pts_eq < r["linea_alt"] else ("PUSH" if pts_eq == r["linea_alt"] else "PERDIDA")
                    else:
                        res = "GANADA" if pts_eq > r["linea_alt"] else ("PUSH" if pts_eq == r["linea_alt"] else "PERDIDA")
                elif mkt in ("1H Total Alt.", "1H Hándicap Alt.", "1Q Hándicap Alt.") and r["linea_alt"] is not None:
                    if len(ls_h) < 2 or len(ls_a) < 2:
                        if gid not in ls_cache:
                            ls_cache[gid] = _linescores_resumen(gid)
                        ls_a, ls_h = ls_cache[gid]
                    if mkt == "1H Total Alt." and len(ls_h) >= 2 and len(ls_a) >= 2:
                        sa_1h, sh_1h = ls_a[0] + ls_a[1], ls_h[0] + ls_h[1]
                        tot_1h = sa_1h + sh_1h
                        marc = f"1H {int(sa_1h)}-{int(sh_1h)} ({int(tot_1h)})"
                        if "Under" in sel_txt:
                            res = "GANADA" if tot_1h < r["linea_alt"] else ("PUSH" if tot_1h == r["linea_alt"] else "PERDIDA")
                        else:
                            res = "GANADA" if tot_1h > r["linea_alt"] else ("PUSH" if tot_1h == r["linea_alt"] else "PERDIDA")
                    elif mkt == "1H Hándicap Alt." and len(ls_h) >= 2 and len(ls_a) >= 2:
                        sa_1h, sh_1h = ls_a[0] + ls_a[1], ls_h[0] + ls_h[1]
                        marc = f"1H {int(sa_1h)}-{int(sh_1h)}"
                        eligio_home = r["home_nombre"] in sel_txt
                        diff = ((sh_1h - sa_1h) if eligio_home else (sa_1h - sh_1h)) + float(r["linea_alt"])
                        res = "GANADA" if diff > 0 else ("PUSH" if diff == 0 else "PERDIDA")
                    elif mkt == "1Q Hándicap Alt." and len(ls_h) >= 1 and len(ls_a) >= 1:
                        sa_1q, sh_1q = ls_a[0], ls_h[0]
                        marc = f"1Q {int(sa_1q)}-{int(sh_1q)}"
                        eligio_home = r["home_nombre"] in sel_txt
                        diff = ((sh_1q - sa_1q) if eligio_home else (sa_1q - sh_1q)) + float(r["linea_alt"])
                        res = "GANADA" if diff > 0 else ("PUSH" if diff == 0 else "PERDIDA")
                elif mkt.startswith("Prop "):
                    if gid not in box_cache:
                        box_cache[gid] = _boxscore_stats(gid)
                    # mercado = "Prop ASISTENCIAS · LeBron James"
                    partes = mkt.split(" · ", 1)
                    cat = partes[0].replace("Prop ", "").strip()
                    jug = F.norm(partes[1]) if len(partes) > 1 else ""
                    st = box_cache[gid].get(jug)
                    if st is not None:
                        if cat == "DOBLE-DOBLE":
                            dobles = sum(1 for v in (st["PTS"], st["REB"], st["AST"]) if v >= 10)
                            marc = f"{st['PTS']}P/{st['REB']}R/{st['AST']}A"
                            res = "GANADA" if dobles >= 2 else "PERDIDA"
                        elif r["linea_alt"] is not None:
                            es_under = ("UNDER" in cat) or ("Under " in sel_txt)
                            cat_base = cat.replace(" UNDER", "").strip()
                            val = (
                                st["PTS"] if cat_base == "PUNTOS" else
                                st["REB"] if cat_base == "REBOTES" else
                                st["AST"] if cat_base == "ASISTENCIAS" else
                                st.get("FG3M", 0) if cat_base == "TRIPLES" else
                                st["PTS"] + st["REB"] if cat_base == "P+R" else
                                st["PTS"] + st["AST"] if cat_base == "P+A" else
                                st["REB"] + st["AST"] if cat_base == "R+A" else
                                st["PTS"] + st["REB"] + st["AST"]
                            )
                            marc = f"{val} {cat_base}"
                            res = ("GANADA" if val < r["linea_alt"] else "PERDIDA") if es_under else ("GANADA" if val > r["linea_alt"] else "PERDIDA")
                if res != "PENDIENTE":
                    c.execute("UPDATE picks SET resultado=?, marcador=? WHERE id=?", (res, marc, r["id"]))
                    liquidados += 1
    return liquidados


def resumen():
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM picks ORDER BY fecha DESC, hora ASC, prob_real DESC")]
    gan = sum(1 for r in rows if r["resultado"] == "GANADA")
    per = sum(1 for r in rows if r["resultado"] == "PERDIDA")
    pen = sum(1 for r in rows if r["resultado"] == "PENDIENTE")
    decididas = gan + per
    beneficio = sum((r["cuota"] - 1) for r in rows if r["resultado"] == "GANADA") - per

    por_fecha = {}
    por_mercado = {}
    brier_sum, logloss_sum, brier_n = 0.0, 0.0, 0
    for r in rows:
        d = por_fecha.setdefault(r["fecha"], dict(ganadas=0, perdidas=0, pendientes=0, beneficio_u=0.0))
        m_key = r["mercado"].split(" · ")[0] if r["mercado"].startswith("Prop ") else r["mercado"]
        m = por_mercado.setdefault(m_key, dict(mercado=m_key, ganadas=0, perdidas=0, pendientes=0, prob_sum=0.0, dec=0, beneficio_u=0.0))
        p_cl = max(0.01, min(0.99, float(r["prob_real"] or 0.5)))
        if r["resultado"] == "GANADA":
            d["ganadas"] += 1
            d["beneficio_u"] = round(d["beneficio_u"] + (r["cuota"] - 1), 2)
            m["ganadas"] += 1; m["dec"] += 1; m["prob_sum"] += p_cl
            m["beneficio_u"] = round(m["beneficio_u"] + (r["cuota"] - 1), 2)
            brier_sum += (p_cl - 1.0) ** 2; logloss_sum += -math.log(p_cl); brier_n += 1
        elif r["resultado"] == "PERDIDA":
            d["perdidas"] += 1
            d["beneficio_u"] = round(d["beneficio_u"] - 1, 2)
            m["perdidas"] += 1; m["dec"] += 1; m["prob_sum"] += p_cl
            m["beneficio_u"] = round(m["beneficio_u"] - 1, 2)
            brier_sum += (p_cl - 0.0) ** 2; logloss_sum += -math.log(1.0 - p_cl); brier_n += 1
        elif r["resultado"] == "PENDIENTE":
            d["pendientes"] += 1
            m["pendientes"] += 1

    # Drawdown máximo histórico (en unidades, orden cronológico)
    eq, peak, max_dd = 0.0, 0.0, 0.0
    for r in reversed(rows):
        if r["resultado"] == "GANADA":
            eq += (r["cuota"] - 1)
        elif r["resultado"] == "PERDIDA":
            eq -= 1.0
        peak = max(peak, eq)
        max_dd = max(max_dd, peak - eq)

    diag_mercados = []
    for m in por_mercado.values():
        dec = m["dec"]
        ac = round(m["ganadas"] / dec, 4) if dec else None
        pe = round(m["prob_sum"] / dec, 4) if dec else None
        muestra = "Confiable (100+)" if dec >= 100 else ("Tendencia (30-99)" if dec >= 30 else f"Muestra baja ({dec})")
        diag_mercados.append(dict(
            mercado=m["mercado"], ganadas=m["ganadas"], perdidas=m["perdidas"], pendientes=m["pendientes"],
            dec=dec, muestra=muestra,
            acierto=ac, prob_esperada=pe, sesgo=round(ac - pe, 4) if (ac is not None and pe is not None) else None,
            roi=round(m["beneficio_u"] / dec, 4) if dec else None, beneficio_u=m["beneficio_u"],
        ))
    diag_mercados.sort(key=lambda x: -(x["ganadas"] + x["perdidas"] + x["pendientes"]))

    return dict(
        total=len(rows), ganadas=gan, perdidas=per, pendientes=pen,
        acierto=round(gan / decididas, 4) if decididas else None,
        roi=round(beneficio / decididas, 4) if decididas else None,
        beneficio_u=round(beneficio, 2),
        max_dd_u=round(max_dd, 2),
        brier=round(brier_sum / brier_n, 4) if brier_n else None,
        log_loss=round(logloss_sum / brier_n, 4) if brier_n else None,
        por_fecha=por_fecha,
        por_mercado=diag_mercados,
        picks=rows[:500],
    )


def listar_boletos():
    """Lista todos los boletos reales y calcula el rendimiento por autor."""
    with _conn() as c:
        b_rows = [dict(r) for r in c.execute("SELECT * FROM boletos ORDER BY fecha DESC, id DESC").fetchall()]
        p_rows = [dict(r) for r in c.execute("SELECT * FROM boletos_patas ORDER BY id ASC").fetchall()]
    patas_por_b = {}
    for p in p_rows:
        patas_por_b.setdefault(p["boleto_id"], []).append(p)
    por_autor = {}
    for b in b_rows:
        b["patas"] = patas_por_b.get(b["id"], [])
        aut = b.get("autor") or "Usuario"
        st = float(b.get("stake") or 1.0)
        ct = float(b.get("cuota_total") or 1.0)
        a = por_autor.setdefault(
            aut,
            dict(
                autor=aut,
                total=0,
                ganadas=0,
                perdidas=0,
                pendientes=0,
                stake_total=0.0,
                stake_dec=0.0,
                beneficio_u=0.0,
            ),
        )
        a["total"] += 1
        a["stake_total"] = round(a["stake_total"] + st, 2)
        if b["estado"] == "GANADA":
            a["ganadas"] += 1
            a["stake_dec"] += st
            a["beneficio_u"] = round(a["beneficio_u"] + st * (ct - 1.0), 2)
        elif b["estado"] == "PERDIDA":
            a["perdidas"] += 1
            a["stake_dec"] += st
            a["beneficio_u"] = round(a["beneficio_u"] - st, 2)
        else:
            a["pendientes"] += 1

    autores_list = []
    for a in por_autor.values():
        dec = a["ganadas"] + a["perdidas"]
        autores_list.append(
            dict(
                autor=a["autor"],
                total=a["total"],
                ganadas=a["ganadas"],
                perdidas=a["perdidas"],
                pendientes=a["pendientes"],
                stake_total=a["stake_total"],
                acierto=round(a["ganadas"] / dec, 4) if dec else None,
                roi=round(a["beneficio_u"] / a["stake_dec"], 4) if a["stake_dec"] > 0 else None,
                beneficio_u=a["beneficio_u"],
            )
        )
    autores_list.sort(key=lambda x: (-x["beneficio_u"], -x["total"]))
    return dict(boletos=b_rows, por_autor=autores_list)


def guardar_boleto(datos: dict):
    """Registra un nuevo boleto real con sus patas."""
    fecha = str(datos.get("fecha") or dt.datetime.now(F.VET).date())
    autor = str(datos.get("autor") or "Miguel").strip() or "Miguel"
    tipo = str(datos.get("tipo") or "Parley").strip()
    stake = float(datos.get("stake") or 1.0)
    nota = str(datos.get("nota") or "").strip()
    patas = datos.get("patas") or []
    cuota_calc = 1.0
    for p in patas:
        c_p = float(p.get("cuota") or 1.0)
        if c_p > 1.0:
            cuota_calc *= c_p
    cuota_total = float(datos.get("cuota_total") or round(cuota_calc, 2) or 1.0)
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO boletos (fecha, autor, tipo, stake, cuota_total, nota, estado)
               VALUES (?,?,?,?,?,?,'PENDIENTE')""",
            (fecha, autor, tipo, stake, round(cuota_total, 2), nota),
        )
        bid = cur.lastrowid
        for p in patas:
            c.execute(
                """INSERT INTO boletos_patas (boleto_id, partido, seleccion, cuota, resultado)
                   VALUES (?,?,?,?,?)""",
                (
                    bid,
                    str(p.get("partido") or "NBA"),
                    str(p.get("seleccion") or ""),
                    float(p.get("cuota") or 1.0),
                    str(p.get("resultado") or "PENDIENTE"),
                ),
            )
    return dict(ok=True, id=bid)


def estado_boleto(bid: int, estado: str):
    est = str(estado or "PENDIENTE").upper()
    if est not in ("GANADA", "PERDIDA", "NULA", "PENDIENTE"):
        est = "PENDIENTE"
    with _conn() as c:
        c.execute("UPDATE boletos SET estado=? WHERE id=?", (est, int(bid)))
        c.execute("UPDATE boletos_patas SET resultado=? WHERE boleto_id=?", (est, int(bid)))
    return dict(ok=True, id=bid, estado=est)


def borrar_boleto(bid: int):
    with _conn() as c:
        c.execute("DELETE FROM boletos_patas WHERE boleto_id=?", (int(bid),))
        c.execute("DELETE FROM boletos WHERE id=?", (int(bid),))
    return dict(ok=True, id=bid)

