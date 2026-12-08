"""NBA Parley Lab: descarga todo, analiza y genera el Excel del día.
Uso:  python main.py            (hoy, hora Venezuela)
      python main.py 2026-11-22
"""
import csv
import datetime as dt
import json
import sys
from pathlib import Path

import fuentes as F
import historial as H
import motor as M
from excel import generar_excel

BASE = Path(__file__).parent
ENTRADA = BASE / "entrada"
REPORTES = BASE / "reportes"
CAMPOS = [
    "partido", "ml_local", "ml_visita",
    "under_linea", "under_cuota", "over_linea", "over_cuota",
    "hcap_local_linea", "hcap_local_cuota", "hcap_visita_linea", "hcap_visita_cuota",
]


def archivo_cuotas(fecha):
    ENTRADA.mkdir(exist_ok=True)
    return ENTRADA / f"triunfobet_{fecha:%Y%m%d}.csv"


def leer_cuotas(fecha, juegos=None):
    """Lee entrada/triunfobet_AAAAMMDD.csv; si no existe, crea la plantilla."""
    f = archivo_cuotas(fecha)
    if not f.exists():
        guardar_cuotas(fecha, {g["partido"]: {} for g in (juegos or [])}, juegos)
        return {}
    res = {}
    with f.open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            res[r["partido"].strip()] = {k: float(str(v).replace(",", ".")) for k, v in r.items()
                                         if k != "partido" and v and str(v).strip()}
    return res


def guardar_cuotas(fecha, datos, juegos=None):
    lineas = {g["partido"]: g["dk"]["total"] for g in (juegos or [])}
    with archivo_cuotas(fecha).open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(CAMPOS)
        for p, d in datos.items():
            t = lineas.get(p)
            fila = [p] + [d.get(k, "") for k in CAMPOS[1:]]
            if t and not d:  # plantilla nueva: sugerir líneas alternativas
                fila[3], fila[5] = t + M.COLCHON, t - M.COLCHON
            w.writerow(fila)


