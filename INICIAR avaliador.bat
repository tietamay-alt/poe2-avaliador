@echo off
rem Abre o PoE2 avaliador (precisa do Python 3.10+ instalado: https://www.python.org/downloads/ - marque "Add Python to PATH")
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw avaliador.py & exit /b)
where python >nul 2>nul && (start "" python avaliador.py & exit /b)
echo Python nao encontrado. Instale em https://www.python.org/downloads/ (marque "Add Python to PATH") e abra de novo.
pause
