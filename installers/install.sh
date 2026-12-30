#!/bin/sh
# Installs RoleRadar on a Mac, for your user account only and without an administrator password.
# Running it again repairs the program. Your data stays as it is.
set -eu

VERSION="@VERSION@"
FILES="${ROLERADAR_FILES:-https://github.com/rohan-hulage/RoleRadar/releases/download/v$VERSION}"

fail() {
    echo "RoleRadar was not installed: $1" >&2
    exit 1
}

# This script arrives through a pipe, so your answer has to come from the terminal itself.
# It gives "on" or "off", or nothing if nobody is there to answer.
on_or_off() {
    (: </dev/tty) 2>/dev/null || return 0
    printf '%s [y/N] ' "$1" >/dev/tty
    read -r reply </dev/tty || return 0
    case "$reply" in [yY]*) echo on ;; *) echo off ;; esac
}

# In a function, so that nothing runs if the download of this script stops halfway.
main() {
    [ "$(uname)" = "Darwin" ] || fail "this line is for a Mac. There is another one for Windows."
    echo "This installs RoleRadar $VERSION. It needs about 700 MB, and can take a few minutes."
    if [ ! -d "/Applications/Google Chrome.app" ] && [ ! -d "$HOME/Applications/Google Chrome.app" ]; then
        echo "Google Chrome was not found. RoleRadar needs it to fill in application forms: https://www.google.com/chrome/"
    fi
    at_login="$(on_or_off "Should RoleRadar start by itself whenever you log in?")"

    known="$PATH" # The folders that your terminal already knows.
    PATH="$HOME/.local/bin:$PATH"
    if ! command -v uv >/dev/null; then
        echo "Getting uv, the program that installs RoleRadar and Python."
        script="$(mktemp)"
        curl -LsSf "https://astral.sh/uv/@UV@/install.sh" -o "$script" || fail "uv could not be downloaded. Check your internet connection."
        sh "$script" || fail "uv could not be installed. The reason is above."
        rm -f "$script"
    fi

    program="$(uv tool dir --bin)/roleradar"
    if [ -x "$program" ]; then "$program" stop || true; fi
    uv tool install --force --managed-python --python "@PYTHON@" --constraints "$FILES/libraries.txt" \
        "$FILES/roleradar-$VERSION-py3-none-any.whl" || fail "the reason is above. You can paste the same line again."
    PATH="$known" "$(command -v uv)" tool update-shell || true # So that a new terminal window knows the command.
    "$program" start || fail "it is installed, but it did not start. The reason is above."
    if [ -n "$at_login" ]; then "$program" at-login "$at_login"; fi
    echo "Later, open a new terminal window to use: roleradar start, stop, status, update or remove"
}

main
