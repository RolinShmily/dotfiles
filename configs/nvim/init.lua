-- Neovim 用户配置入口。
--
-- 分工：一般选项、配色、键位仍然只维护 configs/vim/vimrc（部署到 ~/_vimrc 或
-- ~/.vimrc），这里先把它 source 进来，再叠加 Neovim 专属的设置与插件。
-- 这样 vim 与 nvim 共用一份基线，nvim 侧只关心 Lua 与插件。

local is_windows = vim.fn.has("win32") == 1
local vimrc = vim.fn.expand(is_windows and "~/_vimrc" or "~/.vimrc")

if vim.fn.filereadable(vimrc) == 1 then
  vim.cmd.source(vimrc)
else
  vim.notify(
    "dotfiles: 未找到 " .. vimrc .. "，本次只加载 Neovim 的 Lua 配置",
    vim.log.levels.WARN
  )
end

-- Neovim 专属覆盖（在 vimrc 之后生效，避免两边重复维护）
vim.opt.laststatus = 3 -- 全局状态栏交给 lualine
vim.opt.signcolumn = "yes"
vim.opt.undofile = true
vim.opt.splitright = true
vim.opt.splitbelow = true
vim.opt.inccommand = "nosplit" -- 实时预览 :s 结果
vim.opt.completeopt = { "menuone", "noselect" }

-- 系统剪贴板：Unix 需要 provider，Windows/macOS 自带；没有 provider 时不强开，
-- 否则 y/p 会直接报错。
local clipboard_ok = is_windows
  or vim.fn.has("mac") == 1
  or vim.fn.executable("wl-copy") == 1
  or vim.fn.executable("xclip") == 1
  or vim.fn.executable("xsel") == 1
if clipboard_ok then
  vim.opt.clipboard = "unnamedplus"
end

require("lazysetup")
