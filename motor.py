"""Motor cuantitativo 65/35 + Z-score doble escenario + Hándicaps + Team Totals + 1H/1Q + Props."""
from math import ceil, exp, factorial, floor
from statistics import NormalDist

N = NormalDist()
SIGMA = 18.0          # desviación de totales NBA
SIGMA_MARGEN = 12.5   # desviación del margen final
SIGMA_EQUIPO = 11.2   # desviación de puntos de un solo equipo
COLCHON = 7.5
COLCHON_HCAP = 5.5    # colchón para hándicap alternativo (zona 65%-80%)
COLCHON_EQUIPO = 4.5  # colchón para total alternativo por equipo
COLCHON_1H_TOT = 4.5
COLCHON_1H_HCAP = 3.5
COLCHON_1Q_HCAP = 2.5
RATIO_1H = 0.505
RATIO_1Q = 0.252
SIGMA_TOTAL_1H = 12.8
SIGMA_MARGEN_1H = 9.0
SIGMA_MARGEN_1Q = 6.5
LOW_LINE = 225.5
ADJ_CAP = 0.03
ODDS_MIN, ODDS_MAX = 1.15, 1.55
CUOTA_ALT_EST = 1.42      # referencia de mercado para total alternativo ±7.5 pts (con vig ~5%)
CUOTA_HCAP_STD_EST = 1.91 # referencia de mercado para spread estándar
CUOTA_HCAP_ALT_EST = 1.40 # referencia de mercado para hándicap alternativo +5.5 pts
CUOTA_TEAM_ALT_EST = 1.42 # referencia de mercado para total por equipo alternativo ±4.5 pts
GTD_ESTADOS = ("day-to-day", "questionable", "doubtful", "game-time", "gtd")


def _avg(lst, k):
    return sum(x[k] for x in lst) / len(lst) if lst else 0.0


GTD_MIN_MPG = 24.0      # GTD con 24+ min o titular habitual -> cuarentena
DISC_MARGEN = 5.0       # alerta si modelo y spread difieren más de 5 pts
DISC_TOTAL = 8.0
HCA_PTS = 2.5           # ventaja de localía NBA (+1.25 local, -1.25 visita)
B2B_LOCAL = -2.0        # penalización Back-to-Back en casa
B2B_VISITA = -3.0       # penalización Back-to-Back de visita


def clasificar_lesiones(lst, mins):
    """Devuelve (OUT, GTD clave que bloquea, GTD menor que no bloquea)."""
    from fuentes import norm
    out, clave, menor = [], [], []
    for x in lst:
        m = mins.get(norm(x["jugador"]), {})
        x = dict(x, mpg=m.get("mpg", 0), titular=m.get("gs_ratio", 0) >= 0.5, bpm=m.get("bpm", 0.0))
        e = x["estado"].lower()
        if e == "out":
            out.append(x)
        elif any(s in e for s in GTD_ESTADOS):
            (clave if x["mpg"] >= GTD_MIN_MPG or x["titular"] else menor).append(x)
    return out, clave, menor


def dias_descanso(l5, fecha):
    """Días desde el último juego (1 = B2B) y si viene en 3-en-4 noches."""
    import datetime as dt
    if not l5:
        return None, False, False
    fechas = [dt.date.fromisoformat(x["fecha"]) for x in l5]
    dias = (fecha - fechas[-1]).days
    b2b = dias == 1
    tres_en_cuatro = sum(1 for d in fechas if 1 <= (fecha - d).days <= 3) >= 2
    return dias, b2b, tres_en_cuatro


def impacto_out(out_lst):
    """Estima cuántos puntos netos pierde un equipo por sus bajas OUT (usando BPM y minutos)."""
    tot = 0.0
    for x in out_lst:
        if x["mpg"] >= 18 and x["bpm"] > 0:
            tot += min(4.5, x["bpm"] * (x["mpg"] / 48.0) * 0.65)
    return round(min(7.5, tot), 2)


