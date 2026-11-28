-- Git：gitsigns 的增删标记、行内 blame 与 hunk 操作。
return {
  {
    "lewis6991/gitsigns.nvim",
    event = { "BufReadPre", "BufNewFile" },
    opts = {
      signs = {
        add = { text = "▎" },
        change = { text = "▎" },
        delete = { text = "▏" },
        topdelete = { text = "▏" },
        changedelete = { text = "▎" },
      },
    },
    config = function(_, opts)
      require("gitsigns").setup(opts)
      local map = vim.keymap.set
      map("n", "]c", function()
        if vim.wo.diff then
          return "]c"
        end
        vim.schedule(function()
          require("gitsigns").next_hunk()
        end)
        return "<Ignore>"
      end, { expr = true, desc = "下一个改动块" })
      map("n", "[c", function()
        if vim.wo.diff then
          return "[c"
        end
        vim.schedule(function()
          require("gitsigns").prev_hunk()
        end)
        return "<Ignore>"
      end, { expr = true, desc = "上一个改动块" })
      map("n", "<leader>gs", function()
        require("gitsigns").stage_hunk()
      end, { desc = "暂存当前改动块" })
      map("n", "<leader>gr", function()
        require("gitsigns").reset_hunk()
      end, { desc = "撤销当前改动块" })
      map("n", "<leader>gp", function()
        require("gitsigns").preview_hunk()
      end, { desc = "预览改动块" })
      map("n", "<leader>gb", function()
        require("gitsigns").blame_line({ full = true })
      end, { desc = "当前行 blame" })
    end,
  },
}
