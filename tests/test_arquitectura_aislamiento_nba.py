"""
Tests de Arquitectura en 4 Capas, Aislamiento NBA vs Fútbol y Estadísticas/Backend NBA.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from infrastructure.db_guard import (
    AislamientoVioladoError,
    DB_CANONICA,
    DEPORTE_ID,
    PUERTO_CANONICO,
    SISTEMA_ID,
    verificar_aislamiento_entorno,
    verificar_identidad_bd,
)
import main as P
import server


class TestArquitecturaAislamientoNBA(unittest.TestCase):
    def test_01_aislamiento_sys_path_y_identidad_bd(self):
        """Verifica limpieza de futbol-parley-lab en sys.path y bloqueo de BD cruzada."""
        ruta_intrusa = r"c:\Users\Usuario\Documents\futbol-parley-lab"
        sys.path.append(ruta_intrusa)
        info = verificar_aislamiento_entorno()
        self.assertTrue(info["ok"])
        self.assertEqual(info["sistema_id"], "NBA_PARLEY_LAB_V1")
        self.assertEqual(info["deporte"], "nba")
        self.assertEqual(info["puerto_canonico"], 8000)
        self.assertNotIn(ruta_intrusa, sys.path)

        # Rechazar cualquier ruta dentro de futbol-parley-lab
        with self.assertRaises(AislamientoVioladoError):
            verificar_identidad_bd(Path(ruta_intrusa) / "historial.db")

        # Rechazar una BD temporal sellada con FUTBOL_PARLEY_LAB_V3
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_db = Path(tmpdir) / "fake_futbol.db"
            conn = sqlite3.connect(str(fake_db))
            conn.execute(
                "CREATE TABLE config_operativa (clave TEXT PRIMARY KEY, valor TEXT NOT NULL, actualizado_en TEXT)"
            )
            conn.execute(
                "INSERT INTO config_operativa (clave, valor) VALUES ('sistema_id', 'FUTBOL_PARLEY_LAB_V3')"
            )
            conn.commit()
            conn.close()
            with self.assertRaises(AislamientoVioladoError):
                verificar_identidad_bd(fake_db)

    def test_02_paquetes_4_capas_y_endpoint_health(self):
        """Verifica los 4 paquetes de arquitectura y GET /api/health."""
        import api
        import domain
        import infrastructure
        import audit

        self.assertEqual(api.SISTEMA_ID, SISTEMA_ID)
        self.assertEqual(infrastructure.DEPORTE_ID, DEPORTE_ID)
        self.assertEqual(infrastructure.PUERTO_CANONICO, PUERTO_CANONICO)
        self.assertTrue(hasattr(domain, "_motor"))
        self.assertTrue(hasattr(audit, "_historial"))

        client = TestClient(server.app)
        r = client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["sistema_id"], "NBA_PARLEY_LAB_V1")
        self.assertEqual(data["deporte"], "nba")
        self.assertEqual(data["puerto_canonico"], 8000)
        self.assertTrue(data["aislamiento_ok"])
        self.assertGreaterEqual(data["total_picks"], 234)

    def test_03_estadisticas_historial_boletos_y_recuperacion_jornada(self):
        """Verifica que /api/historial, /api/boletos y analizar() en jornada cerrada funcionen."""
        client = TestClient(server.app)

        # 1. /api/historial devuelve métricas de backtesting completas
        rh = client.get("/api/historial")
        self.assertEqual(rh.status_code, 200)
        hdata = rh.json()
        self.assertGreaterEqual(hdata["total"], 234)
        self.assertGreaterEqual(hdata["ganadas"] + hdata["perdidas"], 190)
        self.assertIsNotNone(hdata["acierto"])
        self.assertIsNotNone(hdata["brier"])
        self.assertTrue(len(hdata["por_mercado"]) > 0)

        # 2. /api/boletos CRUD completo
        rb_create = client.post(
            "/api/boletos",
            json={
                "fecha": "2026-11-25",
                "autor": "TestAutorQA",
                "tipo": "Directa",
                "stake": 1.5,
                "cuota_total": 1.85,
                "nota": "Test unitario aislamiento NBA",
                "patas": [{"partido": "LAL @ PHX", "seleccion": "Under 238.5", "cuota": 1.85}],
            },
        )
        self.assertEqual(rb_create.status_code, 200)
        bid = rb_create.json()["id"]

        rb_patch = client.patch(f"/api/boletos/{bid}", json={"estado": "GANADA"})
        self.assertEqual(rb_patch.status_code, 200)
        self.assertEqual(rb_patch.json()["estado"], "GANADA")

        rb_list = client.get("/api/boletos")
        self.assertEqual(rb_list.status_code, 200)
        bdata = rb_list.json()
        self.assertIn("boletos", bdata)
        self.assertIn("por_autor", bdata)
        self.assertTrue(any(b["id"] == bid for b in bdata["boletos"]))

        rb_del = client.delete(f"/api/boletos/{bid}")
        self.assertEqual(rb_del.status_code, 200)

        # 3. Recuperación de cuotas y estadísticas de partidos en jornada ya finalizada (2026-11-25)
        res_25 = P.analizar(dt.date(2026, 11, 25), log=lambda *_: None)
        self.assertGreater(len(res_25["partidos"]), 0, "No debe devolver 0 partidos cuando ESPN retira odds del scoreboard")


if __name__ == "__main__":
    unittest.main()