def proyectar(sh, sa, l5h, l5a, lg, b2b_h=False, b2b_a=False, out_h=0.0, out_a=0.0):
    pace = sh["pace"] * sa["pace"] / lg["pace"]
    mh = pace / 100 * sh["ortg"] * sa["drtg"] / lg["ortg"]
    ma = pace / 100 * sa["ortg"] * sh["drtg"] / lg["ortg"]
    l5_h = (_avg(l5h, "pf48") + _avg(l5a, "pa48")) / 2
    l5_a = (_avg(l5a, "pf48") + _avg(l5h, "pa48")) / 2
    ch = 0.65 * mh + 0.35 * l5_h
    ca = 0.65 * ma + 0.35 * l5_a

    # Ajustes Fase A + Fix Auditoría: Localía (HCA) + B2B (margen -2/-3, total -1 por equipo) + Bajas OUT
    ch += HCA_PTS / 2 - out_h * 0.65 + out_a * 0.35
    ca += -HCA_PTS / 2 - out_a * 0.65 + out_h * 0.35
    if b2b_h:
        ch -= 1.5; ca += 0.5
    if b2b_a:
        ca -= 2.0; ch += 1.0
    sigma_dyn = round(max(16.2, min(19.8, SIGMA + (pace - lg["pace"]) * 0.35)), 2)

    r = dict(pace=pace, mult_h=mh, mult_a=ma, mult_total=mh + ma, l5_h=l5_h, l5_a=l5_a,
             l5_total=l5_h + l5_a, cal_h=ch, cal_a=ca, sigma=sigma_dyn,
             out_pen_h=out_h, out_pen_a=out_a)
    r = {k: round(v, 2) for k, v in r.items()}          # fuente única de verdad al centésimo
    r["total"] = round(r["cal_h"] + r["cal_a"], 2)
    r["margen"] = round(r["cal_h"] - r["cal_a"], 2)
    return r


def ajuste_situacional(lado, sh, sa, lg, margen):
    """Ajuste explícito y acotado a ±3% (positivo favorece la selección)."""
    a, motivos = 0.0, []
    lento = sh["pace"] < lg["pace"] and sa["pace"] < lg["pace"]
    rapido = sh["pace"] > lg["pace"] and sa["pace"] > lg["pace"]
    ft = (sh["fta"] + sa["fta"] + sh["opp_fta"] + sa["opp_fta"]) / 2
    ft_lg = lg["fta"] * 2
    if lado == "under":
        if lento: a += 0.01; motivos.append("ambos pace bajo liga")
        if rapido: a -= 0.01; motivos.append("ambos pace alto")
        if ft > ft_lg + 3: a -= 0.01; motivos.append("muchos TL")
        if ft < ft_lg - 3: a += 0.01; motivos.append("pocos TL")
        if abs(margen) >= 12: a += 0.01; motivos.append("posible paliza/banca 4Q")
    else:
        if rapido: a += 0.01; motivos.append("ambos pace alto")
        if lento: a -= 0.01; motivos.append("ambos pace bajo liga")
        if ft > ft_lg + 3: a += 0.01; motivos.append("muchos TL")
        if ft < ft_lg - 3: a -= 0.01; motivos.append("pocos TL")
        if abs(margen) >= 12: a -= 0.01; motivos.append("riesgo banca 4Q")
    return max(-ADJ_CAP, min(ADJ_CAP, a)), ", ".join(motivos) or "neutral"


def evaluar_total(lado, linea_mercado, proy, sh, sa, lg, cuota=None, linea_alt=None):
    alt = linea_alt or (linea_mercado + COLCHON if lado == "under" else linea_mercado - COLCHON)
    d1 = alt - proy["total"] if lado == "under" else proy["total"] - alt
    d2 = alt - proy["l5_total"] if lado == "under" else proy["l5_total"] - alt
    adj, motivo = ajuste_situacional(lado, sh, sa, lg, proy["margen"])
    sig = proy.get("sigma", SIGMA)
    z1, z2 = d1 / sig, d2 / sig
    p1, p2 = N.cdf(z1) + adj, N.cdf(z2) + adj
    est = cuota is None
    cuota = cuota or CUOTA_ALT_EST
    prob = min(p1, p2)  # conservador: el peor de los dos escenarios
    return dict(seleccion=f"{'Under' if lado == 'under' else 'Over'} {alt}", linea_alt=alt,
                d1=round(d1, 2), d2=round(d2, 2), z1=round(z1, 3), z2=round(z2, 3),
                base1=N.cdf(z1), base2=N.cdf(z2), adj=adj, motivo=motivo, p1=p1, p2=p2,
                prob=prob, cuota=cuota, cuota_est=est, implicita=1 / cuota, ventaja=prob - 1 / cuota)


def devig_par(c1, c2):
    """Quita el margen de la casa (vig) a cualquier mercado binario (ML o Spread)."""
    if not c1 or not c2 or c1 <= 1 or c2 <= 1:
        return None, None, None
    i1, i2 = 1 / c1, 1 / c2
    tot = i1 + i2
    return round(i1 / tot, 4), round(i2 / tot, 4), round(tot - 1, 4)


def devig_ml(ml_h, ml_a):
    """Quita el margen de la casa (vig) a las cuotas ML para obtener la probabilidad limpia del mercado."""
    return devig_par(ml_h, ml_a)


def sigma_margen_dinamica(pace, lg_pace):
    """Desviación estándar del margen ajustada por ritmo (pace) del partido."""
    if not pace or not lg_pace:
        return SIGMA_MARGEN
    return round(max(11.2, min(13.8, SIGMA_MARGEN + (pace - lg_pace) * 0.18)), 2)


