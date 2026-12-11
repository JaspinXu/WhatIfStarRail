@echo off
rem WhatIfStarRail / install or update from this folder. install.ps1 is UTF-8, read it as such.
set "WHATIF_SOURCE=%~dp0."
powershell -NoProfile -ExecutionPolicy Bypass -Command "iex ([IO.File]::ReadAllText('%~dp0install.ps1', [Text.Encoding]::UTF8))"
pause
