@echo off
rem ============================================================
rem  Run this when handing over the instructor PC to another
rem  instructor in the middle of the day.
rem  Runs StopLecture.ps1 (same folder) as administrator.
rem ============================================================
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','\"%~dp0StopLecture.ps1\"'"
