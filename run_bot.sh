#!/bin/bash
# Wrapper script pour launchd — charge les variables d'environnement
source "$HOME/.zshrc" 2>/dev/null
cd /Users/kevin/myProjects/claude/polyBot
exec .venv/bin/python3 src/main.py
