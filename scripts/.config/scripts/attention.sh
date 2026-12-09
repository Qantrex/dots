#!/usr/bin/env bash
# The bar's tile for the attention sound (services/Scripts.qml runs `<name>.sh status|toggle`); the work is in
# ~/.local/bin/attention.
exec "$HOME/.local/bin/attention" "$@"
