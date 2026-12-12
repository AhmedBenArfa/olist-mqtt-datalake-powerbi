@echo off
chcp 65001 >nul
setlocal EnableExtensions
rem ===========================================================================
rem  Installation du projet « Livraisons et commandes atypiques » sur un poste
rem  Windows. Double-cliquer sur ce fichier, à la racine du projet.
rem
rem  1. Python 3.13 (version utilisée pour figer requirements.txt)
rem  2. Environnement env\ : recréé s'il a été copié d'un autre poste
rem  3. Bibliothèques de requirements.txt
rem  4. config\config.json (copie de config.example.json si absent)
rem  5. Mosquitto (broker MQTT)
rem  6. Power BI Desktop
rem  7. Vérification du poste et chemin du projet écrit dans le rapport Power BI
rem
rem  Les logiciels sont installés avec winget ; Windows peut demander une
rem  autorisation d'administrateur pour Mosquitto et Power BI.
rem ===========================================================================
title Installation du projet Livraisons et commandes atypiques
cd /d "%~dp0"
echo Dossier du projet : %CD%
echo.

where winget >nul 2>nul
if errorlevel 1 (
    echo [ERREUR] winget est absent. Installer « App Installer » depuis le Microsoft Store,
    echo          puis relancer ce fichier.
    goto :echec
)

rem ---------------------------------------------------------------- 1. Python
echo [1/7] Python 3.13
call :trouver_python
if not defined PY (
    echo        Python 3.13 absent : installation avec winget...
    winget install --id Python.Python.3.13 -e --scope user --silent --accept-package-agreements --accept-source-agreements
    call :trouver_python
)
if not defined PY (
    echo [ERREUR] Python 3.13 introuvable après installation.
    echo          L'installer depuis python.org, puis relancer ce fichier.
    goto :echec
)
echo        OK : %PY%
echo.

rem ---------------------------------------------------- 2. Environnement env\
echo [2/7] Environnement Python env\
rem Un environnement copié d'un autre PC pointe vers le Python de ce PC : il ne
rem fonctionne pas ailleurs. On le teste et on le recrée s'il est inutilisable.
if exist "env\Scripts\python.exe" (
    "env\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)" >nul 2>nul
    if errorlevel 1 (
        echo        env\ inutilisable sur ce poste ^(copié d'un autre PC^) : suppression et recréation
        rmdir /s /q "env"
    )
)
if not exist "env\Scripts\python.exe" (
    "%PY%" -m venv env
    if errorlevel 1 (
        echo [ERREUR] Création de env\ impossible.
        goto :echec
    )
)
echo        OK
echo.

rem ------------------------------------------------------- 3. Bibliothèques
echo [3/7] Bibliothèques de requirements.txt
"env\Scripts\python.exe" -m pip install --upgrade pip --quiet
"env\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERREUR] Installation des bibliothèques impossible ^(connexion Internet ?^).
    goto :echec
)
echo        OK
echo.

rem --------------------------------------------------------- 4. Configuration
echo [4/7] Configuration
if not exist "config\config.json" (
    copy /y "config\config.example.json" "config\config.json" >nul
    echo        config\config.json créé à partir de config.example.json
) else (
    echo        config\config.json déjà présent
)
echo.

rem -------------------------------------------------------------- 5. Mosquitto
echo [5/7] Mosquitto
if not exist "%ProgramFiles%\mosquitto\mosquitto.exe" (
    echo        Mosquitto absent : installation avec winget ^(autorisation administrateur^)...
    winget install --id EclipseFoundation.Mosquitto -e --silent --accept-package-agreements --accept-source-agreements
)
if exist "%ProgramFiles%\mosquitto\mosquitto.exe" (
    echo        OK : %ProgramFiles%\mosquitto
) else (
    echo [ATTENTION] Mosquitto introuvable dans %ProgramFiles%\mosquitto : l'installer
    echo             depuis mosquitto.org. Le reste de l'installation continue.
)
echo.

rem ------------------------------------------------------------ 6. Power BI
echo [6/7] Power BI Desktop
call :trouver_powerbi
if not defined PBI (
    echo        Power BI Desktop absent : installation avec winget ^(plusieurs minutes^)...
    winget install --id Microsoft.PowerBI -e --silent --accept-package-agreements --accept-source-agreements
    call :trouver_powerbi
)
if defined PBI (
    echo        OK
) else (
    echo [ATTENTION] Power BI Desktop introuvable : l'installer depuis le Microsoft Store.
)
echo.

rem ------------------------------------------------------ 7. Vérification
echo [7/7] Vérification du poste
tasklist /FI "IMAGENAME eq PBIDesktop.exe" | find /I "PBIDesktop.exe" >nul
if not errorlevel 1 (
    echo        Power BI Desktop est ouvert : le fermer ^(en enregistrant^), puis
    pause
)
"env\Scripts\python.exe" scripts\outils\preparer_poste.py --config config\config.json
if errorlevel 1 goto :incomplet

echo.
echo ===========================================================================
echo  Installation terminée.
echo  - Rapport : ouvrir powerbi\LivraisonsAtypiques.pbip puis Accueil ^> Actualiser
echo  - Démonstration : docs\guide_demonstration.md
echo  - Au premier lancement de mosquitto.exe -p 1884, accepter l'accès réseau
echo    demandé par le pare-feu Windows.
echo ===========================================================================
pause
exit /b 0

:incomplet
echo.
echo [ATTENTION] Logiciels installés, mais des fichiers du projet manquent : voir le
echo             bilan ci-dessus.
pause
exit /b 1

:echec
echo.
echo Installation interrompue.
pause
exit /b 1

rem ---------------------------------------------------------------------------
:trouver_python
rem Cherche Python 3.13 : installation utilisateur, installation machine, lanceur py.
set "PY="
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY if exist "%ProgramFiles%\Python313\python.exe" set "PY=%ProgramFiles%\Python313\python.exe"
if not defined PY for /f "delims=" %%E in ('py -3.13 -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%E"
exit /b 0

:trouver_powerbi
rem Power BI Desktop : version installée (Program Files) ou version du Microsoft Store.
set "PBI="
if exist "%ProgramFiles%\Microsoft Power BI Desktop\bin\PBIDesktop.exe" set "PBI=1"
if not defined PBI (
    powershell -NoProfile -Command "if (Get-AppxPackage -Name Microsoft.MicrosoftPowerBIDesktop) { exit 0 } else { exit 1 }" >nul 2>nul
    if not errorlevel 1 set "PBI=1"
)
exit /b 0
