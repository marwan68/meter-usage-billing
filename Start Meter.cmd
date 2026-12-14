@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Meter - local demo
pushd "%~dp0" || goto extract
if not exist "compose.yaml" goto extract
if not exist "app\seed.py" goto extract

rem Keep the demo on the local Windows Docker engine.
set "PAYMENT_MODE=fixture"
set "DOCKER_CONTEXT="
set "DOCKER_HOST=npipe:////./pipe/docker_engine"
set "COMPOSE_FILE=compose.yaml"
set "COMPOSE_PROJECT_NAME=flyrank-capstone-metering-billing"
set "DESKTOP=%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
if not exist "%DESKTOP%" set "DESKTOP=%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe"
if exist "%ProgramFiles%\Docker\Docker\resources\bin\docker.exe" set "PATH=%ProgramFiles%\Docker\Docker\resources\bin;%PATH%"
if exist "%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin\docker.exe" set "PATH=%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin;%PATH%"
where docker.exe >nul 2>&1
if errorlevel 1 goto missing
docker compose version
if errorlevel 1 goto missing
if /i "%~1"=="--stop" goto stop

echo [1/3] Checking Docker Desktop...
docker info --format "{{.OSType}}" >nul 2>&1
if not errorlevel 1 goto ready
if not exist "%DESKTOP%" goto offline
echo Starting Docker Desktop. Complete any first-time prompts in Docker Desktop.
start "" "%DESKTOP%"
set /a attempts=0 >nul
:waitengine
timeout /t 3 /nobreak >nul
docker info --format "{{.OSType}}" >nul 2>&1
if not errorlevel 1 goto ready
set /a attempts+=1 >nul
if %attempts% lss 60 goto waitengine
goto offline

:ready
docker info --format "{{.OSType}}" | findstr /ix "linux" >nul
if errorlevel 1 goto linux
echo [2/3] Starting Meter. The first run downloads the required packages.
docker compose up --build -d --wait
if errorlevel 1 goto failed
echo [3/3] Preparing Atlas Studio and Birch Labs...
docker compose exec -T api python -m app.seed
if errorlevel 1 goto failed
echo Meter is ready at http://127.0.0.1:3000/
start "" "http://127.0.0.1:3000/"
popd
exit /b 0

:stop
docker compose down
if errorlevel 1 goto failed
echo Meter stopped. The database is saved.
popd
exit /b 0

:extract
echo Right-click the downloaded ZIP and choose Extract All.
echo Then open the extracted folder and run Start Meter.cmd.
goto problem
:missing
echo Install or update Docker Desktop for Windows from https://www.docker.com/products/docker-desktop/
echo Open Docker Desktop, finish setup and then run Start Meter.cmd again.
goto problem
:offline
echo Open Docker Desktop and wait for the engine to start. Then run Start Meter.cmd again.
goto problem
:linux
echo Select Linux containers in Docker Desktop, then run Start Meter.cmd again.
goto problem
:failed
echo Meter could not finish the requested action. See the Docker message above.
echo If port 3000 is already in use, close the application using it and try again.
:problem
pause
exit /b 1
