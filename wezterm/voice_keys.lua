-- voice_keys.lua — WSL2 語音輸入快捷鍵（F1 toggle）
--
-- 使用方式：在你的 keys.lua 中加入：
--   local voice = require('voice_keys')
--   voice.apply(config)
--
-- 或手動將下方的 key binding 加入你的 config.keys 表中。
--
-- 需求：WSL2 + socat + stt daemon 執行中
-- 自訂 WSL distro 名稱：修改下方 WSL_DISTRO 變數

local wezterm = require 'wezterm'

local M = {}

-- 修改此變數以匹配你的 WSL distro 名稱
local WSL_DISTRO = 'Ubuntu'

function M.apply(config)
    config.keys = config.keys or {}
    table.insert(config.keys, {
        -- F1：按一次錄音，再按一次停止+辨識+自動貼上游標位置
        key = 'F1', mods = 'NONE',
        action = wezterm.action_callback(function(window, pane)
            local ok, stdout = wezterm.run_child_process {
                'wsl.exe', '-d', WSL_DISTRO, '--exec',
                'bash', '-c',
                'echo toggle_wait | socat -t 30 - TCP:127.0.0.1:19876 2>/dev/null'
            }
            local result = (stdout or ''):gsub('^%s+', ''):gsub('%s+$', '')
            local skip = {
                recording = 1, no_speech = 1, too_short = 1,
                not_recording = 1, already_recording = 1,
                transcribing = 1, [''] = 1,
            }
            if not skip[result] then
                pane:paste(result)
            end
        end),
    })
end

return M
