@echo off
title Stop ASONE
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop_asone.ps1"
