#!/usr/bin/env bash
# 一键安装（专为 SSH/无人值守场景设计）：装完自动出现启动入口，无需桌面环境动手。
#
# 用法（在 clone 出来的仓库根目录或任意位置）:
#   bash tools/install.sh                    用户级安装：~/.local/share + 命令 ~/.local/bin + 应用菜单
#   bash tools/install.sh --system           系统级：/opt + /usr/bin + 全局应用菜单（需要 sudo）
#   附加开关:
#     --desktop   再往桌面放一份图标（GNOME 可能需要右键“允许启动”一次）
#     --pin       固定到 GNOME dash（开始屏幕左侧栏，最像“自动出现图标”）
#     --user U    以桌面用户 U 的身份生成应用菜单/桌面/pin（配合 --system 从 root SSH 跑）
#
# SSH 远程一条龙示例（把包装到另一台机器的桌面用户 xiaozhuan 上）:
#   git clone https://github.com/xiaozuanmys/linux-hardware-toolbox.git
#   cd linux-hardware-toolbox && sudo -E bash tools/install.sh --system --pin
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
PKG=linux-hardware-toolbox
SYSTEM=0; DESKTOP=0; PIN=0; TARGET_USER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --system) SYSTEM=1;;
    --desktop) DESKTOP=1;;
    --pin) PIN=1;;
    --user) TARGET_USER="$2"; shift;;
    *) echo "未知参数: $1"; exit 1;;
  esac
  shift
done

# 桌面用户 = 显式 --user > sudo 的原始用户 > 当前用户
RUNAS=""
if [ "$(id -u)" = "0" ]; then
  RU="${TARGET_USER:-${SUDO_USER:-root}}"
  [ "$RU" != "root" ] && RUNAS="runuser -u $RU --"
  UHOME=$(eval echo "~$RU")
else
  RU=$(id -un); UHOME=$HOME
fi
user_env() { # 在目标用户会话环境里跑（gsettings/gio 需要他的 dbus）
  $RUNAS env XDG_RUNTIME_DIR="/run/user/$(id -u "$RU")" \
      DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u "$RU")/bus" "$@"
}

# ---- 1. 载荷 ----
if [ "$SYSTEM" = 1 ]; then
  DEST=/opt/$PKG
  sudo mkdir -p "$DEST"
  ( cd "$SRC" && tar -cf - toolbox requirements.txt tools/hip_burn.cu ) | sudo tar -xf - -C "$DEST"
  sudo tee /usr/bin/$PKG > /dev/null <<EOF
#!/usr/bin/env bash
APPDIR=$DEST
VENV="\${XDG_STATE_HOME:-\$HOME/.local/state}/$PKG/venv"
export XDG_RUNTIME_DIR="\${XDG_RUNTIME_DIR:-/run/user/\$(id -u)}"
if [ -z "\${WAYLAND_DISPLAY:-}" ] && [ -z "\${DISPLAY:-}" ]; then
  for w in "\$XDG_RUNTIME_DIR"/wayland-*; do [ -S "\$w" ] && export WAYLAND_DISPLAY="\$(basename "\$w")" && break; done
