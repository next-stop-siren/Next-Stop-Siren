# Bootstrap-safe readers: no Node or Python is needed to locate those tools.
b71_version() {
  awk -F '|' -v t="$2" '$2==t {
    if (found && version != $3) { bad=1 }
    found=1; version=$3
  } END {
    if (!found || bad || version !~ /^[0-9]+[.][0-9]+[.][0-9]+$/) { exit 2 }
    print version
  }' "$1/scripts/host-tools.manifest"
}
b71_executable() {
  case "$1:$2" in
    node:win-*) printf 'node.exe' ;;
    node:*) printf 'bin/node' ;;
    python:win-*) printf 'python/python.exe' ;;
    python:*) printf 'python/bin/python%s' "$(printf '%s' "$3" | cut -d . -f 1,2)" ;;
    uv:win-*) printf 'uv.exe' ;;
    uv:*) printf 'uv' ;;
  esac
}
b71_tool_path() {
  version=$(b71_version "$1" "$2") || return
  printf '%s/.cache/host-tools/%s-%s-%s/%s' "$1" "$2" "$version" "$3" "$(b71_executable "$2" "$3" "$version")"
}
