#!/usr/bin/env bash

# Kill a process with a partial name.

kill_me() {
    if [ $# -ne 1 ]; then
        echo "Usage : kill_me process"; return 1
    fi
    
    process=$1
    # shellcheck disable=SC2009
    kill -9 "$(ps -aux | grep "$process" | grep -v grep | xargs | cut -d" " -f 2)"
}