@echo off
REM Double-click to start the graphical interface (Windows, after: conda env create -f environment.yml)
call conda activate climpipe
cd /d "%~dp0"
streamlit run app\Home.py
pause
