# WSL2 繁體中文語音輸入

在 Windows 11 + WSL2 使用 **Qwen3-ASR**，提供所有 Windows App 都能使用的本機繁體中文語音輸入。

按 **F1** 開始錄音 → 再按 **F1** → 辨識 → 自動貼上到原本的輸入位置。

## 功能

- 繁體中文語音辨識（Qwen3-ASR-1.7B + OpenCC 後處理）
- GPU 自動偵測（CUDA bfloat16 / CPU float32 fallback）
- Windows 全域整合：F1 快捷鍵、狀態浮窗、自動貼上
- 安全貼上：辨識期間若切換輸入位置，只複製到剪貼簿，不會貼錯視窗
- Systemd 常駐：模型只載入一次，開機自動啟動
- CLI 支援：任何終端機都可用 `v` 指令觸發

## 需求

- **Windows 11** + **WSL2**（需要 WSLg 提供麥克風存取）
- **Python 3.9+**（WSL 內）
- **WezTerm**（選配，可加入 F1 備援與錄音狀態列）
- **NVIDIA GPU**（強烈建議；CPU 可執行但辨識較慢）

## 安裝

```bash
git clone <repo-url> wsl-voice-input
cd wsl-voice-input
chmod +x install.sh
./install.sh
```

安裝腳本會自動：
1. 檢查環境（WSL2、WSLg、Python、GPU）
2. 安裝系統依賴（`python3-venv`, `libasound2-plugins`, `libportaudio2`, `socat`, `xclip`）
3. 在獨立虛擬環境安裝 `torch`, `qwen-asr`, `sounddevice`, `opencc`
4. 設定 ALSA → PulseAudio 橋接
5. 調整麥克風音量至 150%
6. 安裝 daemon + CLI 到 `~/.local/share/wsl-voice-input/`
7. 設定 systemd 開機自動啟動
8. 編譯 Windows 全域快捷鍵程式，設為登入後自動執行
9. 選擇性複製 WezTerm F1 備援與狀態列模組

### Windows 全域快捷鍵

安裝程式會把原生 Windows 小程式放到：

```text
%LOCALAPPDATA%\WslVoiceInput\WslVoiceInput.exe
```

並寫入目前使用者的登入啟動項目。程式會全域接收 `F1`，所以 LINE、
WezTerm、Word、瀏覽器等 App 都使用同一個按鍵。WezTerm 也保留同為
`F1` 的本機備援；全域程式正常時不會重複觸發，未執行時則直接辨識並貼入目前 pane。

### WezTerm F1 備援（選配）

```lua
local voice = require('voice_keys')
voice.apply(config)
```

這個備援也使用 `F1`，辨識完成後呼叫 `pane:paste()`，不需要再按 `Ctrl+V`。

## 使用方式

### Windows 全域快捷鍵

| 按鍵 | 動作 |
|------|------|
| **F1**（第一次） | 開始錄音，右下角顯示紅色 `● 錄音中` |
| **F1**（第二次） | 停止 → 辨識 → 自動貼上原本的輸入位置 |

### CLI 指令

```bash
v            # toggle 錄音/停止
v start      # 手動啟動 daemon
v stop       # 停止 daemon
v status     # 查看 daemon 狀態
```

### Systemd 管理
```bash
systemctl --user status stt-daemon     # 查看狀態
systemctl --user restart stt-daemon    # 重啟
systemctl --user stop stt-daemon       # 停止
tail -f /tmp/stt_daemon.log            # 查看 log
```

## 移除

```bash
./uninstall.sh
```

## 架構

```text
             Windows 任意 App（F1）
                        │
                        ▼
        WslVoiceInput.exe → wsl.exe → socat
                                      │
                                      ▼
                              TCP:127.0.0.1:19876
                                      │
┌─────────────────────────────────────┤
│          stt_daemon.py（常駐）       │
│  ┌─────────────────────────────┐    │
│  │ Qwen3-ASR（GPU/CPU）         │    │
│  │ OpenCC s2twp                │    ├── Unix socket ← CLI `v`
│  │ sounddevice（錄音）          │    │
│  └─────────────────────────────┘    │
│                 │                   │
│                 ▼                   │
│      辨識文字 → Windows 剪貼簿      │
└─────────────────────────────────────┘
                        │
                        ▼
             安全檢查焦點後自動貼上
```

## 踩坑紀錄

開發過程中遇到的問題和解法，節省你的除錯時間：

