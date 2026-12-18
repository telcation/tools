@echo off
rem ============================================================
rem  Remove the instructor PC settings (at the end of training,
rem  or when handing back a replaced instructor PC).
rem  Restores the state recorded by SetupLecturePC.ps1.
rem  Runs RemoveLecturePC.ps1 (same folder) as administrator.
rem ============================================================
rem Start outside C:\LecturePC so that the folder can be deleted.
cd /d "%SystemRoot%"
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','\"%~dp0RemoveLecturePC.ps1\"'"
