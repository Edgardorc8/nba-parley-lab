"""Metadatos canónicos del sistema NBA Parley Lab."""
from infrastructure.db_guard import (
    BASE_DIR,
    DB_CANONICA,
    DEPORTE_ID,
    PUERTO_CANONICO,
    SISTEMA_ID,
    verificar_aislamiento_entorno,
    verificar_identidad_bd,
)

APP_VERSION = "1.2.0"

__all__ = [
    "APP_VERSION",
    "BASE_DIR",
    "DB_CANONICA",
    "DEPORTE_ID",
    "PUERTO_CANONICO",
    "SISTEMA_ID",
    "verificar_aislamiento_entorno",
    "verificar_identidad_bd",
]
