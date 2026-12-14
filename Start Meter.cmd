@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Meter - local demo
pushd "%~dp0" || goto extract
if not exist "compose.yaml" goto extract
if not exist "app\seed.py" goto extract

rem Keep the demo on the local Windows Docker engine.
set "PAYMENT_MODE=fixture"
set "DOCKER_CONTEXT="
set "DOCKER_HOST="
set "METER_LINUX=npipe:////./pipe/dockerDesktopLinuxEngine"
set "METER_DEFAULT=npipe:////./pipe/docker_engine"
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

echo [1/3] Checking Docker Desktop...
call :engine
if not errorlevel 1 goto ready
if not exist "%DESKTOP%" goto offline
echo Starting Docker Desktop. Complete any first-time prompts in Docker Desktop.
start "" "%DESKTOP%"
set /a attempts=0 >nul
:waitengine
timeout /t 3 /nobreak >nul
call :engine
if not errorlevel 1 goto ready
set /a attempts+=1 >nul
if %attempts% lss 60 goto waitengine
goto offline

:ready
if /i "%~1"=="--stop" goto stop
rem Only recommend switching modes if the server explicitly reports Windows.
set "METER_OS="
for /f "tokens=1" %%O in ('docker version --format "{{.Server.Os}}"') do set "METER_OS=%%O"
if defined METER_OS echo Docker server OS = %METER_OS%
if /i "%METER_OS%"=="windows" goto windows
if not defined METER_OS echo Docker did not report a server OS. Trying Compose.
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

rem Use Docker Desktop's local Linux engine if it is already available.
:engine
set "DOCKER_HOST=%METER_LINUX%"
docker info --format "{{.OSType}}" >nul 2>&1
if not errorlevel 1 exit /b 0
set "DOCKER_HOST=%METER_DEFAULT%"
docker info --format "{{.OSType}}" >nul 2>&1
if errorlevel 1 exit /b 1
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
echo Cannot connect to the local Docker engine.
docker version --format "{{.Server.Os}}"
echo Open Docker Desktop and wait for the engine to start. Then run Start Meter.cmd again.
goto problem
:windows
echo Docker is running Windows containers. This project uses Linux images.
echo Right-click the Docker whale icon near the Windows clock.
echo Choose "Switch to Linux containers..." and wait for Docker to restart.
echo Then run Start Meter.cmd again.
goto problem
:failed
echo Meter could not finish the requested action. See the Docker message above.
echo If port 3000 is already in use, close the application using it and try again.
:problem
pause
exit /b 1
