-- voice_keys.lua — WezTerm 語音輸入備援（F1 toggle）
--
-- Windows 全域 F1 正常運作時，系統會先攔截按鍵，不會重複觸發此綁定。
-- 若 Windows 常駐程式未執行，這個綁定仍可直接辨識並貼入目前 pane。
--
-- 使用方式：在你的 keys.lua 中加入：
--   local voice = require('voice_keys')
--   voice.apply(config)
--
-- 需求：WSL2 + socat + stt daemon 執行中

local wezterm = require 'wezterm'

local M = {}
local WSL_DISTRO = 'Ubuntu'

function M.apply(config)
    config.keys = config.keys or {}
    table.insert(config.keys, {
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
