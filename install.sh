#!/bin/sh
# Installs uv 0.11.23 if missing, then notostack from this clone, then runs notostack doctor.
set -eu

UV_VERSION=0.11.23
UV_INSTALLER_URL=https://astral.sh/uv/0.11.23/install.sh
UV_INSTALLER_SHA256=f2217f2fe451df47895a580143e2707b59c995186b47dfaa2e92b1aedf0dc764
LOCAL_BIN="$HOME/.local/bin"
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
SOURCE="${NOTOSTACK_SOURCE:-$SCRIPT_DIR}"

ASSUME_YES=0
DRY_RUN=0
UNINSTALL=0

usage() {
    cat <<'EOF'
Usage: sh install.sh [--yes] [--dry-run] [--uninstall]

  --yes        skip the confirmation prompt
  --dry-run    print every action without performing any
  --uninstall  remove the notostack tool (uv is left in place)

Set NOTOSTACK_SOURCE to install from a directory other than this clone.
EOF
}

say() {
    printf '%s\n' "$*"
}

die() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

parse_args() {
    for arg in "$@"; do
        case "$arg" in
            --yes) ASSUME_YES=1 ;;
            --dry-run) DRY_RUN=1 ;;
            --uninstall) UNINSTALL=1 ;;
            -h | --help) usage; exit 0 ;;
            *) die "unknown option: $arg" ;;
        esac
    done
}

find_uv() {
    if command -v uv >/dev/null 2>&1; then
        command -v uv
    elif [ -x "$LOCAL_BIN/uv" ]; then
        printf '%s\n' "$LOCAL_BIN/uv"
    fi
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d ' ' -f 1
    else
        shasum -a 256 "$1" | cut -d ' ' -f 1
    fi
}

require_tools() {
    command -v curl >/dev/null 2>&1 || die "curl is required"
    command -v sha256sum >/dev/null 2>&1 || command -v shasum >/dev/null 2>&1 \
        || die "sha256sum or shasum is required"
}

confirm() {
    if [ "$ASSUME_YES" -eq 1 ]; then
        return 0
    fi
    printf 'Proceed? [y/N] '
    answer=""
    read -r answer || answer=""
    answer=$(printf '%s' "$answer" | tr '[:upper:]' '[:lower:]')
    case "$answer" in
        y | yes) return 0 ;;
        *) return 1 ;;
    esac
}

path_hint() {
    say "Add uv and notostack to your PATH by adding this line to your shell profile:"
    say "  export PATH=\"$LOCAL_BIN:\$PATH\""
}

install_uv() {
    tmp_dir=$(mktemp -d)
    trap 'rm -rf "$tmp_dir"' EXIT
    installer="$tmp_dir/install.sh"
    curl -fsSL --proto '=https' --tlsv1.2 -o "$installer" "$UV_INSTALLER_URL" \
        || die "could not download the uv installer"
    actual=$(sha256_of "$installer")
    if [ "$actual" != "$UV_INSTALLER_SHA256" ]; then
        die "uv installer SHA-256 mismatch: expected $UV_INSTALLER_SHA256, got $actual"
    fi
    UV_NO_MODIFY_PATH=1 UV_INSTALL_DIR="$LOCAL_BIN" sh "$installer" \
        || die "uv installer failed"
}

plan_install() {
    if command -v uv >/dev/null 2>&1; then
        uv_step="uv is already on PATH; leave it unchanged"
    elif [ -x "$LOCAL_BIN/uv" ]; then
        uv_step="uv found at $LOCAL_BIN/uv but not on PATH; use it, do not reinstall"
    else
        uv_step="install uv $UV_VERSION from $UV_INSTALLER_URL (SHA-256 verified) into $LOCAL_BIN"
    fi
    say "Plan:"
    say "  1. $uv_step"
    say "  2. uv tool install --force \"$SOURCE\""
    say "  3. run notostack doctor"
    say "Network: uv fetches the build backend uv_build==$UV_VERSION from PyPI during step 2."
}

plan_uninstall() {
    say "Plan:"
    say "  1. uv tool uninstall notostack (if installed)"
    say "uv is left in place."
}

run_install() {
    if [ ! -f "$SOURCE/pyproject.toml" ]; then
        die "no pyproject.toml in source directory: $SOURCE"
    fi
    uv=$(find_uv || true)
    if [ -z "$uv" ]; then
        require_tools
        install_uv
        uv="$LOCAL_BIN/uv"
        path_hint
    elif ! command -v uv >/dev/null 2>&1; then
        path_hint
    fi
    "$uv" tool install --force "$SOURCE"
    tool_bin=$("$uv" tool dir --bin)
    say "Running notostack doctor:"
    if ! "$tool_bin/notostack" doctor; then
        die "notostack doctor reported FAIL"
    fi
}

run_uninstall() {
    uv=$(find_uv || true)
    if [ -z "$uv" ]; then
        say "notostack is not installed (uv not found)."
        exit 0
    fi
    "$uv" --version >/dev/null 2>&1 || die "uv could not be executed: $uv"
    listing=$("$uv" tool list 2>&1 || true)
    if ! printf '%s\n' "$listing" | grep -q '^notostack '; then
        say "notostack is not installed."
        exit 0
    fi
    "$uv" tool uninstall notostack
    say "notostack removed. uv was left in place."
}

main() {
    parse_args "$@"
    if [ "$UNINSTALL" -eq 1 ]; then
        plan_uninstall
    else
        plan_install
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        say "Dry run: nothing was changed."
        exit 0
    fi
    confirm || die "aborted; nothing was changed"
    if [ "$UNINSTALL" -eq 1 ]; then
        run_uninstall
    else
        run_install
    fi
}

main "$@"
