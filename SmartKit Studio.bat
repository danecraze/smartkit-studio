@echo off
rem Double-click to start SmartKit Studio. The first start installs the Python add-ons it needs.
cd /d "%~dp0"
python -c "import numpy, scipy, pedalboard, dawdreamer" 2>nul || (echo Installing add-ons, please wait... & python -m pip install --user numpy scipy pedalboard dawdreamer)
start "" pythonw smartkit_app.py
