#!/bin/bash
# When worker 1 (pid 1418) finishes its blocks, render block 19 alongside worker 2 so both cores stay busy.
cd /home/user/Detailing-King-LLC-/lonely_town
while kill -0 1418 2>/dev/null; do sleep 20; done
echo "helper start $(date +%T)"
python3.13 blender_lonely.py .cache/plan.json --only 19 --placeholder 2>&1 | grep -E "SCENE_DONE|Error|Traceback"
echo "helper done $(date +%T)"
