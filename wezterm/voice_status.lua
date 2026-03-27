-- voice_status.lua — WSL2 語音輸入狀態列指示器
--
-- 使用方式：在你的 statusbar 的 update-right-status handler 中加入：
--   local voice_status = require('voice_status')
--   -- 在 elements 表的最前面插入：
--   voice_status.insert(elements, { red = '#f38ba8', yellow = '#f9e2af', surface1 = '#45475a' })
--
-- 顯示效果：
--   錄音中   → 紅色 "● REC"
--   辨識中   → 黃色 "◌ 辨識中..."
--   閒置     → 不顯示
--
-- 需求：stt daemon 執行中，會寫入 /tmp/stt_state
-- 注意：WezTerm 從 Windows 側讀取，路徑為 \\wsl$\<distro>\tmp\stt_state

local M = {}

-- 修改此變數以匹配你的 WSL distro 名稱
local WSL_DISTRO = 'Ubuntu'

function M.insert(elements, colors)
    local path = '\\\\wsl$\\' .. WSL_DISTRO .. '\\tmp\\stt_state'
    local f = io.open(path, 'r')
    if not f then return end

    local state = f:read('*l') or ''
    f:close()

    if state == 'recording' then
        table.insert(elements, { Foreground = { Color = colors.red } })
        table.insert(elements, { Background = { Color = 'transparent' } })
        table.insert(elements, { Text = '● REC' })
        table.insert(elements, { Foreground = { Color = colors.surface1 } })
        table.insert(elements, { Text = '   ' })
    elseif state == 'transcribing' then
        table.insert(elements, { Foreground = { Color = colors.yellow } })
        table.insert(elements, { Background = { Color = 'transparent' } })
        table.insert(elements, { Text = '◌ 辨識中...' })
        table.insert(elements, { Foreground = { Color = colors.surface1 } })
        table.insert(elements, { Text = '   ' })
    end
end

return M
