@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo WDTGWBC porneste... (inchide fereastra asta ca sa opresti aplicatia)
if not exist profile_data.py copy profile_data.example.py profile_data.py >nul
python pornire.py
pause
