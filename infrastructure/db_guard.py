"""
Guardia de Aislamiento de Entorno y Base de Datos — NBA Parley Lab v1.
Garantiza separación total (0 imports cruzados y 0 acceso cruzado a SQLite)
respecto a futbol-parley-lab.
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_CANONICA = (BASE_DIR / "historial.db").resolve()
SISTEMA_ID = "NBA_PARLEY_LAB_V1"
DEPORTE_ID = "nba"
PUERTO_CANONICO = 8000
REPO_PROHIBIDO_TOKEN = "futbol-parley-lab"


class AislamientoVioladoError(RuntimeError):
    """Excepción crítica cuando se detecta contaminación entre Fútbol y NBA."""


def verificar_aislamiento_entorno() -> dict:
    """
    1. Limpia de sys.path cualquier ruta que apunte a futbol-parley-lab.
    2. Asegura que BASE_DIR esté en la posición 0 de sys.path.
    3. Verifica que ningún módulo cargado provenga de futbol-parley-lab.
    """
    base_str = str(BASE_DIR)
    rutas_removidas: list[str] = []
    nuevo_path: list[str] = []
    for p in sys.path:
        p_norm = os.path.normcase(os.path.abspath(p)) if p else ""
        if REPO_PROHIBIDO_TOKEN in p_norm:
            rutas_removidas.append(p)
        else:
            nuevo_path.append(p)
    if base_str not in nuevo_path:
        nuevo_path.insert(0, base_str)
    elif nuevo_path[0] != base_str:
        nuevo_path.remove(base_str)
        nuevo_path.insert(0, base_str)
    sys.path[:] = nuevo_path

    modulos_contaminados: list[str] = []
    for mod_name, mod in list(sys.modules.items()):
        mod_file = getattr(mod, "__file__", None)
        if mod_file and REPO_PROHIBIDO_TOKEN in os.path.normcase(str(mod_file)):
            modulos_contaminados.append(f"{mod_name} -> {mod_file}")

    if modulos_contaminados:
        raise AislamientoVioladoError(
            f"[CRÍTICO] Módulos de '{REPO_PROHIBIDO_TOKEN}' detectados en memoria de NBA: "
            + "; ".join(modulos_contaminados)
        )

    return {
        "ok": True,
        "sistema_id": SISTEMA_ID,
        "deporte": DEPORTE_ID,
        "puerto_canonico": PUERTO_CANONICO,
        "base_dir": base_str,
        "db_canonica": str(DB_CANONICA),
        "rutas_removidas": rutas_removidas,
    }


def verificar_identidad_bd(db_path: Path | str | None = None) -> dict:
    """
    Valida que la base de datos pertenezca exclusivamente a NBA_PARLEY_LAB_V1
    y que su ruta no esté dentro de futbol-parley-lab.
    Sella config_operativa con sistema_id='NBA_PARLEY_LAB_V1' y deporte='nba'.
    """
    target = Path(db_path).resolve() if db_path is not None else DB_CANONICA
    target_norm = os.path.normcase(str(target))

    if REPO_PROHIBIDO_TOKEN in target_norm:
        raise AislamientoVioladoError(
            f"[CRÍTICO] Intento bloqueado de conectar NBA a base de datos de Fútbol: {target}"
        )

    conn = sqlite3.connect(str(target), timeout=15)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS config_operativa (
                clave TEXT PRIMARY KEY,
                valor TEXT NOT NULL,
                actualizado_en TEXT DEFAULT (datetime('now'))
            )
            """
        )
        row_sis = conn.execute(
            "SELECT valor FROM config_operativa WHERE clave = 'sistema_id'"
        ).fetchone()
        if row_sis and row_sis[0] != SISTEMA_ID:
            raise AislamientoVioladoError(
                f"[CRÍTICO] Base de datos {target} pertenece a '{row_sis[0]}', "
                f"no a '{SISTEMA_ID}'."
            )

        row_dep = conn.execute(
            "SELECT valor FROM config_operativa WHERE clave = 'deporte'"
        ).fetchone()
        if row_dep and row_dep[0] != DEPORTE_ID:
            raise AislamientoVioladoError(
                f"[CRÍTICO] Base de datos {target} tiene deporte='{row_dep[0]}', "
                f"esperado='{DEPORTE_ID}'."
            )

        conn.execute(
            "INSERT OR REPLACE INTO config_operativa (clave, valor, actualizado_en) "
            "VALUES ('sistema_id', ?, datetime('now'))",
            (SISTEMA_ID,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO config_operativa (clave, valor, actualizado_en) "
            "VALUES ('deporte', ?, datetime('now'))",
            (DEPORTE_ID,),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "sistema_id": SISTEMA_ID,
        "deporte": DEPORTE_ID,
        "db_path": str(target),
    }
