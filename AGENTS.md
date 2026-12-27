## Known bugs

- Open bugs, how to make them happen and what is ruled out: `docs/KNOWN-BUGS.md`. Read the entry before you work on a bug, add new bugs there, and remove an entry in the pull request that fixes it.

## Pull requests

- Never make a PR unless the developer explicitly asks you to do so
- Never open PRs as drafts
- Any work that alters the UI (layout, styling, routing, visible copy, or rendered data) must include screenshot proof in the PR body. Capture the changed screen after the fix so reviewers can see the result without checking out the branch. Include a before screenshot when it makes the bug obvious.
- Upload pictures and videos to GitHub. Never commit PR-only screenshots, and never push a branch to host them. Reference the files in the body, then attach them (`gh` 2.103 has `--attach`), and each reference becomes a GitHub upload:

  `gh pr edit <number> --body-file body.md --attach ./before.png --attach ./after.png`
- Conventional commit titles, plain language:
  `fix(coop): placed chalices show up for both players`
- After deleting something, if it was never pushed to remote, don't bother mentioning it to avoid unnecessary context for readers.
- Body: the problem in a sentence or two, then how you fixed it. After every other section, end with this exact final line:

  `Model: <name> · Harness: <harness>`

  Example: `Model: GPT-5.6 · Harness: Codex`

  If subagents did material work, append them on the same line:
  `Model: GPT-5.6 · Harness: Codex · Subagents: Comment Sicko (gpt-5.6-sol-xhigh)`

  Do not omit this line. Playbook PR templates (Why/Scope/…) do not replace it.
- Commits carry no model attribution: no `Co-Authored-By` line for a model and no "Generated with". Contributor credit is for people. The model goes in the PR body's final line only.
