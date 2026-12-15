# Chat pack (claude.ai)

Advice for choosing a model and keeping chats small in the claude.ai chat. **It is advisory only.** No saving has been measured, and the pack has not been tried inside claude.ai.

## What chat cannot do

Chat is not Claude Code. In a claude.ai chat, Claude **cannot read `CLAUDE.md`**, **cannot run local tools**, hooks or `notostack`, and cannot see your ledger or any usage limit. Nothing here is routed, measured or enforced for you. The other parts of notostack (the router, the ledger, the hook, the shared rules file) work in Claude Code and on the command line only. This pack gives you the same advice to follow by hand.

## How to use it

1. Open claude.ai, create a Project, and paste the contents of [`project-instructions.md`](project-instructions.md) into the Project's instructions.
2. Pick the model yourself, per task, with the table below.
3. Follow the habits at the end of this page.

## Which model for which task

You choose the model in the chat's model picker. The table is what the notostack router returns for each task type when only Claude models are available, for a small task (about 2,000 tokens, a screen or two of code) and a large one (about 100,000 tokens, many files). It is generated from the same rules as the command line, and a test fails if the table and the rules disagree. The sizes are rough, and the thresholds behind them are untuned defaults.

| Task | Small | Large |
|---|---|---|
| trivial | Haiku | Haiku |
| explain | Haiku | Haiku |
| edit | Haiku | Haiku |
| debug | Haiku | Sonnet |
| review | Haiku | Haiku |
| refactor | Haiku | Sonnet |
| design | Sonnet | Opus |

Task types: `trivial` (rename, format, one-line answer), `explain` (what does this do), `edit` (a small change), `debug` (find why something fails), `review` (read a change and comment), `refactor` (restructure existing code), `design` (plan a new structure). If a Haiku answer is wrong or shallow, move up one model for that task.

## Habits that keep chats small

These hold for any chat: each reply is produced from the whole conversation so far, so a long chat costs more per message.

- Start a new chat for each task instead of continuing an old one.
- Paste or attach only what the task needs: the function and its callers, not the whole repository.
- Ask for the changed lines or a diff instead of whole files.
- Ask for short answers when you do not need an essay.
- Put stable background (what the project is, your conventions) in the Project instructions once, instead of repeating it in every chat.

This pack makes no claim about plan limits, caching or how Projects store files, because none of that was verified here.
