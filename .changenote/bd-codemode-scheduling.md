---
codemode: patch
---

Use Promise.all in bd Blood Script to run up to four independent tools at once. Runs no longer end automatically after 120 seconds. Press Esc to interrupt; per-tool limits still apply. Await dependent calls explicitly, including Bash commands.
