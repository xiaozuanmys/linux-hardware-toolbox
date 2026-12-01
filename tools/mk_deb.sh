#!/usr/bin/env bash
# 打 .deb 安装包（不依赖 debhelper/fakeroot，只要 dpkg-deb ≥ 1.20）。
# 用法: bash tools/mk_deb.sh            → 在当前用户 TMPDIR 生成 linux-hardware-toolbox_<版本>_all.deb
# 装:   sudo dpkg -i linux-hardware-toolbox_*_all.deb   （或 scp 到目标机后 apt install ./xxx.deb）
set -euo pipefail
cd "$(dirname "$0")/.."

PKG=linux-hardware-toolbox
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' toolbox/version.py)
[ -n "$VERSION" ] || { echo "取不到版本号（toolbox/version.py 的 VERSION）"; exit 1; }
BUILD=${TMPDIR:-/tmp}/$PKG-deb.$$
OUT=${TMPDIR:-/tmp}/${PKG}_${VERSION}_all.deb
rm -rf "$BUILD"; mkdir -p "$BUILD/DEBIAN" "$BUILD/opt/$PKG" "$BUILD/usr/bin" "$BUILD/usr/share/applications"

# ---- 载荷：源码（tools 只带运行必需的，测试/开发脚本不进 deb）----
tar -cf - toolbox requirements.txt | tar -xf - -C "$BUILD/opt/$PKG"
cp tools/hip_burn.cu "$BUILD/opt/$PKG/tools/" 2>/dev/null || { mkdir -p "$BUILD/opt/$PKG/tools"; cp tools/hip_burn.cu "$BUILD/opt/$PKG/tools/"; }

# ---- 入口命令：venv 放用户状态目录，多用户共用安装、互不干扰，postinst 不需要联网 ----
cat > "$BUILD/usr/bin/$PKG" <<'EOF'
#!/usr/bin/env bash
# Linux 硬件工具箱（deb 版入口）：首次运行自建用户级 venv 并装 PySide6
APPDIR=/opt/linux-hardware-toolbox
VENV="${XDG_STATE_HOME:-$HOME/.local/state}/linux-hardware-toolbox/venv"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ]; then
  for w in "$XDG_RUNTIME_DIR"/wayland-*; do
    [ -S "$w" ] && export WAYLAND_DISPLAY="$(basename "$w")" && break
  done
fi
[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "$XDG_RUNTIME_DIR/bus" ] \
  && export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
if ! "$VENV/bin/python" -c "import PySide6" >/dev/null 2>&1; then
  echo "[首次运行] 创建虚拟环境并安装 PySide6（约 1-2 分钟）…"
  [ -x "$VENV/bin/python" ] || python3 -m venv "$VENV" \
    || { echo "缺 python3-venv：sudo apt install -y python3-venv"; exit 1; }
  "$VENV/bin/pip" install -q --upgrade pip
  "$VENV/bin/pip" install -q PySide6
fi
export PYTHONPATH="$APPDIR${PYTHONPATH:+:$PYTHONPATH}"
exec "$VENV/bin/python" -m toolbox.gui.app "$@"
EOF
chmod 755 "$BUILD/usr/bin/$PKG"

# ---- 应用菜单入口（deb 的标准做法：装完在应用列表/概览里直接能搜到）----
cat > "$BUILD/usr/share/applications/$PKG.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Linux Hardware Toolbox
Name[zh_CN]=Linux 硬件工具箱
Comment=Hardware inspection, burn-in with live curves, benchmarks
Comment[zh_CN]=硬件检测 / 烤机曲线 / 基准测试 / 工具探测
Exec=linux-hardware-toolbox
Icon=utilities-system-monitor
Categories=System;Monitor;Qt;
Terminal=false
EOF

cat > "$BUILD/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Architecture: all
Maintainer: xiaozuanmys <xiaozuanmys@users.noreply.github.com>
Depends: python3, python3-venv
Recommends: stress-ng, sysbench, fio, smartmontools, nvme-cli
Description: Linux hardware toolbox (inspection / burn-in / benchmark)
 Hardware overview, stress test with live curves and thermal guard,
 benchmarks and tool-dependency detection. Pure local, Qt GUI + CLI.
 The AMD HIP burn kernel is compiled on first GPU burn-in use.
EOF

cat > "$BUILD/DEBIAN/postinst" <<'EOF'
#!/bin/sh
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || true
exit 0
EOF
cat > "$BUILD/DEBIAN/postrm" <<'EOF'
#!/bin/sh
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || true
exit 0
EOF
chmod 755 "$BUILD/DEBIAN/postinst" "$BUILD/DEBIAN/postrm"

dpkg-deb --root-owner-group -Zxz --build "$BUILD" "$OUT"
rm -rf "$BUILD"
echo "打包完成: $OUT ($(stat -c%s "$OUT" 2>/dev/null || wc -c <"$OUT") bytes)"