def _prob_handicap_gauss(mu, hcap, sigma, es_home=True):
    """Devuelve (p_win, p_push, p_loss, p_efectiva, z) para un hándicap dado.
    Con línea entera (ej. -4.0, +6.0) aplica corrección de continuidad ±0.5 para calcular Push."""
    signed_diff = (mu + hcap) if es_home else (hcap - mu)
    z = signed_diff / sigma
    es_entera = abs(hcap - round(hcap)) < 1e-6
    if es_entera:
        p_win = N.cdf((signed_diff - 0.5) / sigma)
        p_loss = N.cdf((-signed_diff - 0.5) / sigma)
        p_push = max(0.0, 1.0 - p_win - p_loss)
        denom = p_win + p_loss
        p_ef = (p_win / denom) if denom > 0 else 0.5
    else:
        p_win = N.cdf(z)
        p_push = 0.0
        p_loss = 1.0 - p_win
        p_ef = p_win
    return p_win, p_push, p_loss, p_ef, z


def ajuste_situacional_handicap(lado, linea_hcap, sh, sa, lg, b2b_h=False, b2b_a=False, t34_h=False, t34_a=False):
    """Ajuste situacional acotado a ±3% para hándicaps (fatiga rival, garbage time, pace lento)."""
    a, motivos = 0.0, []
    es_home = lado == "home"
    rival_b2b = b2b_a if es_home else b2b_h
    propio_b2b = b2b_h if es_home else b2b_a
    rival_t34 = t34_a if es_home else t34_h
    lento = sh["pace"] < lg["pace"] and sa["pace"] < lg["pace"]

    if rival_b2b:
        a += 0.01; motivos.append("rival B2B")
    if rival_t34:
        a += 0.01; motivos.append("rival 3-en-4")
    if propio_b2b:
        a -= 0.01; motivos.append("equipo propio B2B")
    if linea_hcap <= -11.5:
        a -= 0.01; motivos.append("riesgo banca 4Q (spread amplio)")
    if linea_hcap >= 4.5 and lento:
        a += 0.01; motivos.append("underdog en pace lento")
    return max(-ADJ_CAP, min(ADJ_CAP, a)), ", ".join(motivos) or "neutral"


def evaluar_handicap(g, lado, spread_home_mkt, proy, sh, sa, lg, cuota=None, linea_alt=None,
                     alternativo=True, b2b_h=False, b2b_a=False, t34_h=False, t34_a=False):
    """Evalúa Hándicap Estándar o Alternativo (+colchón) con doble escenario conservador y soporte Push."""
    es_home = lado == "home"
    t = g["home"] if es_home else g["away"]
    if spread_home_mkt is None:
        spread_home_mkt = -round(proy["margen"] * 2) / 2
    h_mkt = float(spread_home_mkt) if es_home else -float(spread_home_mkt)
    if linea_alt is not None:
        h_eval = float(linea_alt)
    elif alternativo:
        h_eval = round((h_mkt + COLCHON_HCAP) * 2) / 2
    else:
        h_eval = h_mkt

    m1 = proy["margen"]
    m2 = round((proy["l5_h"] - proy["l5_a"]) + HCA_PTS / 2, 2)
    sig_m = sigma_margen_dinamica(proy["pace"], lg["pace"])

    pw1, pp1, pl1, pe1, z1 = _prob_handicap_gauss(m1, h_eval, sig_m, es_home=es_home)
    pw2, pp2, pl2, pe2, z2 = _prob_handicap_gauss(m2, h_eval, sig_m, es_home=es_home)
    adj, motivo = ajuste_situacional_handicap(lado, h_eval, sh, sa, lg, b2b_h, b2b_a, t34_h, t34_a)

    p1 = max(0.01, min(0.99, pe1 + adj))
    p2 = max(0.01, min(0.99, pe2 + adj))
    prob = min(p1, p2)  # doble escenario conservador
    p_push = pp1 if p1 <= p2 else pp2
    p_win = max(0.0, min(1.0, prob * (1.0 - p_push)))
    p_loss = max(0.0, 1.0 - p_win - p_push)

    est = cuota is None
    if cuota is None:
        if not alternativo:
            dk = g.get("dk") or {}
            cuota_dk = dk.get("spread_home_odds" if es_home else "spread_away_odds")
            if cuota_dk and cuota_dk > 1.0:
                cuota = cuota_dk
                est = False
            else:
                cuota = CUOTA_HCAP_STD_EST
        else:
            cuota = CUOTA_HCAP_ALT_EST

    dk = g.get("dk") or {}
    nvh, nva, vig = devig_par(dk.get("spread_home_odds"), dk.get("spread_away_odds"))
    prob_novig = (nvh if es_home else nva) if not alternativo else None
    implicita = 1 / cuota if cuota > 1 else 1.0
    ev = round(p_win * (cuota - 1.0) - p_loss, 4)
    cuota_justa = round(1.0 / prob, 2)
    cuota_min_ev = round(1.0 / max(0.02, prob - 0.03), 2)
    d1 = round((m1 + h_eval) if es_home else (h_eval - m1), 2)
    d2 = round((m2 + h_eval) if es_home else (h_eval - m2), 2)

    return dict(
        seleccion=f"{t['nombre']} {h_eval:+.1f}",
        linea_alt=h_eval,
        linea_mkt=h_mkt,
        equipo_lado=lado,
        es_alternativo=alternativo,
        d1=d1, d2=d2, z1=round(z1, 3), z2=round(z2, 3),
        sigma_m=sig_m, adj=adj, motivo=motivo,
        p1=round(p1, 4), p2=round(p2, 4),
        prob=round(prob, 4), p_push=round(p_push, 4),
        cuota=round(cuota, 3), cuota_est=est,
        cuota_justa=cuota_justa, cuota_min_ev=cuota_min_ev,
        implicita=round(implicita, 4),
        ventaja=round(prob - implicita, 4),
        ev=ev, prob_novig=prob_novig, vig=vig if not alternativo else None,
    )


