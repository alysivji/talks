---
name: google-slides-editor
description: Read and edit Google Slides decks in place via the Slides API — dump slide text/notes, find & replace, rewrite text boxes, set speaker notes, add/delete/duplicate/reorder slides, insert images, or send raw batchUpdate requests. Use when the user shares a docs.google.com/presentation link or asks to change their Google Slides.
---

# Google Slides Editor

Agent-agnostic: everything goes through one CLI, `scripts/slides.py` (needs [`uv`](https://docs.astral.sh/uv/); deps install automatically).

```sh
S=skills/google-slides-editor/scripts/slides.py   # path relative to repo root
$S dump <url-or-id>                               # ALWAYS start here
```

## Workflow

1. `dump` the deck. Output is JSON: per slide `n` (1-based), `id`, `elements` (`id`, `kind`, `placeholder`, `text`), `notes`.
2. Plan the edits; confirm with the user before deleting slides or large rewrites.
3. Apply with the commands below.
4. `dump` again to verify text, and `thumbnail` changed slides to verify formatting; report what changed per slide.

## Commands

| Command | Purpose |
|---|---|
| `dump P` | Read deck structure + text + speaker notes |
| `replace P "old" "new" [-i]` | Find/replace across the whole deck (keeps formatting) |
| `set-text P <elementId> "text"` | Overwrite one shape's text (loses run-level formatting; prefer `replace` for small tweaks) |
| `notes P <slide> "text"` | Set speaker notes |
| `add-slide P [--layout TITLE_AND_BODY] [--at N]` | New slide; prints id. Then `dump` to get its placeholder ids |
| `duplicate-slide P <slide>` | Copy a slide (great for reusing the deck's styling); prints new id |
| `move-slide P <slide> <pos>` | Reorder |
| `delete-slide P <slide>` | Delete |
| `add-image P <slide> <url-or-path> [--x --y --w --h]` | Insert image (points; 16:9 slide is 720×405; fits inside w×h keeping aspect). Local files are uploaded to Drive temporarily, then deleted |
| `thumbnail P <slide>... [--out DIR]` | Save PNG previews — use to check layout/formatting after edits |
| `batch P file.json\|-` | Raw [batchUpdate requests](https://developers.google.com/slides/api/reference/rest/v1/presentations/request) for anything else (styling, tables, shapes) |

`P` = full URL or presentation ID. `<slide>` = 1-based number or slide object id.
Use `\n` in text via `$'line1\nline2'` in the shell.

## One-time setup

1. https://console.cloud.google.com → create/select a project.
2. Enable **Google Slides API**.
3. **APIs & Services → OAuth consent screen**: External, add yourself as a test user.
4. **Credentials → Create credentials → OAuth client ID → Desktop app**.
5. `cp .env.example .env` at the repo root and fill in `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`.
   (Alternative: save the downloaded JSON as `~/.config/google-slides-editor/credentials.json`.)
6. `$S auth <any-presentation-id>` → approve in browser. Token is cached in `~/.config/google-slides-editor/` (override with `GSLIDES_CONFIG_DIR`).

## Gotchas

- `set-text` drops bullets/size from the original text. To add slides that match the deck, `duplicate-slide` an existing one and use `replace` (keeps formatting), then `thumbnail` to check.
- Image URLs must be publicly reachable; local paths need the Drive API enabled in the same Cloud project.
- Grouped elements are flattened in `dump`; edit by element id.
- Changes are live immediately — there is no undo via API; use Google Slides' version history if needed.
