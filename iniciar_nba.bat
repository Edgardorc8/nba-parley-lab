@echo off
title NBA Parley Lab — Servidor Dedicado (Puerto 8000)
cd /d "%~dp0"
set PYTHONPATH=%~dp0
echo [NBA_PARLEY_LAB_V1] Iniciando servidor dedicado de Baloncesto en http://127.0.0.1:8000 ...
python -m uvicorn server:app --host 127.0.0.1 --port 8000