fi
[ -z "\${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "\$XDG_RUNTIME_DIR/bus" ] \\
  && export DBUS_SESSION_BUS_ADDRESS="unix:path=\$XDG_RUNTIME_DIR/bus"
if ! "\$VENV/bin/python" -c "import PySide6" >/dev/null 2>&1; then
  echo "[首次运行] 创建虚拟环境并安装 PySide6（约 1-2 分钟）…"
  [ -x "\$VENV/bin/python" ] || python3 -m venv "\$VENV" \
    || { echo "缺 python3-venv：sudo apt install -y python3-venv"; exit 1; }
  "\$VENV/bin/pip" install -q --upgrade pip
  "\$VENV/bin/pip" install -q PySide6
fi
export PYTHONPATH="\$APPDIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec "\$VENV/bin/python" -m toolbox.gui.app "\$@"
EOF
  sudo chmod 755 /usr/bin/$PKG
  BIN=/usr/bin/$PKG
else
  DEST=$HOME/.local/share/$PKG
  mkdir -p "$DEST" "$HOME/.local/bin"
  ( cd "$SRC" && tar -cf - toolbox requirements.txt tools/hip_burn.cu ) | tar -xf - -C "$DEST"
  BIN=$HOME/.local/bin/$PKG
  cat > "$BIN" <<EOF
#!/usr/bin/env bash
APPDIR=$DEST
VENV="\${XDG_STATE_HOME:-\$HOME/.local/state}/$PKG/venv"
export XDG_RUNTIME_DIR="\${XDG_RUNTIME_DIR:-/run/user/\$(id -u)}"
if [ -z "\${WAYLAND_DISPLAY:-}" ] && [ -z "\${DISPLAY:-}" ]; then
  for w in "\$XDG_RUNTIME_DIR"/wayland-*; do [ -S "\$w" ] && export WAYLAND_DISPLAY="\$(basename "\$w")" && break; done
fi
[ -z "\${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "\$XDG_RUNTIME_DIR/bus" ] \\
  && export DBUS_SESSION_BUS_ADDRESS="unix:path=\$XDG_RUNTIME_DIR/bus"
if ! "\$VENV/bin/python" -c "import PySide6" >/dev/null 2>&1; then
  echo "[首次运行] 创建虚拟环境并安装 PySide6（约 1-2 分钟）…"
  [ -x "\$VENV/bin/python" ] || python3 -m venv "\$VENV" \
    || { echo "缺 python3-venv：sudo apt install -y python3-venv"; exit 1; }
  "\$VENV/bin/pip" install -q --upgrade pip
  "\$VENV/bin/pip" install -q PySide6
fi
export PYTHONPATH="\$APPDIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec "\$VENV/bin/python" -m toolbox.gui.app "\$@"
EOF
  chmod 755 "$BIN"
fi
echo "✓ 已安装到 $DEST （命令: $BIN）"

# ---- 2. 应用菜单（.desktop）----
DESKTOP_FILE="[Desktop Entry]
Type=Application
Name=Linux Hardware Toolbox
Name[zh_CN]=Linux 硬件工具箱
Comment=Hardware inspection, burn-in with live curves, benchmarks
Comment[zh_CN]=硬件检测 / 烤机曲线 / 基准测试 / 工具探测
Exec=$BIN
Icon=utilities-system-monitor
Categories=System;Monitor;Qt;
Terminal=false"
if [ "$SYSTEM" = 1 ]; then
  sudo tee /usr/share/applications/$PKG.desktop > /dev/null <<< "$DESKTOP_FILE"
  command -v update-desktop-database >/dev/null && sudo update-desktop-database /usr/share/applications || true
else
  mkdir -p "$HOME/.local/share/applications"
  echo "$DESKTOP_FILE" > "$HOME/.local/share/applications/$PKG.desktop"
fi
echo "✓ 应用菜单已就绪（按 Super 键搜「工具箱 / Toolbox」）"

# ---- 3. 可选：桌面图标 ----
if [ "$DESKTOP" = 1 ]; then
  DDIR=$( $RUNAS xdg-user-dir DESKTOP 2>/dev/null || true )
  if [ -z "$DDIR" ] || [ ! -d "$DDIR" ]; then
    DDIR=""
    for c in "$UHOME/桌面" "$UHOME/Desktop"; do [ -d "$c" ] && DDIR=$c && break; done
  fi
  if [ -n "${DDIR:-}" ]; then
    $RUNAS cp "/usr/share/applications/$PKG.desktop" "$DDIR/" 2>/dev/null \
      || $RUNAS cp "$HOME/.local/share/applications/$PKG.desktop" "$DDIR/"
    user_env gio set "$DDIR/$PKG.desktop" metadata::trusted true 2>/dev/null \
      || echo "  （GNOME 安全策略：桌面图标需右键一次“允许启动”）"
    echo "✓ 桌面图标已放到 $DDIR"
  else
    echo "× 没找到桌面目录（~/桌面 或 ~/Desktop），跳过"
  fi
fi

# ---- 4. 可选：固定到 dash（最接近“装完自动出现图标”）----
if [ "$PIN" = 1 ]; then
  # 注意：gsettings get 输出是 GVariant（单引号列表，Python literal 而非 JSON），用 ast 解
  if user_env python3 - <<PYEOF 2>/dev/null
import ast, json, subprocess
apps = ast.literal_eval(subprocess.check_output(
    ["gsettings", "get", "org.gnome.shell", "favorite-apps"], text=True).strip())
name = "${PKG}.desktop"
if name not in apps:
    apps.append(name)
    subprocess.check_call(["gsettings", "set", "org.gnome.shell",
                           "favorite-apps", json.dumps(apps)])
PYEOF
  then
    echo "✓ 已固定到 dash（开始屏幕左侧栏）"
  else
    echo "× pin 失败（目标用户 GNOME 会话不在/不是 GNOME Shell）——应用菜单条目仍可用"
  fi
fi

echo
echo "完成。首次启动会自建 venv 装 PySide6（约 1-2 分钟），之后秒开。"
echo "烤机全家桶按需: sudo apt install -y stress-ng sysbench fio smartmontools nvme-cli"
