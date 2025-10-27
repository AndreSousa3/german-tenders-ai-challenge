#!/bin/bash

PROJECT_PATH="/Users/andresousa/Developer/AI-Challenge"
PYTHON_EXEC="$PROJECT_PATH/venv/bin/python"
LOG_FILE="$PROJECT_PATH/cron.log"
COMMAND_TO_RUN="$PYTHON_EXEC -m backend.cli fetch-tenders"
CRON_JOB="0 1 * * * cd $PROJECT_PATH && $COMMAND_TO_RUN >> $LOG_FILE 2>&1"

(crontab -l 2>/dev/null | grep -v -F "$COMMAND_TO_RUN") | { cat; echo "$CRON_JOB"; } | crontab -

echo "✅ Cron job for 1:00 AM configured."
echo "To view: crontab -l"
