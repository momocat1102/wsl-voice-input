#!/bin/bash
set -e

# ============================================================
# WSL2 繁體中文語音輸入 — 安裝腳本
# ============================================================

INSTALL_DIR="$HOME/.local/share/wsl-voice-input"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

info()  { echo -e "${GREEN}[✓]${NC} $1"; }
warn()  { echo -e "${YELLOW}[!]${NC} $1"; }
error() { echo -e "${RED}[✗]${NC} $1"; exit 1; }

echo ""
echo "====================================="
echo " WSL2 繁體中文語音輸入 安裝程式"
echo "====================================="
echo ""

# ----------------------------------------------------------
# 1. 環境檢查
# ----------------------------------------------------------
echo "--- 環境檢查 ---"

# WSL2?
if ! grep -qi microsoft /proc/version 2>/dev/null; then
    error "此工具僅支援 WSL2 環境"
fi
info "WSL2 環境確認"

# WSLg / PulseAudio?
if [ ! -S "/mnt/wslg/PulseServer" ]; then
    warn "未偵測到 WSLg PulseAudio（/mnt/wslg/PulseServer）"
    warn "語音錄音可能無法使用。請確認你在 Windows 11 + WSL2"
else
    info "WSLg PulseAudio 可用"
fi

# Python 3?
PYTHON=$(command -v python3 || true)
if [ -z "$PYTHON" ]; then
    error "找不到 python3，請先安裝 Python 3.9+"
fi
PY_VER=$($PYTHON --version 2>&1 | grep -oP '\d+\.\d+')
info "Python $PY_VER ($PYTHON)"

# GPU 偵測
if command -v nvidia-smi &>/dev/null && nvidia-smi &>/dev/null; then
    GPU_NAME=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1)
    info "NVIDIA GPU 偵測到: $GPU_NAME (將使用 CUDA 加速)"
    GPU_AVAILABLE=1
else
    warn "未偵測到 NVIDIA GPU，將使用 CPU 模式（較慢但可用）"
    GPU_AVAILABLE=0
fi

echo ""

# ----------------------------------------------------------
# 2. 系統依賴 (apt)
# ----------------------------------------------------------
echo "--- 安裝系統依賴 ---"

PKGS=""
dpkg -s libasound2-plugins &>/dev/null || PKGS="$PKGS libasound2-plugins"
dpkg -s libportaudio2      &>/dev/null || PKGS="$PKGS libportaudio2"
dpkg -s socat              &>/dev/null || PKGS="$PKGS socat"
dpkg -s xclip              &>/dev/null || PKGS="$PKGS xclip"

if [ -n "$PKGS" ]; then
    echo "需要安裝：$PKGS"
    sudo apt-get update -qq
    sudo apt-get install -y $PKGS
    info "系統依賴安裝完成"
else
    info "系統依賴已齊全"
fi

# ----------------------------------------------------------
# 3. Python 依賴 (pip)
# ----------------------------------------------------------
echo ""
echo "--- 安裝 Python 依賴 ---"

PIP_PKGS="faster-whisper sounddevice opencc-python-reimplemented numpy"
$PYTHON -m pip install --quiet $PIP_PKGS
info "Python 依賴安裝完成"

# ----------------------------------------------------------
# 4. ALSA 設定
# ----------------------------------------------------------
echo ""
echo "--- 設定 ALSA → PulseAudio 橋接 ---"

if [ ! -f "$HOME/.asoundrc" ]; then
    cp "$SCRIPT_DIR/config/asoundrc" "$HOME/.asoundrc"
    info "已建立 ~/.asoundrc"
else
    # 檢查是否已有 pulse 設定
    if grep -q "pcm.default pulse" "$HOME/.asoundrc"; then
        info "~/.asoundrc 已有 PulseAudio 設定，跳過"
    else
        warn "~/.asoundrc 已存在但沒有 PulseAudio 設定"
        warn "請手動加入以下內容，或備份後刪除讓安裝腳本重建："
        echo "  pcm.default pulse"
        echo "  ctl.default pulse"
    fi
fi

# 麥克風音量
# WSLg 的 RDP 麥克風預設增益不足，需調到 200%
if pactl info &>/dev/null; then
    pactl set-source-volume @DEFAULT_SOURCE@ 200% 2>/dev/null
    info "麥克風音量已調整至 200%（WSLg RDP 麥克風預設增益不足）"
else
    warn "無法調整麥克風音量（PulseAudio 未執行）"
fi

# ----------------------------------------------------------
# 5. 安裝檔案
# ----------------------------------------------------------
echo ""
echo "--- 安裝程式檔案 ---"

mkdir -p "$INSTALL_DIR"
cp "$SCRIPT_DIR/src/stt_daemon.py" "$INSTALL_DIR/"
cp "$SCRIPT_DIR/src/v" "$INSTALL_DIR/"
chmod +x "$INSTALL_DIR/v"

# symlink v 到 PATH
mkdir -p "$HOME/.local/bin"
ln -sf "$INSTALL_DIR/v" "$HOME/.local/bin/v"
info "已安裝到 $INSTALL_DIR"
info "已建立 symlink: ~/.local/bin/v"

