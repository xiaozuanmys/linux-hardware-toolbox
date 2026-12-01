#!/usr/bin/env bash
# Linux 目标机一键启动：首次自动建 venv 装 PySide6，之后直接开 GUI
# 用法: ./tools/linux-toolbox.sh            （真机 live 模式）
#       ./tools/linux-toolbox.sh --fixtures probes/v620   （离线快照）
set -e
cd "$(dirname "$0")/.."
# 会话环境自动补全：从桌面双击一般自带，从 ssh/脚本拉起时常常没有
# （2026-12-01 MI210 VM：缺 WAYLAND_DISPLAY 时 Qt 回落 xcb 直接起不来）
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "$WAYLAND_DISPLAY" ] && [ -z "$DISPLAY" ]; then
  for w in "$XDG_RUNTIME_DIR"/wayland-*; do
    [ -S "$w" ] && export WAYLAND_DISPLAY="$(basename "$w")" && break
  done
fi
[ -z "$DBUS_SESSION_BUS_ADDRESS" ] && [ -S "$XDG_RUNTIME_DIR/bus" ] \
  && export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
if [ ! -x .venv/bin/python ]; then
  echo "[首次运行] 创建虚拟环境（需要 python3-venv）…"
  python3 -m venv .venv || { echo "缺 python3-venv：sudo apt install -y python3-venv"; exit 1; }
  .venv/bin/pip install -q --upgrade pip
  echo "[首次运行] 安装 PySide6…"
  .venv/bin/pip install -q PySide6
fi
exec .venv/bin/python -m toolbox.gui.app "$@"
