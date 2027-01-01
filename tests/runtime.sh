#!/bin/sh
# Exercise both production entry points without any executable search path.
set -eu
bin="$(pwd -P)/bin/bloodmem"
os=$(uname -s)
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
cd "$dir"
trace() {
    name=$1
    shift
    if [ "$os" = Darwin ]; then
        # macOS has no strace. Do not require root or disable SIP to run tests.
        PATH=/nonexistent "$bin" db "$@"
        return
    fi
    strace -f -e trace=execve,execveat -o "$name.trace" -E PATH=/nonexistent "$bin" db "$@"
    test "$(grep -c 'execve' "$name.trace")" = 1
    grep -F "$bin" "$name.trace" >/dev/null
}
trace start mem_session_start '{"id":"s","project":"p"}'
trace save mem_save '{"session_id":"s","project":"p","title":"probe","content":"São Paulo"}'
trace stdio mcp >response <<'REQ'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"mem_search","arguments":{"query":"sao","project":"p"}}}
REQ
grep -F 'São Paulo' response >/dev/null
if [ "$os" = Darwin ]; then
    test "$(uname -m)" = arm64
    lipo "$bin" -verify_arch arm64
    otool -L "$bin" > deps
    grep 'libsqlite3' deps
    grep 'libutf8proc' deps
    echo 'CLI and MCP: arm64, write and accent-insensitive search passed with PATH disabled'
    exit 0
fi
ldd "$bin" | grep -E 'lib(sqlite3|utf8proc)'
linked_sqlite() {
    ldd "$1" | awk '/libsqlite3[.]so/ { print $3; exit }'
}
lib=$(linked_sqlite "$bin")
test -n "$lib"
test "$lib" = "$(linked_sqlite "$(command -v sqlite3)")"
sqlite3 db "select sqlite_version(),sqlite_compileoption_used('ENABLE_FTS5'); select sql from sqlite_master where name='observations_fts';"
echo 'CLI and MCP: no child executables'