# 確保 ~/.local/bin 在 PATH 中
if ! echo "$PATH" | grep -q "$HOME/.local/bin"; then
    warn "~/.local/bin 不在 PATH 中"
    warn "請將以下行加入 ~/.bashrc 或 ~/.zshrc："
    echo '  export PATH="$HOME/.local/bin:$PATH"'
fi

# ----------------------------------------------------------
# 6. Systemd service
# ----------------------------------------------------------
echo ""
echo "--- 設定 systemd 服務 ---"

SERVICE_DIR="$HOME/.config/systemd/user"
mkdir -p "$SERVICE_DIR"

sed -e "s|__HOME__|$HOME|g" -e "s|__PYTHON__|$PYTHON|g" \
    "$SCRIPT_DIR/config/stt-daemon.service.tmpl" \
    > "$SERVICE_DIR/stt-daemon.service"

systemctl --user daemon-reload
systemctl --user enable stt-daemon.service
systemctl --user start stt-daemon.service
info "systemd 服務已啟動並設為開機自動執行"

# 等待 daemon 就緒
echo -n "等待 daemon 就緒..."
for i in $(seq 1 15); do
    if [ -S "/tmp/stt.sock" ]; then
        break
    fi
    echo -n "."
    sleep 1
done
echo ""

if [ -S "/tmp/stt.sock" ]; then
    STATUS=$(echo status | socat - UNIX-CONNECT:/tmp/stt.sock 2>/dev/null)
    info "Daemon 執行中（狀態: $STATUS）"
else
    warn "Daemon 可能還在載入模型（首次啟動需下載 ~1.5GB）"
    warn "請稍後執行 'v status' 確認"
fi

# ----------------------------------------------------------
# 7. WezTerm 整合
# ----------------------------------------------------------
echo ""
echo "--- WezTerm 整合 ---"

# 嘗試偵測 WezTerm 設定路徑
WEZTERM_CONFIG=""
for dir in \
    "/mnt/c/Users/$USER/.wezterm/modules" \
    "/mnt/c/Users/$USER/.config/wezterm"; do
    if [ -d "$(dirname "$dir")" ]; then
        WEZTERM_CONFIG="$dir"
        break
    fi
done

# 也檢查 Windows 使用者名稱（可能跟 WSL 不同）
if [ -z "$WEZTERM_CONFIG" ]; then
    for userdir in /mnt/c/Users/*/; do
        username=$(basename "$userdir")
        [ "$username" = "Public" ] || [ "$username" = "Default" ] || [ "$username" = "Default User" ] || [ "$username" = "All Users" ] && continue
        if [ -f "${userdir}.wezterm.lua" ]; then
            WEZTERM_CONFIG="${userdir}.wezterm/modules"
            break
        fi
    done
fi

if [ -n "$WEZTERM_CONFIG" ] && [ -d "$(dirname "$WEZTERM_CONFIG")" ]; then
    mkdir -p "$WEZTERM_CONFIG"
    cp "$SCRIPT_DIR/wezterm/voice_keys.lua" "$WEZTERM_CONFIG/"
    cp "$SCRIPT_DIR/wezterm/voice_status.lua" "$WEZTERM_CONFIG/"
    info "WezTerm 模組已複製到 $WEZTERM_CONFIG/"
    echo ""
    echo "  請在你的 WezTerm 設定中加入："
    echo ""
    echo "  -- keys.lua 中加入："
    echo "  local voice = require('voice_keys')"
    echo "  voice.apply(config)"
    echo ""
    echo "  -- statusbar.lua 的 update-right-status handler 中加入："
    echo "  local voice_status = require('voice_status')"
    echo "  voice_status.insert(elements, { red = '#f38ba8', yellow = '#f9e2af', surface1 = '#45475a' })"
    echo ""
else
    warn "未偵測到 WezTerm 設定目錄"
    echo "  請手動將 wezterm/ 目錄下的檔案複製到你的 WezTerm modules 目錄"
fi

# ----------------------------------------------------------
# 8. 驗證
# ----------------------------------------------------------
echo ""
echo "--- 驗證 ---"

# 測試錄音
if arecord -f cd -d 1 /tmp/stt_install_test.wav &>/dev/null; then
    info "麥克風錄音測試通過"
    rm -f /tmp/stt_install_test.wav
else
    warn "麥克風錄音測試失敗（可能需要重新啟動 WSL）"
fi

echo ""
echo "====================================="
echo " 安裝完成！"
echo "====================================="
echo ""
echo " 使用方式："
echo "   F1       → 開始錄音（WezTerm 內）"
echo "   F1       → 停止 + 辨識 + 自動貼上"
echo "   v        → CLI toggle（任何終端機）"
echo "   v status → 查看 daemon 狀態"
echo ""
echo " 管理："
echo "   systemctl --user restart stt-daemon  → 重啟"
echo "   systemctl --user status stt-daemon   → 查看狀態"
echo "   tail -f /tmp/stt_daemon.log          → 查看 log"
echo ""
