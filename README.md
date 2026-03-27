# WSL2 繁體中文語音輸入

在 WSL2 環境下使用 **faster-whisper** + **WezTerm 快捷鍵**，實現一鍵語音輸入繁體中文。

按 **F1** 開始錄音 → 再按 **F1** → 辨識 → 自動貼上到游標位置。

## 功能

- 繁體中文語音辨識（OpenAI Whisper + OpenCC 後處理）
- GPU 自動偵測（CUDA float16 / CPU int8 fallback）
- WezTerm 整合：F1 快捷鍵 + 狀態列指示器（● REC / ◌ 辨識中）
- Systemd 常駐：模型只載入一次，開機自動啟動
- CLI 支援：任何終端機都可用 `v` 指令觸發

## 需求

- **Windows 11** + **WSL2**（需要 WSLg 提供麥克風存取）
- **Python 3.9+**（WSL 內）
- **WezTerm**（快捷鍵整合，非必要 — CLI 模式不需要）
- **NVIDIA GPU**（選配，沒有會自動用 CPU，但較慢）

## 安裝

```bash
git clone <repo-url> wsl-voice-input
cd wsl-voice-input
chmod +x install.sh
./install.sh
```

安裝腳本會自動：
1. 檢查環境（WSL2、WSLg、Python、GPU）
2. 安裝系統依賴（`libasound2-plugins`, `libportaudio2`, `socat`, `xclip`）
3. 安裝 Python 依賴（`faster-whisper`, `sounddevice`, `opencc`）
4. 設定 ALSA → PulseAudio 橋接
5. 調整麥克風音量至 200%
6. 安裝 daemon + CLI 到 `~/.local/share/wsl-voice-input/`
7. 設定 systemd 開機自動啟動
8. 複製 WezTerm 模組並提供整合說明

### WezTerm 手動整合

安裝完後，在你的 WezTerm 設定中加入：

**快捷鍵**（keys.lua 或類似設定）：
```lua
local voice = require('voice_keys')
voice.apply(config)
```

**狀態列**（statusbar 的 `update-right-status` handler）：
```lua
local voice_status = require('voice_status')
voice_status.insert(elements, { red = '#f38ba8', yellow = '#f9e2af', surface1 = '#45475a' })
```

按 `Alt+R`（或你的 WezTerm 重載快捷鍵）套用。

## 使用方式

### WezTerm 快捷鍵
| 按鍵 | 動作 |
|------|------|
| **F1**（第一次） | 開始錄音，狀態列顯示紅色 `● REC` |
| **F1**（第二次） | 停止 → 辨識 → 文字自動貼上游標位置 |

### CLI 指令
```bash
v            # toggle 錄音/停止
v start      # 手動啟動 daemon
v stop       # 停止 daemon
v status     # 查看狀態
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

```
                    WezTerm (F1)
                        │
                        ▼
            wsl.exe → socat → TCP:19876
                                  │
┌─────────────────────────────────┤
│     stt_daemon.py (常駐)        │
│  ┌─────────────────────────┐    │
│  │ faster-whisper (GPU/CPU)│    │
│  │ OpenCC s2twp            │    ├── Unix socket ← CLI 'v'
│  │ sounddevice (錄音)      │    │
│  │ xclip/clip.exe (剪貼簿) │    │
│  └─────────────────────────┘    │
│         │                       │
│         ▼                       │
│  /tmp/stt_state ← WezTerm 狀態列讀取
└─────────────────────────────────┘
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
pactl set-source-volume RDPSource 200%
```

### 3. Claude Code /voice 不支援中文

**症狀：** 設定了 `voiceLanguage: "zh-TW"` 但辨識結果是英文。

**原因：** Claude Code 內建 /voice 的轉錄引擎支援約 20 種語言，中文不在列表中，會 fallback 到英文。

**解法：** 自建 Whisper STT daemon。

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

### 9. Whisper 輸出簡體中文

**症狀：** 辨識結果混合簡繁體。

**原因：** Whisper 訓練資料簡繁混合，語言碼只有 `zh` 無法區分。

**解法：** 雙重保險：
1. `initial_prompt` 引導：`"以下是普通話的句子，請以繁體中文輸出。"`
2. OpenCC `s2twp`（簡體→台灣繁體含慣用語）後處理

### 10. 首次啟動模型下載慢

**症狀：** 第一次啟動 daemon 要等很久。

**原因：** faster-whisper 首次使用需從 HuggingFace 下載 `large-v3-turbo` 模型（~1.5GB）。

**解法：** 這是正常的，之後會快取在 `~/.cache/huggingface/`。可設定 `HF_TOKEN` 加速下載。

## 自訂

### 快捷鍵

修改 `wezterm/voice_keys.lua` 中的 key binding：
```lua
key = 'F1', mods = 'NONE',   -- 改成你想要的按鍵
```

### WSL Distro 名稱

如果你的 WSL distro 不是 Ubuntu，修改：
- `wezterm/voice_keys.lua` 中的 `WSL_DISTRO`
- `wezterm/voice_status.lua` 中的 `WSL_DISTRO`

### 模型

修改 `src/stt_daemon.py` 中的 `MODEL_SIZE`：
- `large-v3-turbo`（預設，速度快）
- `large-v3`（精度高，速度慢一倍）
- `medium`、`small`（更快，精度低）

## License

MIT
