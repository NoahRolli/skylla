#!/bin/bash
# Entfernt den Skylla-Hintergrunddienst.
LABEL="ch.noahrolli.skylla"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null && echo "Dienst gestoppt." || echo "Dienst lief nicht."
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
