#!/bin/bash
cd /home/alarmatory/Documents/Code/alarmatory/raspberryPi || exit 1
export DISPLAY=${DISPLAY:-:0}
export XAUTHORITY=${XAUTHORITY:-/home/alarmatory/.Xauthority}
pkill -f "python.*main.py" 2>/dev/null
pkill -f "python.*screen.py" 2>/dev/null
PY=$( [ -f venv/bin/python ] && echo ./venv/bin/python || echo python3 )
$PY -u main.py > /tmp/alarmatory_main.log 2>&1 &
MAIN_PID=$!
trap "kill $MAIN_PID 2>/dev/null" EXIT
sleep 1
$PY screen.py
