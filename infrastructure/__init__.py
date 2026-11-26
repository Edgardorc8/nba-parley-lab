"""Capa de Infraestructura NBA — Persistencia SQLite, guardia de aislamiento y clientes ESPN/Odds."""
from infrastructure.db_guard import (
    AislamientoVioladoError,
    BASE_DIR,
    DB_CANONICA,
    DEPORTE_ID,
    PUERTO_CANONICO,
    SISTEMA_ID,
    verificar_aislamiento_entorno,
    verificar_identidad_bd,
)

__all__ = [
    "AislamientoVioladoError",
    "BASE_DIR",
    "DB_CANONICA",
    "DEPORTE_ID",
    "PUERTO_CANONICO",
    "SISTEMA_ID",
    "verificar_aislamiento_entorno",
    "verificar_identidad_bd",
]
