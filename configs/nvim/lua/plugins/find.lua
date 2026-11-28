-- 查找：telescope（文件、全局搜索、缓冲区、帮助）。
-- live_grep 走 ripgrep，rg 已在三个平台的清单里。
return {
  {
    "nvim-telescope/telescope.nvim",
    dependencies = { "nvim-lua/plenary.nvim" },
    cmd = "Telescope",
    keys = {
      { "<leader>ff", "<cmd>Telescope find_files<CR>", desc = "查找文件" },
      { "<leader>fg", "<cmd>Telescope live_grep<CR>", desc = "全局搜索" },
      { "<leader>fb", "<cmd>Telescope buffers<CR>", desc = "缓冲区列表" },
      { "<leader>fh", "<cmd>Telescope help_tags<CR>", desc = "帮助标签" },
    },
    opts = {},
  },
}
