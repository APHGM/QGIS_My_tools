@echo off
rem Run a script with QGIS's own Python, headless (no QGIS window). Usage: tools\run_qgis_python.bat script.py [args]
call "C:\Program Files\QGIS 4.4.0\bin\o4w_env.bat"
set QGIS_PREFIX_PATH=C:\Program Files\QGIS 4.4.0\apps\qgis
set PATH=%QGIS_PREFIX_PATH%\bin;%PATH%
set PYTHONPATH=%QGIS_PREFIX_PATH%\python
set PATH=C:\Program Files\QGIS 4.4.0\apps\Qt6\bin;C:\Program Files\QGIS 4.4.0\bin;%PATH%
set QT_PLUGIN_PATH=C:\Program Files\QGIS 4.4.0\apps\Qt6\plugins
set QT_QPA_PLATFORM=offscreen
"C:\Program Files\QGIS 4.4.0\apps\Python312\python.exe" %*
