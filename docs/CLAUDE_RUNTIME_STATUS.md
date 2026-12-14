# Claude Code activity status

Claude transcript history and live activity have different sources of truth:

- Completed replies and completion counts require a final assistant answer in the transcript. Runtime metadata cannot create a completed turn.
- Built-in local commands such as `/compact` and `/resume` are not AI requests. XML command messages and metadata remain excluded. Custom slash commands are still eligible requests.
- Supplemental thinking after a completed reply must not reopen that turn.
- When available, `~/.claude/sessions/*.json` provides activity metadata. Both PID and Linux process start ticks must match `/proc/<pid>/stat`; a surviving file or reused PID alone is insufficient.
- A validated idle record newer than the pending request clears the activity indicator. A validated working record keeps long tasks active, regardless of transcript age.
- A dangling request with no current runtime record becomes `unknown` / `状态待确认` after 120 seconds without log updates. This is uncertainty, not successful completion. Installations without a sessions registry retain transcript-based behavior.

The December 2026 incident combined raw local commands being parsed as prompts and abandoned prompts retaining their last active status indefinitely. Regression tests cover local commands, late thinking, idle runtime overrides without fabricated completion, long-running tasks, and PID reuse. Historical transcript content is never rewritten by the runtime overlay.
