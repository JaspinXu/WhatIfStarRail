@echo off
rem WhatIfStarRail / install or update from this folder. install.ps1 is UTF-8, read it as such.
set "WHATIF_SOURCE=%~dp0."
set "WHATIF_SCRIPT=%~dp0install.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -Command "iex ([IO.File]::ReadAllText($env:WHATIF_SCRIPT, [Text.Encoding]::UTF8))"
pause