def escalera_handicaps(g, proy, sh, sa, lg, b2b_h=False, b2b_a=False, t34_h=False, t34_a=False):
    """Genera escalera de hándicaps (0, +2.5, +4.5, +5.5, +7.5 pts) para Local y Visita con cuota justa."""
    spread = (g.get("dk") or {}).get("spread_home")
    if spread is None:
        spread = -round(proy["margen"] * 2) / 2
    pasos = (0.0, 2.5, 4.5, 5.5, 7.5)
    res = {}
    for lado in ("home", "away"):
        base = float(spread) if lado == "home" else -float(spread)
        filas = []
        for delta in pasos:
            ln = round((base + delta) * 2) / 2
            ev = evaluar_handicap(
                g, lado, spread, proy, sh, sa, lg,
                linea_alt=ln, alternativo=(delta > 0),
                b2b_h=b2b_h, b2b_a=b2b_a, t34_h=t34_h, t34_a=t34_a,
            )
            filas.append(dict(
                equipo=g[lado]["abbr"],
                linea=ln,
                desplazamiento=delta,
                prob=ev["prob"],
                p_push=ev["p_push"],
                cuota_justa=ev["cuota_justa"],
                cuota_min_ev=ev["cuota_min_ev"],
                cumple_65=ev["prob"] >= 0.65,
            ))
        res[lado] = filas
    return res


def evaluar_team_total(g, equipo_lado, lado_ou, proy, sh, sa, lg, cuota=None, linea_alt=None):
    """Evalúa Total Alternativo por Equipo (Team Total Local o Visita) con doble escenario."""
    es_home = equipo_lado == "home"
    t = g["home"] if es_home else g["away"]
    dk = g.get("dk") or {}
    tot_mkt = dk.get("total")
    spr_mkt = dk.get("spread_home")
    if tot_mkt is not None and spr_mkt is not None:
        base_mkt = (tot_mkt - spr_mkt) / 2.0 if es_home else (tot_mkt + spr_mkt) / 2.0
    else:
        base_mkt = proy["cal_h"] if es_home else proy["cal_a"]
    base_mkt = round(base_mkt * 2) / 2

    alt = float(linea_alt) if linea_alt is not None else round(
        (base_mkt + COLCHON_EQUIPO if lado_ou == "under" else base_mkt - COLCHON_EQUIPO) * 2
    ) / 2
    e1 = proy["cal_h"] if es_home else proy["cal_a"]
    e2 = proy["l5_h"] if es_home else proy["l5_a"]
    d1 = (alt - e1) if lado_ou == "under" else (e1 - alt)
    d2 = (alt - e2) if lado_ou == "under" else (e2 - alt)
    sig_eq = round(max(9.8, min(12.6, SIGMA_EQUIPO + (proy["pace"] - lg["pace"]) * 0.2)), 2)
    z1, z2 = d1 / sig_eq, d2 / sig_eq
    adj, motivo = ajuste_situacional(lado_ou, sh, sa, lg, proy["margen"])
    p1 = max(0.01, min(0.99, N.cdf(z1) + adj))
    p2 = max(0.01, min(0.99, N.cdf(z2) + adj))
    prob = min(p1, p2)
    est = cuota is None
    cuota = cuota or CUOTA_TEAM_ALT_EST
    implicita = 1 / cuota
    return dict(
        seleccion=f"{t['nombre']} {'Under' if lado_ou == 'under' else 'Over'} {alt:.1f}",
        linea_alt=alt,
        linea_mkt=base_mkt,
        equipo_lado=equipo_lado,
        lado_ou=lado_ou,
        d1=round(d1, 2), d2=round(d2, 2),
        z1=round(z1, 3), z2=round(z2, 3),
        adj=adj, motivo=motivo,
        p1=round(p1, 4), p2=round(p2, 4),
        prob=round(prob, 4), cuota=cuota, cuota_est=est,
        cuota_justa=round(1 / prob, 2),
        implicita=round(implicita, 4),
        ventaja=round(prob - implicita, 4),
    )


