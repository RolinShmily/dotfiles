# Herdr Desktop Layout Recipe (`custom`)

Apply this recipe inside Herdr Desktop by prompting an agent:

```text
Read ~/.config/herdr-app/AGENTS.md and ~/.config/herdr-app/RECIPE.md, then apply this recipe.
```

## Scope & Guardrails

- Follow `~/.config/herdr-app/AGENTS.md` for all Herdr rules and CLI commands.
- Do **not** edit Herdr's shipped `main` layout or shipped mods; derive `custom` from `main`.
- Do **not** modify `settings.json` or `keys.json` unless explicitly asked.
- Never symlink mod folders: Herdr loads JS through symlinks but not icons. Always copy files.
- Exclude generated type/editor files (`gpui-kit.d.ts`, `herdr.d.ts`, `jsconfig.json`) when copying mods.

## 1. Install Mods

Install the following mods (`main` branch) by copying each upstream `mods/<name>/` directory into `~/.config/herdr-app/mods/<name>/` (keeping layout wiring controlled exclusively by Step 2 below):

| Mod | Role | Upstream Path |
| :--- | :--- | :--- |
| `better-sidebar` | Combined Spaces & Agents sidebar (`view: "lists"`) | <https://github.com/munza/herdr-mods/tree/main/better-sidebar> |
| `better-files` | Right-panel file browser and center file viewer | <https://github.com/munza/herdr-mods/tree/main/better-files> |
| `better-changes` | Right-panel Git changes and center diff viewer | <https://github.com/munza/herdr-mods/tree/main/better-changes> |
| `better-icons` | Optional Material Icon Theme pack used by `better-files`, `better-changes` & `sftp` | <https://github.com/munza/herdr-mods/tree/main/better-icons> |
| `sftp` | `hc`-aware right-panel SFTP/SCP browser and `Files \| Changes \| SFTP` panel switcher | <https://github.com/RolinShmily/herdr-sftp/tree/main/mods/sftp> |

When updating an already-installed mod, preserve any existing `settings` block in its `~/.config/herdr-app/mods/<name>/mod.json`.

## 2. Build the `custom` Layout from Shipped `main`

1. If `~/.config/herdr-app/layouts/custom.json` does not exist yet, clone the currently installed shipped `main` layout so upstream Herdr updates are inherited:

   ```sh
   herdr-app do layout.clone '{"name":"main","as":"custom"}'
   ```

   If `layouts/custom.json` already exists, update it in place instead of creating another clone.

2. Apply only these panel and sidebar changes on top of `main` (keep `brand`, `sidebar-footer`, `tabs`, `main` pane frame, `status`, sizes, padding, borders, and look fields untouched):
   - **`sidebar-lists` (`children`)**: remove the separate `agents` block (`id: "agents"`), and replace the `spaces` block's `content` with:

     ```json
     {
       "mod": "better-sidebar",
       "props": {
         "view": "lists"
       }
     }
     ```

     Keep `id: "spaces"`, `size: { "weight": 1 }`, and `min: 90`.
   - **`panel` (`column`)**: set `"gap": 6` and prepend the 34px panel switcher block above `panel-body`:

     ```json
     {
       "id": "panel-tabs",
       "type": "block",
       "content": {
         "mod": "sftp",
         "props": {
           "view": "switcher"
         }
       },
       "size": {
         "px": 34
       }
     }
     ```

   - **`panel-body` → `files`**: change `content` to `{ "mod": "better-files" }`.
   - **`panel-body` → `changes`**: change `content` to `{ "mod": "better-changes" }`.
   - **`panel-body` → `sftp`**: add the SFTP block to `panel-body.children`:

     ```json
     {
       "id": "sftp",
       "type": "block",
       "content": {
         "mod": "sftp"
       }
     }
     ```

3. Undo the two things the clone inherits that would hide or duplicate the panel:
   - **Unhide `panel`**: shipped `main` carries `"hidden": true` on `panel`. Remove that field (keep `size`, `min`, `max`, `gap`), otherwise the panel and its `Files | Changes | SFTP` switcher stay invisible on first switch and the recipe cannot be verified.
   - **Remove the auto-docked `better-changes` copy**: the first time Herdr sees a mod folder whose `mod.json` declares `"place": "right"` (as `better-changes` does), it docks one extra copy into the shown layout as a root-level sibling of `sidebar` / `work`, with a random id and no props. Delete that root-level block; the `panel-body` → `changes` block wired above is the only copy the recipe wants. Removing it is safe because `seen.json` then records the mod and Herdr stops re-docking it.

## 4. Verify & Activate

Validate every installed mod before switching:

```sh
herdr-app check ~/.config/herdr-app/mods/better-sidebar
herdr-app check ~/.config/herdr-app/mods/better-files
herdr-app check ~/.config/herdr-app/mods/better-changes
herdr-app check ~/.config/herdr-app/mods/better-icons
herdr-app check ~/.config/herdr-app/mods/sftp
```

Switch to `custom` and confirm there are no layout or mod errors:

```sh
herdr-app do layout.switch '{"name":"custom"}'
herdr-app status
```

Done when `herdr-app status` reports `"layout": "custom"` and `"errors": []`, and the screenshot shows one sidebar (Spaces/Agents in one block) and one right panel with the `Files | Changes | SFTP` switcher.
