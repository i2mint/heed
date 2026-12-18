# For AI agents

`heed-feedback` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `heed-review`

Publish media (a video, audio takes, images) as a public review page with a persistent comment thread under it, send the link to someone who has no account (a writer, a client, a collaborator), and read their comments back so you can act on them. Use when the user asks for “a page where X can comment on the video”, “get feedback from  on this cut”, “let them pick a voice in the comments”, “a review link”, “share this for comments”, “what did  say about the video”, or when a published review page needs a new cut on the same link. Not for the owner’s private reading (that is annals-publish).

```bash
gh skill install i2mint/heed heed-review --agent claude-code
```

Source: [`heed/data/skills/heed-review`](https://github.com/i2mint/heed/tree/HEAD/heed/data/skills/heed-review) (bundled with the pip package).

The bundled skills are also on disk after `pip install heed-feedback`, under the package’s `data/skills/` directory; link them into an agent without network access with `skill link-skills <that directory>`.

## Instruction files

Files agents read before working in this repository.

- [`CLAUDE.md`](https://github.com/i2mint/heed/tree/HEAD/CLAUDE.md): read by Claude Code

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://i2mint.github.io/heed/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`heed-feedback.md`](https://i2mint.github.io/heed/heed-feedback.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://i2mint.github.io/heed/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)