def evaluar_periodos(g, proy, sh, sa, lg):
    """Evalúa mercados de 1ra Mitad (1H Total Alt. y 1H Hándicap Alt.) y 1er Cuarto (1Q Hándicap Alt.)."""
    dk = g.get("dk") or {}
    tot_mkt = dk.get("total") or proy["total"]
    spr_mkt = dk.get("spread_home")
    if spr_mkt is None:
        spr_mkt = -round(proy["margen"] * 2) / 2

    res = []
    # 1) 1H Total Alternativo (mejor entre Under y Over)
    tot_1h_mkt = round(tot_mkt * RATIO_1H * 2) / 2
    p1h_cal = proy["total"] * RATIO_1H
    p1h_l5 = proy["l5_total"] * RATIO_1H
    mejor_1h_tot = None
    for lado_ou in ("under", "over"):
        alt = round((tot_1h_mkt + COLCHON_1H_TOT if lado_ou == "under" else tot_1h_mkt - COLCHON_1H_TOT) * 2) / 2
        d1 = (alt - p1h_cal) if lado_ou == "under" else (p1h_cal - alt)
        d2 = (alt - p1h_l5) if lado_ou == "under" else (p1h_l5 - alt)
        p1 = max(0.01, min(0.99, N.cdf(d1 / SIGMA_TOTAL_1H)))
        p2 = max(0.01, min(0.99, N.cdf(d2 / SIGMA_TOTAL_1H)))
        prob = min(p1, p2)
        cand = dict(
            tipo="1H Total Alt.",
            seleccion=f"1H {'Under' if lado_ou == 'under' else 'Over'} {alt:.1f}",
            linea_alt=alt, lado_ou=lado_ou, periodo="1H",
            prob=round(prob, 4), cuota=CUOTA_ALT_EST, cuota_est=True,
            cuota_justa=round(1 / prob, 2),
            implicita=round(1 / CUOTA_ALT_EST, 4),
            ventaja=round(prob - 1 / CUOTA_ALT_EST, 4),
        )
        if mejor_1h_tot is None or cand["prob"] > mejor_1h_tot["prob"]:
            mejor_1h_tot = cand
    if mejor_1h_tot:
        res.append(mejor_1h_tot)

    # 2) 1H Hándicap Alternativo (mejor entre Local y Visita)
    spr_1h_mkt = round(spr_mkt * 0.52 * 2) / 2
    m1_1h = proy["margen"] * 0.52
    m2_1h = ((proy["l5_h"] - proy["l5_a"]) + HCA_PTS / 2) * 0.52
    mejor_1h_hc = None
    for lado in ("home", "away"):
        es_home = lado == "home"
        h_mkt = spr_1h_mkt if es_home else -spr_1h_mkt
        h_alt = round((h_mkt + COLCHON_1H_HCAP) * 2) / 2
        _, pp1, _, pe1, _ = _prob_handicap_gauss(m1_1h, h_alt, SIGMA_MARGEN_1H, es_home=es_home)
        _, pp2, _, pe2, _ = _prob_handicap_gauss(m2_1h, h_alt, SIGMA_MARGEN_1H, es_home=es_home)
        prob = max(0.01, min(0.99, min(pe1, pe2)))
        cand = dict(
            tipo="1H Hándicap Alt.",
            seleccion=f"1H {g[lado]['nombre']} {h_alt:+.1f}",
            linea_alt=h_alt, equipo_lado=lado, periodo="1H",
            prob=round(prob, 4), p_push=round(pp1 if pe1 <= pe2 else pp2, 4),
            cuota=CUOTA_HCAP_ALT_EST, cuota_est=True,
            cuota_justa=round(1 / prob, 2),
            implicita=round(1 / CUOTA_HCAP_ALT_EST, 4),
            ventaja=round(prob - 1 / CUOTA_HCAP_ALT_EST, 4),
        )
        if mejor_1h_hc is None or cand["prob"] > mejor_1h_hc["prob"]:
            mejor_1h_hc = cand
    if mejor_1h_hc:
        res.append(mejor_1h_hc)

    # 3) 1Q Hándicap Alternativo (mejor entre Local y Visita)
    spr_1q_mkt = round(spr_mkt * 0.26 * 2) / 2
    m1_1q = proy["margen"] * 0.26
    m2_1q = ((proy["l5_h"] - proy["l5_a"]) + HCA_PTS / 2) * 0.26
    mejor_1q_hc = None
    for lado in ("home", "away"):
        es_home = lado == "home"
        h_mkt = spr_1q_mkt if es_home else -spr_1q_mkt
        h_alt = round((h_mkt + COLCHON_1Q_HCAP) * 2) / 2
        _, pp1, _, pe1, _ = _prob_handicap_gauss(m1_1q, h_alt, SIGMA_MARGEN_1Q, es_home=es_home)
        _, pp2, _, pe2, _ = _prob_handicap_gauss(m2_1q, h_alt, SIGMA_MARGEN_1Q, es_home=es_home)
        prob = max(0.01, min(0.99, min(pe1, pe2)))
        cand = dict(
            tipo="1Q Hándicap Alt.",
            seleccion=f"1Q {g[lado]['nombre']} {h_alt:+.1f}",
            linea_alt=h_alt, equipo_lado=lado, periodo="1Q",
            prob=round(prob, 4), p_push=round(pp1 if pe1 <= pe2 else pp2, 4),
            cuota=CUOTA_HCAP_ALT_EST, cuota_est=True,
            cuota_justa=round(1 / prob, 2),
            implicita=round(1 / CUOTA_HCAP_ALT_EST, 4),
            ventaja=round(prob - 1 / CUOTA_HCAP_ALT_EST, 4),
        )
        if mejor_1q_hc is None or cand["prob"] > mejor_1q_hc["prob"]:
            mejor_1q_hc = cand
    if mejor_1q_hc:
        res.append(mejor_1q_hc)

    return res


