-- lazy.nvim 引导与插件加载。
--
-- 首次启动会克隆 lazy.nvim 到 stdpath("data")/lazy，随后按 lua/plugins/*.lua
-- 安装插件。离线或克隆失败时只告警，Neovim 仍可用（vimrc 的基线配置已生效）。

local lazypath = vim.fn.stdpath("data") .. "/lazy/lazy.nvim"
if vim.fn.isdirectory(lazypath) == 0 then
  vim.fn.system({
    "git",
    "clone",
    "--filter=blob:none",
    "--branch=stable",
    "https://github.com/folke/lazy.nvim.git",
    lazypath,
  })
  if vim.v.shell_error ~= 0 then
    vim.notify(
      "dotfiles: lazy.nvim 克隆失败，跳过插件（检查网络或代理后执行 :Lazy sync）",
      vim.log.levels.ERROR
    )
    return
  end
end

vim.opt.rtp:prepend(lazypath)

require("lazy").setup({
  spec = {
    { import = "plugins" },
  },
  install = { colorscheme = { "default" } },
  checker = { enabled = false },
  change_detection = { notify = false },
})
