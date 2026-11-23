#!/bin/sh
# Install the link-cut helper for the rig (docs/06, "Cutting the link").
#
#   sudo scripts/install_fo_link.sh [user]       default user: the one running sudo
#
# Copies scripts/fo-link.sh to /usr/local/sbin/fo-link, owned by root and writable only by
# root, and allows exactly that path through /etc/sudoers.d/fo-link without a password. The
# rule names the root-owned copy, never the script in the checkout: anything that can edit
# the checkout could otherwise run as root. Run again after changing fo-link.sh;
# scripts/check_env.sh reports a stale copy.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
DEST=/usr/local/sbin/fo-link
RULE=/etc/sudoers.d/fo-link
USER_NAME=${1:-${SUDO_USER:-}}

if [ "$(id -u)" != 0 ]; then
    echo "run as root: sudo $0 $*" >&2
    exit 1
fi
if [ -z "$USER_NAME" ] || ! id "$USER_NAME" >/dev/null 2>&1; then
    echo "usage: sudo $0 [user]  (no such user: '$USER_NAME')" >&2
    exit 2
fi

install -o root -g root -m 0755 "$HERE/fo-link.sh" "$DEST"

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
printf '# hover rig: cut and restore the link between the QEMU nodes (docs/06).\n%s ALL=(root) NOPASSWD: %s\n' \
    "$USER_NAME" "$DEST" >"$tmp"
visudo -cqf "$tmp"
install -o root -g root -m 0440 "$tmp" "$RULE"
echo "installed $DEST and $RULE for $USER_NAME"
