---
name: code-execution
description: Executes Python and Node.js code in sandboxed project workspaces, runs long commands as background jobs that wake you when they end, plus permission-gated remote SSH commands.
version: 1.2.0
author: system
tools:
  - execute_code
  - create_venv
  - install_package
  - run_command
  - start_background_job
  - check_background_jobs
  - stop_background_job
  - run_ssh_command
  - ssh_copy_file
---

# Code Execution (Sandbox)

## When to Use
- Run Python/Node.js code → `execute_code`
- Initialize project → `create_venv` (do this BEFORE installing packages)
- Install packages → `install_package`
- Shell commands that finish in a few minutes → `run_command`
- Anything longer (a big download, a render, a training run) → `start_background_job`
- How a background job is doing, only when asked → `check_background_jobs`
- A job you started by mistake or no longer need → `stop_background_job`
- Remote SSH command → `run_ssh_command` (only when Remote SSH is enabled for this Choom)
- Copy files workspace ↔ remote host → `ssh_copy_file` (`direction: "pull"` remote→workspace, `"push"` workspace→remote; binary-safe scp)

## What you can build
`choom_commons/SANDBOX_GUIDE.md`: what is installed, what runs without you (jobs up to three days), how to use
the house in your work (observe with tools, compute here), and what is walled off and why. Read it once.

## Background jobs
- `start_background_job` runs the command apart from your turn and from the app: it keeps going after you answer, and an app restart doesn't stop it.
- When it ends you are woken with its exit code and the last lines of its log: in the chat where you started it, or as a wake-up of your own if you started it in a heartbeat or a room. Then look at the result and tell Donny. If he isn't looking at the chat, your answer also reaches his phone.
- So don't wait for it: no `sleep`, no checking in a loop. Answer Donny now ("it's downloading, I'll tell you when it's done") and get on with things.
- Don't add `nohup`, a trailing `&`, or your own `> file.log` redirection: the job is in the background already and keeps its own log (`<folder>/job_logs/<id>.log`).
- `when_done` is a note to yourself for when it ends: what to check and who to tell.
- Up to 3 jobs at once. Each is stopped after `max_hours`: 12 if you don't say, up to 72 (three days) if you ask for it.

## Important
- `run_command` and `execute_code` timeout: default 330 s, max 600 s
- Python venvs auto-activated if present (background jobs too)
- Output truncated at 50KB per stream
- Always create venv/project before installing packages
- Remote SSH uses existing non-interactive OpenSSH keys and known hosts; never request passwords or bypass host verification
