@echo off
cd /d "%~dp0"
python -m pip install -q -r requirements.txt
python -m streamlit run app_v2.py --server.address localhost --theme.base light --theme.primaryColor "#257de0" --server.maxUploadSize 500 --browser.gatherUsageStats false
pause