def verificar_correlacion_parley(patas):
    """Valida reglas anti-correlación entre patas de un parley.
    Devuelve lista de alertas (nivel 'BLOQUEO' o 'AVISO')."""
    alertas = []
    por_partido = {}
    for p in patas:
        por_partido.setdefault(p.get("partido", ""), []).append(p)
    for part, items in por_partido.items():
        if len(items) <= 1:
            continue
        mercados = [str(x.get("mercado") or x.get("tipo") or "") for x in items]
        tiene_lado = any("Ganador" in m for m in mercados)
        tiene_hcap = any("Hándicap" in m for m in mercados)
        tiene_prop_over = any(
            m.startswith("Prop ") and "UNDER" not in m and any(k in m for k in ("PUNTOS", "PRA", "P+R", "P+A"))
            for m in mercados
        )
        if tiene_lado and tiene_hcap:
            alertas.append(dict(
                nivel="BLOQUEO",
                partido=part,
                motivo="No combinar Ganador (P+) y Hándicap del mismo partido (correlación directa).",
            ))
        elif len([m for m in mercados if not m.startswith("Prop ")]) > 1:
            alertas.append(dict(
                nivel="BLOQUEO",
                partido=part,
                motivo="Máximo 1 mercado principal de partido por encuentro en el parley.",
            ))
        if tiene_hcap and tiene_prop_over:
            h_neg = any((x.get("linea_alt") or 0) <= -8.5 for x in items if "Hándicap" in str(x.get("mercado") or x.get("tipo") or ""))
            if h_neg:
                alertas.append(dict(
                    nivel="AVISO",
                    partido=part,
                    motivo="Hándicap favorito amplio + Over de jugador: riesgo de banca en 4Q (garbage time).",
                ))
    return alertas


def _poisson_ge(lam, k):
    """Probabilidad exacta P(X >= k) para X ~ Poisson(lam)."""
    if lam <= 0:
        return 0.0
    if k <= 0:
        return 1.0
    cdf = sum(exp(-lam) * (lam ** i) / factorial(i) for i in range(int(k)))
    return max(0.0, min(1.0, 1.0 - cdf))


def evaluar_lado(g, proy, cuotas_casa):
    fav_home = proy["margen"] >= 0
    t = g["home"] if fav_home else g["away"]
    p = N.cdf(abs(proy["margen"]) / SIGMA_MARGEN)
    cuota = cuotas_casa.get("ml_local" if fav_home else "ml_visita") or \
        (g["dk"]["ml_home"] if fav_home else g["dk"]["ml_away"])
    fuente = "casa" if cuotas_casa.get("ml_local" if fav_home else "ml_visita") else "DK"
    cuota = cuota or 1.0
    nvh, nva, vig = devig_ml(g["dk"].get("ml_home"), g["dk"].get("ml_away"))
    prob_novig = nvh if fav_home else nva
    return dict(seleccion=f"{t['nombre']} Ganador (P+)", prob=p, cuota=cuota, fuente=fuente,
                implicita=1 / cuota if cuota > 1 else 1, ventaja=p - (1 / cuota if cuota > 1 else 1),
                prob_novig=prob_novig, vig=vig)


