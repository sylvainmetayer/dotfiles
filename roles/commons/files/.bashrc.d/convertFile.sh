#!/usr/bin/env bash

# convert a file to UTF-8

convertFile() {
    if iconv -f UTF-8 -t UTF-8 "${1}" >/dev/null 2>&1; then
        echo "Déjà en UTF-8 : ${1}"
        return 0
    fi
    # The original is replaced only by a complete conversion.
    iconv -f ISO-8859-1 -t UTF-8 "${1}" -o "${1}.utf8" && mv "${1}.utf8" "${1}"
}
