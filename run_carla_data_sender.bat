@echo off
echo This script will run the CARLA data sender with the proper Python path
echo Make sure CARLA is already running

:: Set this to your CARLA Python API location
set CARLA_PYTHON_API=D:\CARLA\WindowsNoEditor\PythonAPI\carla\dist\carla-0.9.12-py3.7-win-amd64.egg
:: Add the CARLA Python API to the Python path and run the script
set PYTHONPATH=%PYTHONPATH%;%CARLA_PYTHON_API%
python carla_data_sender.py

pause