#!/bin/bash
set -e

echo ""
echo "====================================="
echo " WSL2 語音輸入 — 移除程式"
echo "====================================="
echo ""

# 移除 Windows 全域快捷鍵
if command -v powershell.exe &>/dev/null && [ -f "$(dirname "$0")/windows/uninstall.ps1" ]; then
    WINDOWS_UNINSTALLER=$(wslpath -w "$(dirname "$0")/windows/uninstall.ps1")
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$WINDOWS_UNINSTALLER"
    echo "[✓] Windows 全域快捷鍵已移除"
fi

# 停止服務
if systemctl --user is-active stt-daemon &>/dev/null; then
    systemctl --user stop stt-daemon
    echo "[✓] 服務已停止"
fi

if systemctl --user is-enabled stt-daemon &>/dev/null; then
    systemctl --user disable stt-daemon
    echo "[✓] 服務已停用"
fi

rm -f "$HOME/.config/systemd/user/stt-daemon.service"
systemctl --user daemon-reload 2>/dev/null

# 移除程式檔案
rm -rf "$HOME/.local/share/wsl-voice-input"
rm -f "$HOME/.local/bin/v"
echo "[✓] 程式檔案已移除"

# 清理暫存檔
rm -f /tmp/stt.sock /tmp/stt_daemon.pid /tmp/stt_state /tmp/stt_daemon.log /tmp/stt_result.txt
echo "[✓] 暫存檔案已清理"

echo ""
echo "以下檔案未移除（可能有其他用途）："
echo "  ~/.asoundrc               — ALSA 設定（其他程式可能用到）"
echo "  WezTerm modules 中的      — voice_keys.lua, voice_status.lua"
echo "  模型快取                 — ~/.cache/huggingface/（可能有其他模型共用）"
echo ""
echo "如需完全移除，請手動刪除上述檔案。"
echo ""