### 1. WSL2 無音效卡

**症狀：** `arecord -l` 顯示 "no soundcards found"

**原因：** WSLg 的音訊透過 PulseAudio 提供，不走 ALSA。ALSA 預設找不到裝置。

**解法：** 安裝 `libasound2-plugins` 並建立 `~/.asoundrc`，將 ALSA 導向 PulseAudio：
```
pcm.default pulse
ctl.default pulse
```

### 2. 麥克風音量太低（No speech detected）

**症狀：** 錄音成功但音量極低（max amplitude < 0.05），語音辨識偵測不到。

**原因：** WSLg 的 RDP 麥克風橋接預設增益不足。

**解法：**
```bash
pactl set-source-volume RDPSource 150%
```

Daemon 每次辨識都會在 `/tmp/stt_daemon.log` 記錄 `peak` 與
`clipped`。只要 `clipped` 大於 0，就代表音訊可能失真，應逐步把
麥克風音量從 150% 繼續降低後重試。

### 3. Claude Code /voice 不支援中文

**症狀：** 設定了 `voiceLanguage: "zh-TW"` 但辨識結果是英文。

**原因：** Claude Code 內建 /voice 的轉錄引擎支援約 20 種語言，中文不在列表中，會 fallback 到英文。

**解法：** 自建 Qwen3-ASR 語音輸入 daemon。

### 4. sounddevice PortAudio not found

**症狀：** `import sounddevice` 報錯 `OSError: PortAudio library not found`

**原因：** 缺少 PortAudio 系統函式庫。

**解法：** `sudo apt install libportaudio2`

### 5. Whisper VAD float64 錯誤

**症狀：** `onnxruntime InvalidArgument: expected tensor(float), got tensor(double)`

**原因：** `sounddevice` 錄製的音訊可能是 float64，但 Whisper VAD 模型要求 float32。

**解法：** 在送入模型前強制轉型：
```python
audio = audio.astype(np.float32)
```

### 6. Systemd 下 xclip 失敗

**症狀：** daemon log 顯示 `Error: Can't open display: (null)`，剪貼簿寫入失敗。

**原因：** Systemd service 沒有繼承 `DISPLAY` 環境變數，xclip 無法連到 X server。

**解法：** service 檔加入：
```ini
Environment=DISPLAY=:0
Environment=WAYLAND_DISPLAY=wayland-0
```

### 7. Systemd 下麥克風無聲

**症狀：** daemon 透過 systemd 啟動時錄音全靜音。

**原因：** Systemd service 沒有 `PULSE_SERVER` 環境變數，無法連到 WSLg 的 PulseAudio。

**解法：** service 檔加入：
```ini
Environment=PULSE_SERVER=/mnt/wslg/PulseServer
```

### 8. socat 辨識中途斷線

**症狀：** daemon log 報 `BrokenPipeError`，辨識結果無法回傳。

**原因：** `socat` 在 stdin EOF 後預設只等 0.5 秒就關閉連線，但辨識可能要 2-3 秒。

**解法：** 加 `-t 30` 參數：
```bash
echo toggle_wait | socat -t 30 - TCP:127.0.0.1:19876
```

### 9. 語音模型輸出簡體中文

**症狀：** 辨識結果混合簡繁體。

**原因：** 中文語音模型可能依訓練資料輸出簡體字。

**解法：**
1. `context` 提供臺灣中文與常用技術詞背景
2. OpenCC `s2twp`（簡體→臺灣繁體含慣用語）後處理

### 10. 首次啟動模型下載慢

**症狀：** 第一次啟動 daemon 要等很久。

**原因：** 首次使用需從 Hugging Face 下載 `Qwen3-ASR-1.7B` 模型（約 4.7GB）。

**解法：** 這是正常的，之後會快取在 `~/.cache/huggingface/`。可設定 `HF_TOKEN` 加速下載。

## 自訂

### WSL Distro 名稱

如果你的 WSL distro 不是 Ubuntu，修改：
- `windows/WslVoiceInput.cs` 中的 `WslClient.Arguments`
- `wezterm/voice_status.lua` 中的 `WSL_DISTRO`

### 模型

修改 `src/stt_daemon.py` 中的 `MODEL_NAME`：
- `Qwen/Qwen3-ASR-1.7B`（預設，中文準確度最高）
- `Qwen/Qwen3-ASR-0.6B`（速度更快、顯存占用較低）

## License

MIT
