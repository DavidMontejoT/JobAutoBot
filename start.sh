#!/bin/bash
cd "$(dirname "$0")"
echo "🤖 Iniciando Job AutoBot..."
echo "🌐 Abre tu navegador en: http://localhost:8000"
echo ""
python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
