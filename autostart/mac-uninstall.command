#!/bin/bash
# Desk Remote - wyłączenie autostartu na macOS
LABEL="com.deskremote.server"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "✅ Autostart wyłączony, serwer zatrzymany."
read -r -p "Enter, aby zamknąć..." _
