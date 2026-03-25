@echo off
:: run_weekly.bat — Weekly CFP Monitor pipeline (Windows)
::
:: Usage:
::   scripts\run_weekly.bat
::   scripts\run_weekly.bat --force       (re-fetch all sources)
::   scripts\run_weekly.bat --notify      (send Slack/email after scrape)
::
:: Schedule via Windows Task Scheduler:
::   Action: Start a program
::   Program/script: C:\Users\jlxle\cfp-monitor\scripts\run_weekly.bat
::   Start in: C:\Users\jlxle\cfp-monitor
::   Trigger: Weekly, Monday 07:00

:: Move to project root (parent of this script's directory)
cd /d "%~dp0.."

echo ============================================================
echo  CFP Monitor -- Weekly Run  %DATE% %TIME%
echo ============================================================

:: Activate virtual environment if present
if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
) else if exist "venv\Scripts\activate.bat" (
    call "venv\Scripts\activate.bat"
)

:: Parse optional flags
set SCRAPE_ARGS=
:parse_args
if "%~1"=="--force"   set SCRAPE_ARGS=%SCRAPE_ARGS% --force   & shift & goto parse_args
if "%~1"=="--notify"  set SCRAPE_ARGS=%SCRAPE_ARGS% --notify  & shift & goto parse_args
if "%~1"=="--verbose" set SCRAPE_ARGS=%SCRAPE_ARGS% --verbose & shift & goto parse_args

echo [1/4] Scraping...
python -m src.main scrape %SCRAPE_ARGS%
if errorlevel 1 goto error

echo [2/4] Marking expired records...
python -m src.main expire
if errorlevel 1 goto error

echo [3/4] Exporting CSV + JSON...
python -m src.main export
if errorlevel 1 goto error

echo [4/4] Generating Markdown summary...
python -m src.main summary
if errorlevel 1 goto error

echo.
echo Done. Outputs written to outputs\
echo   -^> outputs\latest_cfps.csv
echo   -^> outputs\latest_cfps.json
echo   -^> outputs\weekly_summary.md
goto end

:error
echo ERROR: CFP Monitor pipeline failed (exit code %errorlevel%).
exit /b 1

:end
