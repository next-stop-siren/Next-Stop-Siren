#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "${1:-}" in
  setup) ./bootstrap.sh ;;
  frontend-setup) ./bootstrap.sh --frontend ;;
esac
case $(uname -m) in arm64) arch=arm64 ;; x86_64) arch=x64 ;; *) arch=unsupported ;; esac
root=$(pwd -P)
. "$root/scripts/toolchain.sh"
tools_dir="$root/.cache/host-tools"
node_path=$(b71_tool_path "$root" node "darwin-$arch")
python_path=$(b71_tool_path "$root" python "darwin-$arch")
uv_path=$(b71_tool_path "$root" uv "darwin-$arch")
if [ -z "${B71_NODE:-}" ] && [ -x "$node_path" ]; then
  B71_NODE="$node_path"; export B71_NODE
fi
if [ -z "${B71_NPM:-}" ] && [ -n "${B71_NODE:-}" ] && [ -f "$(dirname "$B71_NODE")/npm" ]; then
  B71_NPM="$(dirname "$B71_NODE")/npm"; export B71_NPM
fi
# Route frontend commands before resolving any Python or backend tools.
case "${1:-}" in
  frontend-*)
    node_command=${B71_NODE:-node}
    exec "$node_command" scripts/frontend.mjs "$@" ;;
esac
if [ -z "${B71_UV:-}" ] && [ -x "$uv_path" ]; then
  B71_UV="$uv_path"; export B71_UV
fi
if [ -z "${B71_PYTHON:-}" ] && [ -x "$python_path" ]; then
  B71_PYTHON="$python_path"; export B71_PYTHON
fi
if [ -n "${B71_NODE:-}" ]; then PATH="$(dirname "$B71_NODE"):$PATH"; export PATH; fi
if [ -z "${UV_CACHE_DIR:-}" ]; then UV_CACHE_DIR="$tools_dir/uv-cache"; export UV_CACHE_DIR; fi
if [ -n "${B71_PYTHON:-}" ]; then
  exec "$B71_PYTHON" scripts/local.py "$@"
fi
python_minor=$(b71_version "$root" python | cut -d . -f 1,2)
exec "python$python_minor" scripts/local.py "$@"
