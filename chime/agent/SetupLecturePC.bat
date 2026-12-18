@echo off
rem ============================================================
rem  Set up the instructor PC (at the start of training, or
rem  when the instructor PC is replaced).
rem  Runs SetupLecturePC.ps1 (same folder) as administrator.
rem  Run it from the folder where lecture_pc.zip was extracted.
rem ============================================================
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','\"%~dp0SetupLecturePC.ps1\"'"