def estado(tipo, linea_mercado, gtd, cuota, cuota_est=False, disc=None, prob=None):
    st = []
    if disc:
        st.append(disc)
    if tipo == "over" and linea_mercado is not None and linea_mercado <= LOW_LINE:
        st.append("BLOQUEADO POR LÍNEA BAJA <= 225.5")
    if tipo == "over" and prob is not None and prob < 0.68:
        st.append(f"AVISO OVER prob < 68% ({prob*100:.1f}%)")
    if gtd:
        st.append("EN CUARENTENA GTD (" + ", ".join(x["jugador"] for x in gtd[:4]) + ")")
    if cuota and not (ODDS_MIN <= cuota <= ODDS_MAX):
        st.append(f"AVISO cuota fuera de {ODDS_MIN}-{ODDS_MAX}")
    return " | ".join(st) if st else "LUZ VERDE"


def bloqueado(s):
    return "BLOQUEADO" in s or "CUARENTENA" in s


def sugerir_props(g, proy, mins, out_lst, gtd_lst, lg, sh=None, sa=None, b2b_h=False, b2b_a=False):
    """Player Props protegidos: OVER (PTS, REB, AST, R+A, PRA, P+R, P+A, TRIPLES Poisson, DOBLE-DOBLE) + UNDER."""
    from fuentes import ESPN_TO_BBREF_ABBR, norm
    spread = abs(g["dk"].get("spread_home") or 0)
    garbage_risk = spread >= 11.5
    fuera = {norm(x["jugador"]) for x in out_lst + gtd_lst}
    pace_f = proy["pace"] / lg["pace"]
    lg_3p = lg.get("opp_3p") or 0.36
    candidatos = []
    for side in ("home", "away"):
        abbr_espn = g[side]["abbr"]
        abbr_bb = ESPN_TO_BBREF_ABBR.get(abbr_espn, abbr_espn)
        opp_st = sa if side == "home" else sh
        def_f = (opp_st["drtg"] / lg["ortg"]) if (opp_st and lg.get("ortg")) else 1.0
        def_f = max(0.88, min(1.12, def_f))
        def_3p = (opp_st["opp_3p"] / lg_3p) if (opp_st and opp_st.get("opp_3p") and lg_3p) else 1.0
        def_3p = max(0.90, min(1.10, def_3p))
        es_b2b = b2b_h if side == "home" else b2b_a
        for n, p in mins.items():
            if p["equipo"] != abbr_bb or n in fuera or p["mpg"] < 28.0:
                continue
            ppg = p["ppg"] * pace_f * def_f * (0.97 if es_b2b else 1.0)
            rpg, apg = p["rpg"] * pace_f, p["apg"] * pace_f
            fg3 = (p.get("fg3") or 0.0) * pace_f * def_3p
            ra, pra = rpg + apg, ppg + rpg + apg
            pr_comb, pa_comb = ppg + rpg, ppg + apg
            base = dict(partido=g["partido"], hora=g["hora"], equipo=abbr_espn, jugador=p["nombre"],
                        cuota=1.55, cuarentena=bool(gtd_lst))
            f_txt = "Anti-Garbage Time (spread >=11.5)" if garbage_risk else "Minutos asegurados (duelo cerrado)"

            if rpg >= 7.0:
                ln = floor(rpg - 1.0) + 0.5
                pr = N.cdf((rpg - ln) / 3.2) - (0.03 if garbage_risk else 0.0)
                candidatos.append(dict(base, cat="REBOTES", prop=f"Over {ln} Rebotes",
                                       promedio=f"{p['rpg']:.1f} RPG ({p['mpg']:.1f}m)", prob=round(pr, 4), filtro=f_txt))
            if apg >= 5.5:
                ln = floor(apg - 0.8) + 0.5
                pr = N.cdf((apg - ln) / 2.5) - (0.03 if garbage_risk else 0.0)
                candidatos.append(dict(base, cat="ASISTENCIAS", prop=f"Over {ln} Asistencias",
                                       promedio=f"{p['apg']:.1f} APG ({p['mpg']:.1f}m)", prob=round(pr, 4), filtro=f_txt))
            if ra >= 11.5:
                ln = floor(ra - 1.5) + 0.5
                pr = N.cdf((ra - ln) / 4.0) - (0.03 if garbage_risk else 0.0)
                candidatos.append(dict(base, cat="R+A", prop=f"Over {ln} Reb + Ast",
                                       promedio=f"{p['rpg']+p['apg']:.1f} R+A ({p['mpg']:.1f}m)", prob=round(pr, 4), filtro=f_txt))
            if fg3 >= 2.2:
                k = max(1, floor(fg3 - 0.4))
                ln = k - 0.5
                pr = _poisson_ge(fg3, k) - (0.02 if garbage_risk else 0.0)
                candidatos.append(dict(base, cat="TRIPLES", prop=f"Over {ln} Triples (3PM)",
                                       promedio=f"{p.get('fg3', 0):.1f} 3PM · 3P×{def_3p:.2f}", prob=round(max(0.01, pr), 4), filtro="Modelo Poisson 3PM"))
            if not garbage_risk:
                if ppg >= 19.0:
                    ln = floor(ppg - 3.5) + 0.5
                    pr = N.cdf((ppg - ln) / 8.2)
                    candidatos.append(dict(base, cat="PUNTOS", prop=f"Over {ln} Puntos",
                                           promedio=f"{p['ppg']:.1f} PPG · def×{def_f:.2f}", prob=round(pr, 4), filtro=f_txt))
                if pr_comb >= 25.0:
                    ln = floor(pr_comb - 3.5) + 0.5
                    pr = N.cdf((pr_comb - ln) / 8.8)
                    candidatos.append(dict(base, cat="P+R", prop=f"Over {ln} Pts + Reb",
                                           promedio=f"{p['ppg']+p['rpg']:.1f} P+R · def×{def_f:.2f}", prob=round(pr, 4), filtro=f_txt))
                if pa_comb >= 24.0:
                    ln = floor(pa_comb - 3.5) + 0.5
                    pr = N.cdf((pa_comb - ln) / 8.5)
                    candidatos.append(dict(base, cat="P+A", prop=f"Over {ln} Pts + Ast",
                                           promedio=f"{p['ppg']+p['apg']:.1f} P+A · def×{def_f:.2f}", prob=round(pr, 4), filtro=f_txt))
                if pra >= 30.0:
                    ln = floor(pra - 4.0) + 0.5
                    pr = N.cdf((pra - ln) / 9.5)
                    candidatos.append(dict(base, cat="PRA", prop=f"Over {ln} PRA",
                                           promedio=f"{p['ppg']+p['rpg']+p['apg']:.1f} PRA · def×{def_f:.2f}", prob=round(pr, 4), filtro=f_txt))

            # Doble-Doble (PTS >= 10 y REB >= 10 o AST >= 10)
            if ppg >= 14.0 and (rpg >= 8.5 or apg >= 7.5):
                p_pts10 = N.cdf((ppg - 9.5) / 8.2)
                p_reb10 = N.cdf((rpg - 9.5) / 3.2) if rpg >= 7.0 else 0.0
                p_ast10 = N.cdf((apg - 9.5) / 2.5) if apg >= 6.5 else 0.0
                p_sec = max(p_reb10, p_ast10)
                p_dd = max(0.01, min(0.95, p_pts10 * p_sec + 0.02 - (0.04 if garbage_risk else 0.0)))
                if p_dd >= 0.58:
                    candidatos.append(dict(base, cat="DOBLE-DOBLE", prop="Doble-Doble Sí",
                                           promedio=f"{p['ppg']:.1f}P / {p['rpg']:.1f}R / {p['apg']:.1f}A",
                                           prob=round(p_dd, 4), filtro="Conjunta PTS+REB/AST"))

            # Props UNDER (valor en pace lento, defensa élite rival, B2B o riesgo de garbage time)
            escenario_under = (pace_f < 0.995) or (def_f <= 0.985) or es_b2b or garbage_risk
            if escenario_under and ppg >= 16.0:
                motivos_u = []
                if garbage_risk: motivos_u.append("riesgo banca 4Q")
                if es_b2b: motivos_u.append("B2B")
                if def_f <= 0.985: motivos_u.append(f"def×{def_f:.2f}")
                if pace_f < 0.995: motivos_u.append("pace lento")
                f_u = "UNDER · " + ", ".join(motivos_u)
                ln_u = ceil(ppg + 4.5) - 0.5
                pr_u = N.cdf((ln_u - ppg) / 8.2) + (0.02 if garbage_risk else 0.0)
                candidatos.append(dict(base, cat="PUNTOS UNDER", prop=f"Under {ln_u} Puntos",
                                       promedio=f"{p['ppg']:.1f} PPG · def×{def_f:.2f}",
                                       prob=round(min(0.95, pr_u), 4), filtro=f_u))
                if pra >= 26.0:
                    ln_pra_u = ceil(pra + 5.0) - 0.5
                    pr_pra_u = N.cdf((ln_pra_u - pra) / 9.5) + (0.02 if garbage_risk else 0.0)
                    candidatos.append(dict(base, cat="PRA UNDER", prop=f"Under {ln_pra_u} PRA",
                                           promedio=f"{p['ppg']+p['rpg']+p['apg']:.1f} PRA",
                                           prob=round(min(0.95, pr_pra_u), 4), filtro=f_u))
    candidatos.sort(key=lambda x: -x["prob"])
    return candidatos
