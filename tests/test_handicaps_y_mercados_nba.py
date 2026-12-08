"""Pruebas unitarias para Hándicaps, Escalera, Team Totals, 1H/1Q, Props ampliados y liquidación."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import excel as E
import historial as H
import motor as M


def _fixture_partido():
    g = dict(
        id="401999999",
        hora="08:00 PM",
        partido="LAL @ BOS",
        home=dict(id="2", abbr="BOS", nombre="Boston Celtics", logo="", record="45-15", rec_casa="26-4", rec_visita="19-11"),
        away=dict(id="13", abbr="LAL", nombre="Los Angeles Lakers", logo="", record="35-25", rec_casa="20-10", rec_visita="15-15"),
        dk=dict(
            total=228.5, total_open=227.0,
            spread_home=-6.5, spread_open=-6.0,
            spread_home_odds=1.91, spread_away_odds=1.91,
            ml_home=1.35, ml_away=3.20, ml_home_open=1.38,
        ),
    )
    sh = dict(ortg=120.5, drtg=110.2, pace=98.5, opp_efg=0.52, tov=12.0, drb=76.5, ppg=119.0, fta=22.0, opp_ppg=109.0, opp_fta=19.0, opp_3p=0.35)
    sa = dict(ortg=115.0, drtg=115.5, pace=99.5, opp_efg=0.54, tov=13.5, drb=74.0, ppg=114.0, fta=24.0, opp_ppg=115.0, opp_fta=21.0, opp_3p=0.37)
    lg = dict(ortg=115.0, drtg=115.0, pace=99.0, fta=22.0, opp_3p=0.36)
    l5h = [dict(fecha="2026-12-01", rival="MIA", cond="Local", pf=120, pa=108, pf48=120, pa48=108, ot=0)] * 5
    l5a = [dict(fecha="2026-12-01", rival="PHX", cond="Visita", pf=112, pa=114, pf48=112, pa48=114, ot=0)] * 5
    proy = M.proyectar(sh, sa, l5h, l5a, lg, b2b_h=False, b2b_a=True, out_h=0.0, out_a=1.5)
    return g, sh, sa, lg, l5h, l5a, proy


class TestHandicapsYMercadosNBA(unittest.TestCase):
    def test_01_handicap_estandar_alternativo_y_push(self):
        g, sh, sa, lg, _, _, proy = _fixture_partido()

        h_std = M.evaluar_handicap(g, "home", -6.5, proy, sh, sa, lg, alternativo=False, b2b_a=True)
        h_alt = M.evaluar_handicap(g, "home", -6.5, proy, sh, sa, lg, alternativo=True, b2b_a=True)

        self.assertEqual(h_std["linea_alt"], -6.5)
        self.assertEqual(h_alt["linea_alt"], -1.0)  # -6.5 + 5.5
        self.assertGreater(h_alt["prob"], h_std["prob"])
        self.assertGreater(h_alt["p_push"], 0.0, "Línea entera (-1.0) debe tener probabilidad de push > 0")
        self.assertEqual(h_std["p_push"], 0.0, "Línea de medio punto (-6.5) no tiene push")
        self.assertIsNotNone(h_std["prob_novig"])
        self.assertAlmostEqual(h_std["vig"], 0.0471, places=3)
        self.assertGreater(h_alt["cuota_justa"], 1.0)

    def test_02_escalera_handicaps_monotonica(self):
        g, sh, sa, lg, _, _, proy = _fixture_partido()
        esc = M.escalera_handicaps(g, proy, sh, sa, lg, b2b_a=True)
        self.assertIn("home", esc)
        self.assertIn("away", esc)
        self.assertEqual(len(esc["home"]), 5)
        probs_h = [r["prob"] for r in esc["home"]]
        self.assertEqual(probs_h, sorted(probs_h), "A mayor colchón debe subir la probabilidad")
        self.assertTrue(any(r["cumple_65"] for r in esc["home"]))

    def test_03_team_totals_y_periodos_1h_1q(self):
        g, sh, sa, lg, _, _, proy = _fixture_partido()
        tt_u = M.evaluar_team_total(g, "home", "under", proy, sh, sa, lg)
        tt_o = M.evaluar_team_total(g, "home", "over", proy, sh, sa, lg)
        self.assertTrue(0.01 <= tt_u["prob"] <= 0.99)
        self.assertTrue(0.01 <= tt_o["prob"] <= 0.99)
        self.assertIn("Boston Celtics", tt_u["seleccion"])

        pers = M.evaluar_periodos(g, proy, sh, sa, lg)
        tipos = {p["tipo"] for p in pers}
        self.assertEqual(tipos, {"1H Total Alt.", "1H Hándicap Alt.", "1Q Hándicap Alt."})
        for p in pers:
            self.assertTrue(0.01 <= p["prob"] <= 0.99)

    def test_04_props_ampliados_triples_doble_doble_y_under(self):
        g, sh, sa, lg, _, _, proy = _fixture_partido()
        mins = {
            "jayson tatum": dict(nombre="Jayson Tatum", mpg=36.0, gs_ratio=1.0, equipo="BOS", bpm=6.0, ppg=27.5, rpg=10.2, apg=5.8, fg3=3.4),
            "anthony davis": dict(nombre="Anthony Davis", mpg=35.0, gs_ratio=1.0, equipo="LAL", bpm=5.5, ppg=25.0, rpg=12.4, apg=3.5, fg3=0.6),
        }
        props = M.sugerir_props(g, proy, mins, [], [], lg, sh=sh, sa=sa, b2b_h=False, b2b_a=True)
        cats = {p["cat"] for p in props}
        self.assertIn("TRIPLES", cats)
        self.assertIn("P+R", cats)
        self.assertIn("P+A", cats)
        self.assertIn("DOBLE-DOBLE", cats)
        self.assertIn("PUNTOS UNDER", cats)
        self.assertIn("PRA UNDER", cats)

    def test_05_correlacion_parley(self):
        patas_bloqueo = [
            dict(partido="LAL @ BOS", tipo="Ganador (P+)", linea_alt=None),
            dict(partido="LAL @ BOS", tipo="Hándicap Alt. Local", linea_alt=-1.5),
        ]
        al1 = M.verificar_correlacion_parley(patas_bloqueo)
        self.assertTrue(any(a["nivel"] == "BLOQUEO" for a in al1))

        patas_aviso = [
            dict(partido="LAL @ BOS", tipo="Hándicap Alt. Local", linea_alt=-9.5),
            dict(partido="LAL @ BOS", mercado="Prop PUNTOS · Jayson Tatum", linea_alt=24.5),
        ]
        al2 = M.verificar_correlacion_parley(patas_aviso)
        self.assertTrue(any(a["nivel"] == "AVISO" for a in al2))

    def test_06_liquidacion_automatica_todos_los_mercados(self):
        """Prueba verificar_resultados() en BD temporal con Hándicap (incl. PUSH), Team Total, 1H/1Q y Props nuevos."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp_db = Path(tmpdir) / "test_nba.db"
            fake_sb = {
                "events": [{
                    "id": "401999999",
                    "competitions": [{
                        "status": {"type": {"completed": True}},
                        "competitors": [
                            {"homeAway": "home", "score": "115", "linescores": [{"value": 30}, {"value": 28}, {"value": 30}, {"value": 27}]},
                            {"homeAway": "away", "score": "109", "linescores": [{"value": 25}, {"value": 27}, {"value": 29}, {"value": 28}]},
                        ],
                    }],
                }]
            }
            fake_box = {
                "jayson tatum": dict(PTS=28, REB=11, AST=6, FG3M=4),
                "anthony davis": dict(PTS=20, REB=12, AST=3, FG3M=0),
            }
            with patch.object(H, "DB", tmp_db), \
                 patch.object(H.F, "http", return_value=fake_sb), \
                 patch.object(H, "_boxscore_stats", return_value=fake_box):
                c = H._conn()
                try:
                    picks_test = [
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "Hándicap Estándar", "Boston Celtics -6.0", 1.91, 0.55, -6.0, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "Hándicap Alt. Local", "Boston Celtics -1.5", 1.40, 0.72, -1.5, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "Total Equipo Local Alt.", "Boston Celtics Over 112.5", 1.42, 0.70, 112.5, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "1H Total Alt.", "1H Under 115.5", 1.42, 0.71, 115.5, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "1H Hándicap Alt.", "1H Boston Celtics -2.5", 1.40, 0.69, -2.5, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "1Q Hándicap Alt.", "1Q Boston Celtics -1.5", 1.40, 0.68, -1.5, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "Prop TRIPLES · Jayson Tatum", "Jayson Tatum — Over 2.5 Triples (3PM)", 1.55, 0.72, 2.5, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "Prop DOBLE-DOBLE · Jayson Tatum", "Jayson Tatum — Doble-Doble Sí", 1.55, 0.66, None, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                        ("2026-12-08", "401999999", "LAL @ BOS", "08:00 PM", "Prop PUNTOS UNDER · Anthony Davis", "Anthony Davis — Under 24.5 Puntos", 1.55, 0.68, 24.5, "Boston Celtics", "Los Angeles Lakers", "LUZ VERDE"),
                    ]
                    c.executemany(
                        """INSERT INTO picks (fecha, game_id, partido, hora, mercado, seleccion, cuota, prob_real,
                           linea_alt, home_nombre, away_nombre, estado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        picks_test,
                    )
                    c.commit()
                finally:
                    c.close()
                n_liq = H.verificar_resultados()
                self.assertEqual(n_liq, len(picks_test))
                conn = sqlite3.connect(str(tmp_db))
                res_map = dict(conn.execute("SELECT mercado, resultado FROM picks").fetchall())
                conn.close()
                self.assertEqual(res_map["Hándicap Estándar"], "PUSH")  # 115-109 = +6, -6.0 => 0
                self.assertEqual(res_map["Hándicap Alt. Local"], "GANADA")
                self.assertEqual(res_map["Total Equipo Local Alt."], "GANADA")
                self.assertEqual(res_map["1H Total Alt."], "GANADA")  # 30+28+25+27 = 110 < 115.5
                self.assertEqual(res_map["1H Hándicap Alt."], "GANADA")  # 58-52 = +6 > 2.5
                self.assertEqual(res_map["1Q Hándicap Alt."], "GANADA")  # 30-25 = +5 > 1.5
                self.assertEqual(res_map["Prop TRIPLES · Jayson Tatum"], "GANADA")
                self.assertEqual(res_map["Prop DOBLE-DOBLE · Jayson Tatum"], "GANADA")
                self.assertEqual(res_map["Prop PUNTOS UNDER · Anthony Davis"], "GANADA")

    def test_07_generar_excel_con_hoja_handicaps(self):
        g, sh, sa, lg, l5h, l5a, proy = _fixture_partido()
        h_alt = M.evaluar_handicap(g, "home", -6.5, proy, sh, sa, lg, alternativo=True)
        h_alt.update(tipo="Hándicap Alt. Local", estado="LUZ VERDE")
        t_u = M.evaluar_total("under", 228.5, proy, sh, sa, lg)
        t_u.update(tipo="Total Alt. UNDER", estado="LUZ VERDE")
        esc = M.escalera_handicaps(g, proy, sh, sa, lg)
        analisis = [dict(g=g, sh=sh, sa=sa, l5h=l5h, l5a=l5a, out=[], gtd=[], gtd_menor=[],
                         proy=proy, sel=[h_alt, t_u], props=[], escalera_hcap=esc, casa={}, cuarentena=False)]
        with tempfile.TemporaryDirectory() as tmpdir:
            out_xlsx = Path(tmpdir) / "test_nba.xlsx"
            E.generar_excel(analisis, "2026-12-08", lg, out_xlsx)
            self.assertTrue(out_xlsx.exists())
            from openpyxl import load_workbook
            wb = load_workbook(out_xlsx)
            self.assertIn("Handicaps_Escalera", wb.sheetnames)


if __name__ == "__main__":
    unittest.main()