def analizar(fecha, log=print):
    juegos = F.partidos(fecha)
    if not juegos:
        return dict(fecha=str(fecha), partidos=[], lg={})
    temporada = fecha.year + 1 if fecha.month >= 9 else fecha.year
    les, stats, mins = F.lesiones(), F.estadisticas(temporada), F.minutos_jugadores(temporada)
    lg = stats.get("League Average")
    casa = leer_cuotas(fecha, juegos)

    # Guardar/restaurar cuotas pre-partido para que ESPN no borre el partido al iniciar o finalizar
    odds_file = F.CACHE / f"odds_{fecha:%Y%m%d}.json"
    saved_odds = json.loads(odds_file.read_text(encoding="utf-8")) if odds_file.exists() else {}
    changed_odds = False
    for g in juegos:
        gid = g["id"]
        if g["dk"].get("total") is not None:
            saved_odds[gid] = g["dk"]
            changed_odds = True
        elif gid in saved_odds and saved_odds[gid].get("total") is not None:
            g["dk"] = saved_odds[gid]
        else:
            # 1) Intentar recuperar de odds_snapshots / picks en historial.db
            snap = H.recuperar_odds_snapshot(fecha, gid, g["partido"])
            if snap.get("total") is not None:
                g["dk"] = snap
                saved_odds[gid] = snap
                changed_odds = True
            else:
                # 2) Intentar recuperar de ESPN summary -> pickcenter (conserva línea de cierre)
                pc_odds = F.cuotas_resumen(gid)
                if pc_odds.get("total") is not None:
                    g["dk"] = pc_odds
                    saved_odds[gid] = pc_odds
                    changed_odds = True
                else:
                    # 3) Intentar recuperar desde plantilla CSV TriunfoBet si existe
                    cc_csv = casa.get(g["partido"], {})
                    u_l, o_l = cc_csv.get("under_linea"), cc_csv.get("over_linea")
                    if u_l or o_l:
                        t_est = round((float(u_l) - M.COLCHON) if u_l else (float(o_l) + M.COLCHON), 1)
                        g["dk"] = dict(
                            total=t_est,
                            total_open=t_est,
                            spread_home=0.0,
                            spread_open=0.0,
                            ml_home=cc_csv.get("ganador_cuota"),
                            ml_away=None,
                            ml_home_open=cc_csv.get("ganador_cuota"),
                        )
    if changed_odds:
        odds_file.write_text(json.dumps(saved_odds), encoding="utf-8")

    analisis = []
    for g in juegos:
        sh, sa = F.stats_de(stats, g["home"]["nombre"]), F.stats_de(stats, g["away"]["nombre"])
        if not sh or not sa:
            log(f"  ! {g['partido']}: faltan stats de equipo, se omite"); continue
        if not g["dk"].get("total"):
            # Fallback estadístico para jornadas pasadas sin snapshot previo
            t_fb = round((sh["ppg"] + sa["ppg"]) * 2) / 2
            g["dk"] = dict(
                total=t_fb,
                total_open=t_fb,
                spread_home=0.0,
                spread_open=0.0,
                ml_home=None,
                ml_away=None,
                ml_home_open=None,
                linea_estimada=True,
            )
        l5h, l5a = F.ultimos5(g["home"]["id"]), F.ultimos5(g["away"]["id"])
        oh, gh, mh = M.clasificar_lesiones(les.get(g["home"]["id"], []), mins)
        oa, ga, ma = M.clasificar_lesiones(les.get(g["away"]["id"], []), mins)
        gtd = gh + ga
        dh, b2b_h, t34_h = M.dias_descanso(l5h, fecha)
        da, b2b_a, t34_a = M.dias_descanso(l5a, fecha)
        pen_h, pen_a = M.impacto_out(oh), M.impacto_out(oa)
        proy = M.proyectar(sh, sa, l5h, l5a, lg, b2b_h=b2b_h, b2b_a=b2b_a, out_h=pen_h, out_a=pen_a)
        cc = casa.get(g["partido"], {})
        linea, spread = g["dk"]["total"], g["dk"]["spread_home"]

        # Discrepancia modelo vs mercado
        disc_m = round(proy["margen"] - (-spread), 2) if spread is not None else 0
        disc_t = round(proy["total"] - linea, 2)
        alerta_lado = f"BLOQUEADO DISCREPANCIA MERCADO (modelo {proy['margen']:+.1f} vs spread {-spread:+.1f})" \
            if abs(disc_m) > M.DISC_MARGEN else None
        alerta_total = f"AVISO modelo difiere {disc_t:+.1f} pts de la línea" if abs(disc_t) > M.DISC_TOTAL else None

        sel = []
        lado = M.evaluar_lado(g, proy, cc)
        lado.update(tipo="Ganador (P+)", estado=M.estado("lado", linea, gtd, lado["cuota"], disc=alerta_lado))
        sel.append(lado)

        # Hándicap Estándar (mejor lado por ventaja/prob) + Hándicaps Alternativos (+colchón)
        h_std_h = M.evaluar_handicap(
            g, "home", spread, proy, sh, sa, lg, alternativo=False,
            b2b_h=b2b_h, b2b_a=b2b_a, t34_h=t34_h, t34_a=t34_a,
        )
        h_std_a = M.evaluar_handicap(
            g, "away", spread, proy, sh, sa, lg, alternativo=False,
            b2b_h=b2b_h, b2b_a=b2b_a, t34_h=t34_h, t34_a=t34_a,
        )
        h_std = h_std_h if (h_std_h["ventaja"], h_std_h["prob"]) >= (h_std_a["ventaja"], h_std_a["prob"]) else h_std_a
        h_std.update(tipo="Hándicap Estándar", estado=M.estado("handicap_std", linea, gtd, None, disc=alerta_lado))
        sel.append(h_std)

        for lado_hc, lbl_hc, k_pref in (("home", "Hándicap Alt. Local", "hcap_local"),
                                        ("away", "Hándicap Alt. Visita", "hcap_visita")):
            c_hc = cc.get(f"{k_pref}_cuota")
            l_hc = cc.get(f"{k_pref}_linea") if (c_hc or cc.get(f"{k_pref}_linea") is not None) else None
            rh = M.evaluar_handicap(
                g, lado_hc, spread, proy, sh, sa, lg, cuota=c_hc, linea_alt=l_hc, alternativo=True,
                b2b_h=b2b_h, b2b_a=b2b_a, t34_h=t34_h, t34_a=t34_a,
            )
            rh.update(tipo=lbl_hc, estado=M.estado("handicap_alt", linea, gtd, rh["cuota"], rh["cuota_est"], disc=alerta_lado))
            sel.append(rh)

        for tipo in ("under", "over"):
            c_manual = cc.get(f"{tipo}_cuota")
            l_manual = cc.get(f"{tipo}_linea") if c_manual else None  # Fix: no congelar línea vieja del CSV
            r = M.evaluar_total(tipo, linea, proy, sh, sa, lg, c_manual, l_manual)
            r.update(tipo=f"Total Alt. {tipo.upper()}",
                     estado=M.estado(tipo, linea, gtd, r["cuota"], r["cuota_est"], disc=alerta_total, prob=r["prob"]))
            sel.append(r)

        # Totales Alternativos por Equipo (Team Totals: mejor lado Under/Over para Local y Visita)
        for eq_lado, lbl_eq in (("home", "Total Equipo Local Alt."), ("away", "Total Equipo Visita Alt.")):
            tt_u = M.evaluar_team_total(g, eq_lado, "under", proy, sh, sa, lg)
            tt_o = M.evaluar_team_total(g, eq_lado, "over", proy, sh, sa, lg)
            tt_best = tt_u if tt_u["prob"] >= tt_o["prob"] else tt_o
            tt_best.update(
                tipo=lbl_eq,
                estado=M.estado("team_total", linea, gtd, tt_best["cuota"], tt_best["cuota_est"], disc=alerta_total),
            )
            sel.append(tt_best)

        # Mercados 1ra Mitad (1H) y 1er Cuarto (1Q)
        periodos = M.evaluar_periodos(g, proy, sh, sa, lg)
        for per in periodos:
            disc_p = alerta_lado if "Hándicap" in per["tipo"] else alerta_total
            per.update(estado=M.estado("periodo", linea, gtd, per["cuota"], per["cuota_est"], disc=disc_p))
            sel.append(per)

        escalera_hcap = M.escalera_handicaps(
            g, proy, sh, sa, lg, b2b_h=b2b_h, b2b_a=b2b_a, t34_h=t34_h, t34_a=t34_a
        )

        # Fase D: Alertas de movimiento brusco de línea (Steam Moves >= 1.5 pts)
        steam = []
        t_open, s_open = g["dk"].get("total_open"), g["dk"].get("spread_open")
        if t_open is not None and abs(linea - t_open) >= 1.5:
            steam.append(f"⚡ STEAM Total {linea - t_open:+.1f} pts ({t_open}→{linea})")
        if s_open is not None and spread is not None and abs(spread - s_open) >= 1.5:
            steam.append(f"⚡ STEAM Spread {spread - s_open:+.1f} pts ({s_open}→{spread})")

        props = M.sugerir_props(g, proy, mins, oh + oa, gtd, lg, sh=sh, sa=sa, b2b_h=b2b_h, b2b_a=b2b_a)
        analisis.append(dict(g=g, sh=sh, sa=sa, l5h=l5h, l5a=l5a, out=oh + oa, gtd=gtd, gtd_menor=mh + ma,
                             proy=proy, sel=sel, props=props, escalera_hcap=escalera_hcap, periodos=periodos,
                             casa=cc, cuarentena=bool(gtd),
                             disc_margen=disc_m, disc_total=disc_t, steam=steam,
                             descanso=dict(home=dh, away=da, b2b_h=b2b_h, b2b_a=b2b_a, t34_h=t34_h, t34_a=t34_a)))
        log(f"  {g['hora']}  {g['partido']:<11} modelo {proy['total']:.2f} | línea {linea} | "
            f"GTD clave {len(gtd)} (menor {len(mh + ma)}) | disc. margen {disc_m:+.1f}")
    return dict(fecha=str(fecha), partidos=analisis, lg=lg)


def generar(fecha, log=print):
    res = analizar(fecha, log)
    REPORTES.mkdir(exist_ok=True)
    out = REPORTES / f"NBA_Parley_{fecha}.xlsx"
    if res["partidos"]:
        H.registrar_jornada(fecha, res["partidos"])
        generar_excel(res["partidos"], fecha, res["lg"], out)
        log(f"Excel generado: {out}")
    return res, out


if __name__ == "__main__":
    f = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.datetime.now(F.VET).date()
    print(f"Jornada {f} - descargando...")
    generar(f)
