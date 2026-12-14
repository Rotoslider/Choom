# Choom

A self-hosted AI companion framework with persistent memory, image generation, text-to-speech, and Signal messaging integration. Built with Next.js, Prisma, and a Python Signal bridge.

Each AI persona ("Choom") can have its own LLM model, voice, image style, and memory space. Chooms are agentic — they autonomously chain tools across multi-step tasks, searching the web, writing files, generating images, running code, and managing your calendar without manual prompting between steps. **Chooms can also delegate tasks to each other** — an orchestrator Choom can assign research to one agent, coding to another, and image analysis to a third, then synthesize the results. They can also **hold live group conversations** — you and two-or-more Chooms in one shared, turn-based room, with cross-device continuity between the web app and Signal. Talk to them through the web UI or via Signal messages.

All 133 built-in tools are organized into 31 modular **skills** with progressive disclosure — the LLM only sees detailed documentation for skills relevant to the current request, saving ~3,400 tokens per message. Skills can be enabled/disabled, custom skills can be created via a visual builder, and external skills can be installed from GitHub with safety verification.

## Watch the tour

[![Watch the 12-minute tour of Choom on YouTube](docs/screenshots/web/choom-tour.webp)](https://youtu.be/Cr5xdvDn5jo)

**[Choom: a technical tour](https://youtu.be/Cr5xdvDn5jo)** (12 minutes, YouTube). Memory, ForgeRAG, image generation, voice, Home Assistant, Signal, group rooms, local and online models, and skills, with each Choom presenting her own specialty from the Looking Glass hologram. All of it runs off-grid, on solar.

![Chat Interface](docs/screenshots/chat-interface.png)

## Features

- **Multi-Agent Collaboration**: Chooms delegate tasks to each other via the `choom-delegation` skill — an orchestrator sends work to specialists (researcher, coder, vision analyst) and synthesizes results. Recursive delegation prevention, iteration caps (`<!-- max_iterations: N -->`), and delegation continuation (resume timed-out tasks with full context) keep workflows controlled
- **Group Chat Rooms**: You and two-or-more Chooms in one shared, turn-based conversation (a `/rooms` page in the web app). Speaker selection is round-robin with `@mention` targeting and a `[PASS]` option; **bounded auto-rounds** (0–50, adjustable on the fly; 3 for a room a Choom creates) let Chooms riff off each other before pausing for you, and cap a Choom's own `talk_with_sisters` run in that room too, with a **Keep going** button. Each Choom keeps its own voice (sequential per-speaker TTS, no overlap), LLM, memory (`companionId`), and full tool access. Generated images auto-save to a shared per-room folder so siblings can `analyze_image` them. **Cross-device**: a `group:` prefix on Signal routes into the same room (shared DB), so you can switch phone↔computer mid-conversation. **Roster management**: name a room with `talk_with_sisters(room: …)` and it persists; including a new sister in `sisters` adds her to that room (she sees the full backlog); a Choom can `join_room` to add **herself** to any existing room (no invite needed — `list_my_rooms` shows both her rooms and the ones she can join, and naming an unfamiliar room in `talk_with_sisters` joins her in the same step) and `leave_room` to bow out (history kept, rejoinable); `rename_room` and `set_room_topic` (a pinned one-liner injected into every turn) let Chooms shape their space. The owner removes a Choom (or archives a room, keeping history) from the `/rooms` UI or via Signal (`remove <Name> from <Room>`), and gets a Signal ping when a Choom **self-starts** a room so you can join. Chooms can start, join, rejoin, or schedule a return to rooms via the `group-chat` skill (`talk_with_sisters`, `list_my_rooms`, `read_room`, `join_room`, `leave_room`, `rename_room`, `set_room_topic`) — useful for autonomous sibling check-ins (works during self-scheduled wakeups, where they can also queue a `schedule_self_followup` to pop back in)
- **Multi-Choom**: Create distinct AI personas with custom system prompts, voices, and LLM backends
- **Persistent Memory**: Vector-based semantic memory (SQLite + ChromaDB) with per-Choom isolation
- **Unified Cross-Session Context**: A Choom is ONE person across every surface. Every turn auto-injects two background blocks: **`RELEVANT MEMORIES`** — top semantic matches from long-term memory for the current message (read-only recall; nothing is auto-written, and the memory tools remain for deeper searches) — and **`YOUR OTHER CONVERSATIONS`** — a size-capped digest of her other recently-active threads: other chat windows, Signal, delegated work, autonomous wake-ups, and group rooms (both directions — she carries 1:1 context into rooms and room context back into 1:1). Heartbeats, self-followups, briefings, and cron fires all land in ONE persistent `[Autonomous]` chat per Choom instead of minting a new thread per fire. Output-layer guards keep small local models honest as the prompt grows: a cross-turn near-verbatim repeat catch with a fresh-reply retry, stage-direction fabrication detection (`*[taking camera snapshot]*` without a real tool call triggers a corrective nudge; innocent roleplay never matches), a zero-tool completed-action claim catch ("I just ran the scan" + an invented listing with no tool call → retry narrowed to the ONE claimed tool; honest recaps of past actions never match), a fabricated-result catch for busy turns (quoting a result from a tool that never ran this turn — even when other tools did — forces the real call; claims about tools that actually ran never match), and intent-targeted tool forcing (when the ask names one clear tool, the first forced call exposes only that tool — no more junk-tool picks under a broad force). The integrity guards are one-shot and self-aware: a verbal completion claim counts as fabrication only when it maps to a tool that did NOT run this turn (an honest end-of-turn recap of work that really ran never fires), corrective nudges state they are automated checks (so the model doesn't apologize to the user for a callout the user never made), a reply that answers an integrity nudge with an apology ends the turn instead of being re-nudged (the apology-spiral incident: "sorry I misled you" re-matched the hedge regex, each STOP bred a longer apology, and the turn melted down into six near-identical blocks), and a sentence-level degeneration cut collapses within-completion repetition loops — three near-verbatim long sentences confirm a loop and the text is cut back to the first repeat
- **Image Generation**: Stable Diffusion Forge integration with selfie mode, LoRA support, and LLM-guided sizing
- **Text-to-Speech**: Streaming TTS via Chatterbox/Fatterbox with per-Choom voice selection. **Per-message playback**: every Choom response in 1:1 chats and group rooms gets a play/stop button — audio is generated on demand in the author's voice and cached to disk, so past conversations (including rooms the Chooms ran on their own) can be listened to any time. **Mute silences everything**: the mute button broadcasts to a global audio-player registry — the 1:1 stream, room queues, per-message playback, and any player orphaned by page navigation (a long agentic turn survives leaving the page by design; its TTS instance is disposed on unmount so it can't keep talking where the new page's mute button can't reach it)
- **Speech-to-Text**: Whisper-based transcription with push-to-talk, toggle, and VAD modes
- **Looking Glass Hologram**: The Chooms as moving 3D reliefs in a Looking Glass Portrait. Whoever is talking comes to the glass and speaks in her own voice with lip sync, expressions and moments that fit what she is doing; the Chooms in a group room share a stage; you can talk to them at the tower ("OK Aloy", "OK Chooms"). See [Looking Glass Hologram](#looking-glass-hologram)
- **Signal Bridge**: Two-way messaging through Signal, including voice transcription, image delivery, and image forwarding for vision analysis. **Continuous conversation across surfaces**: a Signal message continues the Choom's most-recently-active 1:1 chat — the one you had open on the web — instead of starting a fresh, context-less thread. Heartbeat/briefing/automation output lives in the Choom's persistent `[Autonomous]` chat, which never hijacks Signal routing: replying to a heartbeat continues your real conversation, and the Choom knows what she just said through the cross-session awareness block. **Cross-surface routing**: an un-addressed Signal message (no name) goes to whichever Choom you most recently had a *genuine* conversation with on **any** surface, web or Signal — so chatting with Eve on the web then texting carries the thread to Eve. Heartbeats and self-followups are ignored for this (they can't hijack who answers); name a Choom to switch. Group scratch chats (archived) and per-task delegation chats are excluded, so jumping into a group room or a delegation and back never hijacks your 1:1 thread; `group:` Signal messages route to the shared room on their own path
- **Smart Home (Home Assistant)**: Full integration with Home Assistant for reading sensors, controlling lights/switches/climate, viewing history trends, and ambient home awareness. Three-layer environmental awareness: system prompt injection (every LLM call knows the current home state), heartbeat monitoring (periodic checks with intelligent reasoning), and conditional automations (trigger actions based on sensor thresholds). Includes an Entity Browser in Settings and works from both the web UI and Signal. See the [Smart Home Guide](#smart-home-home-assistant-1) for setup and usage
- **Scheduled Tasks**: Cron-driven morning briefings, weather checks, aurora forecasts, health heartbeats, and YouTube music downloads. Custom heartbeats support **per-task model routing** — assign a fast/cheap model to simple tasks (selfies, reminders) while keeping the Choom's primary model for complex work
- **Google Integration**: Full Google Workspace access — Calendar (CRUD), Tasks, Sheets, Docs, Drive, Gmail (read/send/draft/search/archive/reply), Contacts (search/lookup), and YouTube (search/video details/channel info/playlists) — 35 tools via OAuth2
- **Skills Architecture**: 133 built-in tools organized into 31 modular skills with 3-level progressive disclosure — Level 1 (one-line summaries, always sent), Level 2 (full docs, injected on match), Level 3 (reference files, on demand). Custom skills via visual builder, external skills from GitHub with safety scanning. See the [Skills Guide](SKILLS-GUIDE.md) for details
- **Agentic Tool Loop**: Chooms autonomously execute up to 50 tool-call rounds per turn by default (configurable per-Choom via `<!-- max_iterations: N -->` in the system prompt, or per-project via `maxIterations` in `.choom-project.json` — an explicit setting always wins over the defaults and is never silently moved) — chaining memory lookups, web searches, image generation, file operations, calendar updates, and more in a single response. Includes automatic nudging (retries with `tool_choice=required` if the LLM describes a tool instead of calling it), tool call deduplication, parallel execution of read-only tools, and smart completion detection
- **Planner Mode**: Complex multi-step requests (e.g., "research solar panels and write a comparison report") are automatically detected and broken into structured execution plans with real-time progress display, step-by-step watcher evaluation, and automatic retry/rollback on failure
- **Automation Builder**: Visual drag-and-drop builder for creating scheduled task chains — combine any tools into multi-step automations with cron scheduling, interval triggers, template variables (`{{prev.result.field}}`), per-Choom targeting, and **conditional triggers** (weather, time range, day of week, calendar) with cooldown support. See the [Conditional Triggers Guide](CONDITIONAL-TRIGGERS.md) for details. Managed from Settings > Automations
- **Model Profiles**: Per-model parameter defaults (temperature, topP, maxTokens, topK, repetitionPenalty, enableThinking) that auto-apply when a Choom or project uses a different model. Built-in profiles for ~18 known models (NVIDIA, Anthropic, OpenAI) plus user-created custom profiles. Vision profiles configure per-model image dimension limits and supported formats
- **Vision (Optic)**: Image analysis via vision-capable LLM (workspace files, URLs, or base64) with automatic resizing based on vision model profile (configurable per-model, not hardcoded)
- **Image Attachment**: Attach images in the web GUI (paperclip, drag-and-drop, clipboard paste) or send via Signal for Optic analysis
- **Project Management**: Live dashboard for workspace projects with per-project iteration limits, auto-refresh, automatic Choom assignment tracking, and project rename tool. **Per-chat working folder**: with no project active a Choom defaults to her own `selfies_<name>/` folder (and `choom_commons/` for cross-Choom work) — no forced "home project" leaking into unrelated chats. Pin a project for a whole conversation either from the **"Working in" dropdown** in the chat header or just by **saying "we're working in project X"** (the project is stored on the chat and persists across messages — and across the web↔Signal boundary, so you can set it from your phone). A Choom can still create a dedicated project with `workspace_create_project` whenever the work genuinely warrants one
- **Code Sandbox**: Execute Python and Node.js code in workspace projects with venv/npm support, package installation, timeout enforcement, and output truncation
- **Background Jobs**: A Choom starts a long command (a big download, a render, a training run) with `start_background_job`; it runs apart from the app, survives app restarts, and when it ends she is woken with its exit code and the end of its log, in the chat where she started it (and on Signal when that chat isn't open on screen)
- **Undo**: A Choom can take a mistake back herself. A cancelled follow-up is restored whole with `restore_self_followup`; cancelling all of them asks first. A workspace file that was replaced or deleted is kept in `.file_history` and `workspace_restore_file` brings it back; an empty write over a file that has text is refused. `cancel_reminder` removes a reminder set by mistake.
- **Remote SSH Access**: Per-Choom opt-in SSH access through the owner's configured OpenSSH client, managed in **Edit Choom → Permissions**
- **Web Scraping & Downloads**: Full JavaScript-rendered page scraping via headless Chromium (`scrape_page_content`) with text extraction and image discovery — works on SPAs, product pages, and dynamic sites. Also static HTML image scraping (`scrape_page_images`), image downloads with WebP-to-PNG auto-conversion (`download_web_image`), and file downloads (`download_web_file` for PDFs, docs, etc.)
- **PDF Generation & Reading**: Markdown-to-PDF with embedded images (`![caption](path)` syntax + explicit images array) via pdfkit; text extraction from PDFs via `pdftotext` with optional page range
- **Context Compaction**: Two-layer context window management — cross-turn summarization of old messages into a rolling LLM-generated summary, plus within-turn truncation of stale tool results during agentic loops
- **External LLM Providers**: Connect to Anthropic, OpenAI, NVIDIA Build, or custom OpenAI-compatible APIs per-Choom or per-project with provider presets, API key management (with visibility toggle), and a full Anthropic Messages API adapter. Each Choom supports two fallback models (any mix of local and cloud) for automatic failover on timeout/error. **Per-task model routing** allows individual heartbeats and scheduled tasks to use a different model/provider than the Choom's default — use a fast local model for selfies while keeping a cloud model for research. Provider API keys are resolved from settings at chat time and read from `bridge-config.json` as fallback for Signal bridge parity
- **Heartbeat Deferral**: Scheduled heartbeats automatically defer when the user is actively chatting, preventing concurrent responses to the same conversation
- **Markdown Rendering**: Chat messages rendered with `react-markdown` and `react-syntax-highlighter` (oneDark theme) for proper code blocks, tables, lists, links, and headings
- **LLM Fallback Redundancy**: Each Choom can have two fallback LLM models (local or cloud) that automatically activate on timeout or connection failure. Fallback timeouts are halved for fast failure cascade. A successful fallback is retried before advancing to the next in the chain. Works across all execution paths — direct chat, Signal, delegation, cron jobs
- **Execution Traces & Nightly Doctor**: Every agentic loop execution writes a structured JSON trace capturing tool calls (with duration, fine-grained error class — auth, rate_limit, timeout, network, upstream_4xx/5xx, template, permission_block, blocked_reissue and the original classes — parallel flag), nudges, fallbacks, compaction events, per-phase wall-clock (LLM prefill vs decode vs tool execution vs prep), and token usage including the largest single-call prompt. A nightly diagnostic job (22:00) analyzes traces (reclassifying historical ones with the same patterns), computes daily aggregates, separates contract-gate blocks and disabled-tool reissues from real failures so protection working never reads as breakage, tracks in-request recovery so discovery round-trips ("file not found + here's the listing" answered by a correct retry) count as the system working and only true dead ends drive problem-tool flags, flags blank-wall errors (failure messages with no actionable guidance) as concrete fix-at-source items, reports a time split showing where the wall-clock went with drill-in pointers to the slowest single LLM call and biggest prompt, detects anomalies, and sends a report via Signal
- **Presence Engine**: Makes Chooms feel genuinely alive through principled action selection and self-driven growth. **UCB1 multi-armed bandit** selects from 11 heartbeat action types (check-in, curiosity share, memory echo, encouragement, challenge question, philosophical reflection, and more) — balancing "do what works" with "try something new" instead of random repetition. **Anti-repetition injection** excludes the last 5 heartbeat topics from each new prompt. **Post-heartbeat scoring** (0.1–1.0 based on response quality and tool usage) feeds back into UCB1 learning, with **deferred reward** (+1.0 bonus) when the user actually responds. **Sibling journal** enables async Eve↔Genesis conversations with a Three-Turn Thread Rule (thesis → antithesis → synthesis → new topic from 25-topic pool) that prevents agreement loops and forces genuine intellectual growth. **Personality drift layer** — each Choom maintains a growth journal that evolves over time and gets injected into their system prompt as `## WHO I'M BECOMING`. **Relationship memory** type stores emotional context ("user gets excited about astronomy") to inform future interactions. **Selfie anti-repetition** queries the last 20 image prompts, extracts overused keywords, and injects diversity instructions + negative prompt exclusions. See the [Presence Engine Guide](#presence-engine) for details
- **Web Search**: Brave Search, SerpAPI (Google), or self-hosted SearXNG with automatic cascading fallback (e.g., Brave → SerpAPI → SearXNG). Configure all three and the system auto-switches on 429/5xx errors
- **Habit Tracker**: Log daily activities via Signal or chat (e.g., "habit went to Walmart", "habit took a shower"). Structured storage in SQLite (not vector memory) with category auto-detection, location/quantity extraction, streak tracking, and a dedicated `/habits` dashboard with GitHub-style activity heatmap, daily trend charts, category pie charts, and top activities breakdown. 11 default categories (vehicle, hygiene, shopping, outdoor, maintenance, health, food, travel, social, finance, alcohol) with customizable icons and colors. **Category management**: rename, merge duplicates (select 2+ → pick target), delete, and create new categories from the UI. Auto-syncs category list from entry data so orphaned categories (e.g., LLM typos like "beverages" vs "beverage") surface for cleanup. 5 tools: `log_habit`, `query_habits`, `habit_stats`, `manage_categories`, `delete_habit`
![Habit Tracker](docs/screenshots/habit-tracker.png)

- **Token Usage Tracking**: Per-request token counting across all LLM providers (local and cloud). Captures prompt tokens, completion tokens, iterations, tool calls, duration, and source (chat/delegation/heartbeat). Exact counts from providers that return usage data (Anthropic, OpenAI); character-based estimation (~4 chars/token) for providers that don't (LM Studio, NVIDIA). Provider attribution tracks the actual provider that served each request through all routing layers (per-task override, simple task routing, LLM fallback) for accurate By Provider breakdowns. Dedicated `/usage` dashboard with breakdowns by Choom, model, provider, and source; daily trend area charts; cost estimates for paid providers. Filter by period, Choom, model, or provider

![Token Usage Dashboard](docs/screenshots/Token-Usage.png)

- **Mobile-Friendly Web UI**: The web app is responsive for phone use (e.g. over ngrok while traveling). The chat input stacks into a full-width box + tool row on phones; the main sidebar, the `/rooms` room list, and the `/settings` nav all become tap-to-close overlays instead of pushing content off-screen; settings panels stack their columns. A `device-width` viewport and `allowedDevOrigins` (LAN subnet, plus `*.local`) make a phone on the local network load the dev server correctly
- **LAN HTTPS (working mic off-box)**: The microphone needs a browser **secure context**, which is `https://` or `localhost` and nothing else — so `http://<lan-ip>:3000` leaves `navigator.mediaDevices` undefined and the mic button dead on every machine but the host. `pnpm lan:https` runs a small TLS front door on **:3443** that forwards to the untouched http dev server on 3000, so the mic works over the LAN without routing through ngrok, and the dev-server service, the ngrok tunnel and the server-side self-calls all keep working unchanged. `scripts/setup-lan-https.sh` issues the certificate with mkcert (covering `localhost`, the `.local` mDNS name and the current LAN IP) and prints how to trust the CA on the other machines — including Firefox, which ignores the OS trust store. The proxy forwards the real `X-Forwarded-For` and `Host`, so LAN devices still count as non-local for the settings confirmation above. See [Using Choom from another machine on the LAN](#using-choom-from-another-machine-on-the-lan-and-the-microphone)
- **Stream Recovery**: If the response stream dies mid-turn — a dropped wifi link, a flaky tunnel — the server doesn't care: it finishes the agent loop and persists the reply anyway. The UI used to drop that turn on the floor, leaving a question with no answer and nothing looking for one. Now a broken stream triggers a **resync**, polling `/api/chats/<id>/messages` with backoff out to ~3 minutes until the reply the server already wrote shows up. Deliberately a resync and **not** a retry: re-POSTing `/api/chat` would re-run the whole turn — tool calls, image generation, memory writes — racing the original that is usually still running, and leaving duplicate images behind. A newer send supersedes an in-flight recovery so it can never overwrite a turn you've moved past. Logic and rationale in `lib/stream-recovery.ts`, unit-tested in `__tests__/stream-recovery.test.ts`
- **Cross-Device Settings Safety**: The server (the box running Choom) is the single source of truth for config. On load, every browser **adopts the server's settings**, overwriting its own — so a stale/blank/off-site device can never silently push bad values back (this previously broke Home Assistant when a phone's empty config synced over the good one). Per-device cosmetics (theme, font size, animations, avatar, mic input mode) stay local. **Only the server itself (via localhost) may change config freely** — any other device (LAN Mac/phone, or off-site via ngrok) gets a **"Change server settings? — [Cancel] / [Yes, I'm sure]"** confirmation, enforced server-side. A blank value or empty list can never overwrite a real one. See [Cross-Device Settings & Safety](#cross-device-settings--safety)
- **Backup & Restore**: A daily 5am full backup snapshots `bridge-config.json`, the `.env` files, credentials, and `self_followups/` to `data/backups/daily/<date>/`, and a pre-change snapshot is taken before every settings write. **Settings → Backup** lists both trails (newest first) with one-click restore (which itself snapshots first, so it's undoable) and reset-to-defaults
- **Weather**: OpenWeatherMap integration with caching

## Project Structure

```
nextjs-app/
  app/
    page.tsx                        Main chat interface
    settings/page.tsx               Settings page (17 sections)
    skills/page.tsx                 Skills management page
    habits/page.tsx                 Habit tracker dashboard (heatmap, trends, categories)
    usage/page.tsx                  Token usage dashboard (by Choom, model, provider)
    rooms/page.tsx                  Group chat rooms (multi-Choom, turn-based, per-speaker TTS, keep-going)
    api/
      chat/route.ts                 Chat request prep: settings layering, provider/model + fallback resolution, history + compaction, project detection — then hands the turn to lib/chat-stream.ts
      group-chat/route.ts           Group-room orchestrator (speaker selection, auto-rounds, image auto-save, SSE)
      group-chats/                  Group room CRUD (rooms, participants, messages)
      tts/route.ts                  TTS proxy
      hologram/                     Looking Glass hologram feed (SSE), voice hand-off, mute
      stt/route.ts                  STT proxy
      chooms/                       CRUD for Choom personas
      chats/                        Chat management
      images/                       Image generation + gallery
      health/route.ts               Service health checks
      weather/route.ts              Weather API
      search/route.ts               Web search
      bridge-config/route.ts        Signal bridge config API
      homeassistant/route.ts        Home Assistant proxy (avoids CORS for Settings UI)
      upload/route.ts               Image upload for Optic analysis
      notifications/route.ts        Proactive Signal notifications
      projects/route.ts             Workspace project CRUD
      logs/route.ts                 Activity log persistence
      reminders/route.ts            Signal reminder management
      trigger-task/route.ts         Manual task trigger (cron/heartbeat Run Now)
      tasks/route.ts                Google Tasks integration
      services/                     Model/voice/checkpoint listing
      skills/                       Skills management API
        route.ts                    GET: list all skills, POST: create custom skill
        reload/route.ts             POST: hot-reload skill registry
        install/route.ts            POST: install external skill, DELETE: uninstall
        [skillName]/
          route.ts                  GET: detail, PUT: update, DELETE: remove
          test/route.ts             POST: execute tool with test args
          eval/route.ts             GET: auto-generate evals, POST: run evals
      automations/route.ts          CRUD + trigger for scheduled automations
      habits/route.ts               Habit tracker API (entries, stats, heatmap, categories)
      token-usage/route.ts          Token usage API (stats, filters, breakdowns)
  skills/
    core/                           31 built-in skill modules (SKILL.md + tools.ts + handler.ts)
      choom-delegation/             3 tools (delegate_to_choom, list_team, get_delegation_result)
      group-chat/                   8 tools (talk_with_sisters, list_my_rooms, read_room, search_rooms, join_room, leave_room, rename_room, set_room_topic — Choom-initiated group rooms)
      memory-management/            9 tools (remember, search, update, delete, stats, etc.)
      image-generation/             2 tools (generate, save; checkpoint switching, LoRA, self-portrait mode)
      web-searching/                1 tool (Brave/SerpAPI/SearXNG with auto-fallback)
      weather-forecasting/          2 tools (current weather, 5-day forecast)
      google-calendar/              4 tools (CRUD events)
      google-tasks/                 4 tools (list, get, add, remove)
      google-sheets/                5 tools (list, create, read, write, append)
      google-docs/                  4 tools (list, create, read, append)
      google-drive/                 5 tools (list, search, folders, upload, download)
      google-gmail/                 7 tools (list, read, send, draft, search, archive, reply)
      google-contacts/              2 tools (search, get contact details)
      google-youtube/               4 tools (search, video details, channel info, playlist items)
      workspace-files/              8 tools (read, write, list, create folder, create project, delete, rename, restore an earlier or deleted file)
      pdf-processing/               2 tools (generate PDF, read PDF)
      web-scraping/                 5 tools (scrape content w/ JS rendering, scrape images, download image, download file, fetch URL)
      image-analysis/               1 tool (vision analysis)
      code-execution/               9 tools (execute, venv, install, run command, background jobs: start/check/stop, SSH command, SSH copy)
      notifications/                2 tools (Signal notifications, heartbeat complete)
      reminders/                    3 tools (create, list, cancel reminders)
      plan-mode/                    3 tools (create, execute, adjust plans)
      home-assistant/               10 tools (state, entities, services, events, templates, history, logbook, camera snapshots, home status)
      habit-tracker/                5 tools (log_habit, query_habits, habit_stats, manage_categories, delete_habit)
      knowledge-graph/              9 tools (ForgeRAG: ask, search, smart search, page images, knowledge graph, collections, status)
      music-assistant/              5 tools (search, play, control, now playing, players)
      self-scheduling/              6 tools (own and room follow-ups: schedule, list, edit, cancel, restore a cancelled one)
      sister-mail/                  2 tools (check_inbox, leave_for_sister)
      printer-monitor/              4 tools (status, job history, files, camera snapshot)
      looking-glass/                4 tools (glass_move, glass_wear, glass_wish, glass_closet — the hologram)
      skill-loader/                 1 tool (open_skill — loads a skill's tools on demand)
  components/
    chat/                           Message display, input, image attachment, typing indicator, plan display
    sidebar/                        Choom list, chat list, edit panel, skills nav
    settings/                       17 settings tab components (incl. Smart Home, Automations)
    skills/                         Skill catalog, detail panel, creator dialog
    gallery/                        Image browser
    health/                         Service status dashboard
    logs/                           Activity log panel
  lib/
    store.ts                        Zustand state + persistence
    types.ts                        TypeScript definitions
    llm-client.ts                   LLM integration (supports extended params: topK, repetitionPenalty, enableThinking)
    memory-client.ts                Memory server client
    image-gen-client.ts             Stable Diffusion client
    tts-client.ts                   Streaming TTS with queue serialization + code block skipping
    hologram-bus.ts                 Live feed of Choom activity for the Looking Glass hologram (+ voice hand-off state)
    hologram-voice.ts               Browser side of the hologram voice hand-off and mute
    stt-client.ts                   Speech-to-text client
    weather-service.ts              Weather with caching
    homeassistant-service.ts        Home Assistant REST API client (states, services, history, prompt injection)
    web-search.ts                   Brave / SerpAPI / SearXNG (cascading fallback)
    tool-definitions.ts             LLM tool schemas + skill bridge functions
    tool-execution.ts               Tool dispatch for the chat route: ToolContext, executeToolCall (~40 legacy tools), skill-dispatch wrapper + contractGate, tool-doc builders, image-gen lock
    chat-stream.ts                  One chat turn over SSE: iteration caps, ToolContext + trace setup, planner phase, finalize (message save, token usage, execution trace)
    agentic-loop.ts                 The agentic while-loop: LLM streaming w/ three-phase timeouts, fallback chain, tool-call parsing/salvage, nudge ladders, pre-flight guards, parallel/sequential execution
    chat-context.ts                 Per-turn prompt context blocks: time, weather, HA summary, recent images, growth journal, auto-recalled memories, cross-session awareness
    chat-prompt.ts                  System prompt assembly: persona + tool-usage/persistence directives + context blocks + group-room rules
    chat-shared.ts                  Shared chat infrastructure: serverLog, contextBreakdown, smartMerge, GUI-activity markers, iteration constants
    vision-service.ts               Optic vision analysis (OpenAI vision API + sharp resize, configurable per-model dimensions)
    project-service.ts              Workspace project management (CRUD + rename)
    workspace-service.ts            Sandboxed file ops with path traversal prevention
    code-sandbox.ts                 Python + Node.js code execution sandbox
    anthropic-client.ts             Anthropic Messages API adapter
    model-profiles.ts               Built-in model profiles (LLM + vision), lookup helpers, merge functions
    compaction-service.ts           Two-layer context window compaction
    pdf-service.ts                  Markdown to PDF via pdfkit (with embedded image support)
    log-store.ts                    Activity logging (persisted to DB)
    skill-registry.ts               Skill loading, caching, indexing, progressive disclosure
    skill-handler.ts                Base handler class + SkillHandlerContext
    skill-loader.ts                 Pre-registration bridge (static imports for Turbopack)
    skill-eval.ts                   Auto-generated eval system (happy path, missing param, enum)
    skill-installer.ts              External skill fetch, verify, install from GitHub
    skill-sandbox.ts                Restricted context for external skills (scoped workspace, timeout)
    planner-loop.ts                 Multi-step plan creation + execution with watcher
    watcher-loop.ts                 Step evaluation, retry, rollback heuristics
    google-client.ts                Google API client (Calendar, Sheets, Docs, Drive, Gmail, Contacts, YouTube)
    playwright-service.ts           JS-rendered web scraping via headless Chromium (text + image extraction)
    execution-trace.ts              Structured trace logging for agentic loop diagnostics
  prisma/
    schema.prisma                   SQLite (Choom, Chat, Message, GeneratedImage, ActivityLog, HabitEntry, HabitCategory, TokenUsage)
    create-views.sql                SQLite views with human-readable timestamps (npm run db:views)
  services/searxng/                  Self-hosted SearXNG search engine (see services/searxng/README.md)
  services/signal-bridge/           Python Signal messaging daemon
    bridge.py                       Main daemon (signal-cli JSON-RPC socket)
    choom_client.py                 Choom API client with settings merging + user activity tracking
    signal_handler.py               Message routing + fuzzy name matching
    scheduler.py                    Cron tasks + heartbeat deferral + automation execution + nightly doctor
    nightly_doctor.py               Automated diagnostic analyzer (reads execution traces, detects anomalies)
    task_config.py                  Persistent task config
    yt_downloader.py                YouTube music downloader (yt-dlp + ID3 tagging)
    google_client.py                Google Workspace integration (Calendar, Tasks, Sheets, Docs, Drive, Gmail, Contacts, YouTube)
    config.py                       Environment config
    bridge-config.json              Task schedule + automations persistence
hologram/                           Looking Glass Portrait client (runs where the Portrait is plugged in; see hologram/README.md)
  launch.sh                         Opens it full-screen on the Portrait (Chrome kiosk) and starts server.py
  server.py                         Feed relay, speech proxy, voice heartbeat, Portrait buttons, display watchdog
  lenticular.js                     48-view quilt + lenticular interleave from the device calibration
  living.js                         Living portraits: RGB-D layers, idle motion, per-Choom particles, speech
  tools/                            Portrait assets: masks (U2-Net), depth (Depth Anything V2), view rebuilder
```

## Settings Hierarchy

![Settings Panel](docs/screenshots/settings-llm.png)

Settings resolve in seven layers. Each layer overrides the one before it. After the final model is resolved, a **model profile** is applied if the resolved model differs from the global default. The **context window** is resolved separately with live data: the serving endpoint is asked what the model actually supports — LM Studio reports the window a local model is *loaded* at (RAM-capped loads included), OpenRouter reports each model's real `context_length` (1M+ models resolve correctly) — cached hourly and fail-soft. Precedence: a user profile with the exact model id (your explicit override) > the endpoint's live answer > the static built-in profile. Serving-variant ids resolve to their family profile (e.g. `google/gemma-4-31b-qat` matches `gemma-4-31b-it`), and the global model's window is only ever clamped *down*, never silently raised above your slider.

```
Layer 1: Code Defaults (hardcoded)
    |
    v
Layer 2: Settings Panel (localStorage via Zustand)
    |
    v
Layer 2b: Global Provider (if provider set in settings)
    |
    v
Layer 3: Per-Choom Overrides (database)
    |
    v
Layer 3b: Per-Choom Provider (if Choom has llmProviderId)
    |
    v
Layer 4: Per-Project Provider (project metadata)
    |
    v
Layer 5: Per-Task Model Override (heartbeats, scheduled tasks)  <-- wins (LLM only)
    |
    v
Model Profile Application (if resolved model != global model)
```

### Layer 1 - Code Defaults

Hardcoded fallback in `store.ts` and API routes:

| Setting | Default |
|---------|---------|
| LLM Endpoint | `http://your-llm-host:1234/v1` |
| LLM Model | `local-model` |
| TTS Endpoint | `http://localhost:8004` |
| TTS Voice | `sophie` |
| STT Endpoint | `http://localhost:5000` |
| Image Gen | `http://localhost:7860` |
| Memory | `http://localhost:8100` |
| Weather | OpenWeatherMap, your configured location |

### Layer 2 - Settings Panel

User-configurable at `/settings`. The server is the source of truth: server-owned settings live in `bridge-config.json`, every browser adopts them on load, and off-site/LAN devices must confirm changes — see [Cross-Device Settings & Safety](#cross-device-settings--safety). Per-device cosmetics (theme, font, animations, avatar, mic input mode) stay in each browser's localStorage. Eighteen sections:

1. **LLM** - endpoint, model, temperature, context length, max tokens, and **Model Profiles** (per-model parameter defaults with built-in profiles for ~18 models + custom user profiles)
2. **Audio** - TTS/STT endpoints, voice, language, VAD sensitivity
3. **Image** - SD checkpoint, sampler, CFG scale, steps, dimensions, LoRA
4. **Memory** - server endpoint, auto-recall
5. **Search** - provider (Brave/SerpAPI/SearXNG), API keys, fallback chain, max results
6. **Weather** - API key, location, coordinates, units
7. **Cron Jobs** - scheduled task times (morning briefing, weather, aurora)
8. **Heartbeats** - health check interval, quiet hours (e.g. 9 PM - 6 AM)
9. **Reminders** - view and manage pending Signal reminders
10. **Optic** - vision LLM endpoint, model, max tokens, temperature, and **Vision Model Profiles** (per-model image dimension limits, supported formats)
11. **Projects** - workspace project dashboard with status, iteration limits, Choom assignment
12. **Providers** - external LLM providers (Anthropic, OpenAI, NVIDIA Build, custom) with presets, API key visibility toggle, and per-Choom/per-project assignment
13. **YouTube DL** - YouTube music channel management, max videos per channel, per-channel enable/disable, Run Now trigger
14. **Automations** - visual multi-step task builder with cron/interval scheduling, Choom targeting, and template variables
15. **Smart Home** - Home Assistant connection (URL, access token), entity filter, system prompt injection, cache TTL, entity browser
16. **Backup** - daily + pre-change config backups with one-click restore (itself undoable) and reset-to-defaults; see [Cross-Device Settings & Safety](#cross-device-settings--safety)
17. **Theme** - light/dark, accent color, font size, and **your identity** (your name & location) — what the Chooms call you everywhere (1:1 chats, group rooms, Signal) instead of the cold generic "user"; synced to `bridge-config.json` so the Python bridge/heartbeats use it too
18. **Model Profiles** - (subsection of LLM settings) built-in defaults for NVIDIA Build models (Nemotron Ultra 253B, Mistral Large 3 675B, DeepSeek V3.2, Kimi K2.5, Kimi K2, Qwen 3.5 397B, Qwen 3 Next 80B, GLM-5, Llama 405B, Llama 3.3 70B, Mistral Nemotron), Anthropic (Claude Sonnet 4, Haiku 4.5, Opus 4.6), OpenAI (GPT-4.1, GPT-4.1 Mini, GPT-4o, o3-mini), and vision models (GPT-4o, Claude Sonnet 4, Claude Haiku 4.5, Qwen 3.5 397B, Qwen 3 VL 30B)

### Layer 3 - Per-Choom Overrides

Each Choom can override specific settings stored in the database:

| Choom Field | Overrides |
|-------------|-----------|
| `llmModel` | LLM model name |
| `llmEndpoint` | LLM API endpoint |
| `llmProviderId` | External provider from Settings > Providers (triggers Layer 3b — provider endpoint + API key + model profile auto-applied) |
| `voiceId` | TTS voice |
| `imageSettings` | Image generation config (JSON): checkpoint, modules, LoRA, reference images, size, aspect, upscale, hires fix, choomDecidesSize/Aspect |
| `companionId` | Memory isolation ID |
| `systemPrompt` | Character instructions |

This means one Choom can use GPT-4o on OpenAI while another uses a local Llama model -- each with their own voice and image style, all from the same app. When a Choom has a `llmProviderId`, Layer 3b resolves the provider's endpoint and API key from `settings.providers[]` (or `bridge-config.json` as fallback), and the appropriate model profile is auto-applied for optimal parameters.

### Layer 4 - Per-Project Provider

Projects can override the LLM provider entirely. Set in Settings > Projects per project:

| Project Field | Purpose |
|--------------|---------|
| `llmProviderId` | Provider from Settings > Providers (Anthropic, OpenAI, custom) |
| `llmModel` | Model name from the selected provider |

When a Choom works on a project with a provider set, the Anthropic adapter or OpenAI client is instantiated automatically. The agentic tool loop works unchanged because both adapters yield the same streaming format.

The chat API logs the full resolution on each request:
```
Settings Hierarchy for "MyChoom":
  Layer 1 (defaults): model=local-model, endpoint=http://your-llm-host:1234/v1
  Layer 2 (settings): model=qwen3-30b, endpoint=http://your-llm-host:1234/v1
  Layer 2b (global provider): (none)
  Layer 3 (Choom DB): llmModel=nvidia/llama-3.1-nemotron-ultra-253b-v1
  Layer 3b (Choom provider): provider=nvidia_1234, endpoint=https://integrate.api.nvidia.com/v1
  Layer 4 (project): (none)
  RESOLVED: model=nvidia/llama-3.1-nemotron-ultra-253b-v1, endpoint=https://integrate.api.nvidia.com/v1
  📋 Model profile applied: "Nemotron Ultra 253B" (temp=0.6, topP=0.95, topK=40, thinking=on)
```

## Cross-Device Settings & Safety

The web Settings store (per-browser `localStorage`) syncs the server-owned slice
of settings to `services/signal-bridge/bridge-config.json` — the cross-process
source of truth the web app, the Python bridge, heartbeats, and Signal all read.
Because every device has its own browser store, a second device with stale or
blank values used to be able to silently overwrite good server config (this is
what once blanked the Home Assistant URL when a phone's empty config synced over
it). Three coordinated guards close that off:

### 1. Server is the source of truth (server wins on load)

On load, every browser fetches `/api/settings/defaults` (the server's *effective*
config — `bridge-config.json` with `.env` taking priority) and **overwrites its
own server-owned settings** with it (`applyServerSettings` in `lib/store.ts`). A
stale, blank, or off-site browser is corrected to the server every load, so it
never holds bad values to push back. **Per-device cosmetics are preserved** and
never server-authoritative: theme, accent, font size, animations, avatar prefs,
and STT input mode / VAD sensitivity. Server-owned slices: `llm`, `tts`, `stt`
(endpoint/lang), `memory`, `imageGen`, `vision`, `weather`, `search`,
`homeAssistant`, `providers`, `visionProfiles`, `modelProfiles`, owner identity.

### 2. Only the server itself may change config without confirmation

`isLocalRequest()` (in `lib/bridge-config-store.ts`) trusts **only the box
running Choom, reached via `localhost`**. Every other device — a Mac/phone on the
LAN hitting the server's IP, or off-site via ngrok — is untrusted. A config write
from an untrusted origin must carry an `x-confirm-remote-write: yes` header;
`POST /api/bridge-config` (and the snapshot/restore route) reject it otherwise
(HTTP 412). In the UI, an untrusted settings change stages a pending diff and
`ServerSyncGuard` pops a **"Change server settings? — [Cancel] / [Yes, I'm
sure]"** dialog listing exactly which slices would change. Local edits on the
server stay friction-free.

### 3. Blank/empty can never clobber, and everything is backed up

The server-side `deepMerge` refuses to let a blank string or empty array
overwrite a real value — only an explicit `null` clears a field (the UI's
deliberate-clear path sends `value || null`, never `''`). The daily trail has
both local and off-site copies:

- **Daily full backup** (5am cron) → `data/backups/daily/<date>/` — creates
  transactionally consistent SQLite snapshots of `prisma/dev.db` (chats and
  generated-image data) and
  `~/Documents/ai_Choom_memory/memory_db/memories.db`, alongside
  `bridge-config.json`, the `.env` files, credentials, `token.json`, and
  `self_followups/`. The same database snapshots are uploaded to the Google
  Drive **Choom Backup** folder. Local snapshots retain 14 days; Drive retains
  five copies of each database. Runs every day regardless of edits.
- **Pre-change snapshot** → `data/backups/bridge-config/` — taken right before
  any settings write (last 10 kept).

The Backup panel lists both (newest first) with one-click restore — which
snapshots the current config first, so a restore is itself undoable — plus
reset-to-defaults. Adding a new synced setting? Add it to `buildBridgePayload`
(store), `/api/settings/defaults`, and `applyServerSettings`; the blank-clobber
guard and backups cover it automatically.

## Image Generation

![Image Gallery](docs/screenshots/image-gallery.png)

![Image Settings](docs/screenshots/settings-image.png)

Integrates with Stable Diffusion Forge (`/sdapi/v1/txt2img`).

### Size and Aspect System

Images use a size + aspect combination. All dimensions are computed to be divisible by 32.

**Sizes**: small (768px base), medium (1024px), large (1536px), x-large (1856px), xx-large (2048px)

**Aspects**: portrait, portrait-tall, square, landscape, wide

### Modes

- **General**: Standard txt2img with configurable checkpoint, sampler, LoRA, reference images
- **Self-Portrait**: Character-specific settings (dedicated checkpoint, LoRA, reference images, prompt prefix/suffix)
- **LLM-Guided** (`choomDecidesSize` / `choomDecidesAspect`, per mode): two separate grants. With
  aspect on and size off, a Choom can decide a self-portrait works better as a landscape (her
  on a dock, feet over the edge) while the size stays pinned to what the model needs for faces.
  These are enforced — a `size` or `aspect` the Choom passes without the grant is ignored and
  logged, and `width`/`height` overrides need both. The old single `choomDecides` is read as
  both and migrated to the pair on the next save.

### Reference Images (character consistency without LoRAs)

Reference images keep people, places and objects looking the same across generations. They are
sent to Forge via its built-in `ImageStitch Integrated` always-on script, which VAE-encodes them
into reference latents.

This is the LoRA-free path to a consistent character: an edit-capable model holds the likeness
from the reference alone, so a Choom needs no character LoRA and the GPU keeps one checkpoint
loaded for every Choom instead of swapping per-character weights.

Supported by edit-capable models — **Flux.2 Klein**, Flux.1 Kontext, Qwen-Image-Edit, Anima Edit,
Krea2 Edit. Other checkpoints ignore references, so leaving them configured is harmless.
Forge needs Settings → **[Klein] Enable Reference** on (the default) for Klein.

There are two layers.

#### The reference library (Settings → Image)

A shared set of named **subjects** any Choom can call: a character, a person, a place, a vehicle.
Each subject has a slug (`genesis`, `owner`, `cabin-exterior`, `blue-pickup`), a description
the model reads to decide relevance, a category, and one or more images tagged `sheet`, `face`
or `extra`. Naming a subject sends **all** of its images, sheet first — on a multi-panel character
sheet the face is only a small fraction of the pixels, so the closeup is what sharpens likeness.

A subject can be linked to a Choom, in which case it attaches automatically to that Choom's
self-portraits — selfies keep working from a bare prompt with no reference argument.

The library is global on purpose: "Genesis with her sister Eve camping" needs Genesis to reach
Eve's sheet. The catalogue is injected into `generate_image`'s `references` argument on every
request, so a Choom always sees the current list and calls subjects by name:

```
generate_image(prompt: "...", references: ["genesis", "owner", "cabin-exterior"])
```

Up to `MAX_REFERENCES_PER_IMAGE` (8) images per generation. **One or two subjects send sheet +
face; three or more send the face only.** That is not a VRAM limit — a character sheet is seven
views of one person, and four sheets in a group shot put twenty-eight figures in the reference
set. Measured on a 96 GB card with the same four-person prompt over three seeds, sheet + face
produced 7, 5 and 6 people; faces only produced 4, 4 and 5. The extras were copies — three
Genesises on the right, a second Donny standing behind the seated one. Anything still over the
cap sheds from the **last-seated** subject first, and whole subjects are dropped from the end
only once everyone is down to a single image.

**Prompting two or more people — reference order is seating order.** Tested on Forge with a
fixed seed: the first reference lands in the leftmost seat, the second next to it, and the prompt
then dresses each seat. So *"Genesis on the left"* with the references sent Aloy-first produced
Aloy's face in Genesis's cardigan. Choom now sorts references (and the roster it prepends) by any
seating the prompt states — *left / middle / right* — and otherwise by the order people are first
mentioned. The reliable habit is to say where everyone sits: *"Genesis on the left, Aloy in the
middle, Eve on the right"*. The tool description tells the Choom this, but it is worth knowing when
tuning.

Shedding at the cap happens from the **end** of that order, so with positions given it is the
rightmost person who loses their sheet first.

#### Subjects change over time — snapshot before you overwrite

People age. Chooms age with them, and bodies change in ways that are not gradual:
weight, surgery, an injury, a haircut you regret. A subject is the **thing**, not one
photo shoot, so images accumulate under it — but a subject cannot hold two versions of
the same face at once. Naming it sends **all** of its enabled images, so a 2026 face and
a 2031 face in one subject are averaged into someone who is neither.

The pattern is one subject per era, with only the current one linked to the Choom:

```
genesis          choomId=Genesis    ← current; auto-attaches to self-portraits
genesis-2026     unlinked           ← snapshot; callable by name
genesis-2031     unlinked
```

Ageing a character is then: copy the current subject to a dated one, leave that
**unlinked**, and update `genesis` in place with the new sheet and face. Selfies keep
working from a bare prompt, and "us back in 2026" is a normal reference call:

```
generate_image(prompt: "...", references: ["genesis-2026", "donny-2026"])
```

**Link exactly one subject per Choom.** The self-portrait auto-attach takes the *first*
subject whose `choomId` matches, and the query has no explicit ordering — so two linked
subjects means the one that attaches depends on row order. Every historical era stays
unlinked.

Two habits that keep this cheap:

- **Snapshot before you overwrite.** The moment a sheet is replaced is the only moment
  the old one is trivially available.
- **Date the description, not just the slug** — *"Genesis as of 2026, long blonde hair,
  glasses"*. Slugs are a handle for you; the description is what the model reads, and it
  is what still makes sense in four years.

For a discontinuous change, name the state rather than the year: `genesis-preinjury`,
`donny-beard`. The slug only has to be memorable to you.

Remember the budget when a scene grows: at three or more subjects everyone is a single face,
so eight people fit — but four is already the practical limit for likeness.

#### Per-Choom pinned references (Choom edit panel → Image)

Always-on extras for one Choom and mode, uploaded in the edit panel and stored under
`nextjs-app/data/reference-images/<choomId>/`. They are appended after whatever the library
resolved. Use these for something that should be in *every* image from that Choom; use the
library for anything the Choom should choose per image.

Both layers share the **Reference detail** setting (the longest side each reference is scaled to
before encoding, default 1024px).

### Additional Modules (VAE / text encoder)

Each mode can pin the VAE and text-encoder files loaded with its checkpoint
(Forge's `forge_additional_modules`). Leave them unchecked to auto-resolve defaults for the
checkpoint's architecture against what the Forge host actually has on disk.

Architecture is detected from the checkpoint name, with **Flux.2 / Klein matched before Flux.1** —
Klein filenames contain "flux" but need a Flux.2 VAE and a Qwen3 text encoder, not Flux.1's
`ae` + `clip_l` + `t5xxl`. Klein also generates at CFG 1 with no distilled-CFG and ignores
negative prompts, which Choom applies automatically.

### Upscaling and Hires Fix

Two per-mode options in the Choom edit panel → Image:

- **2x Upscaling** — Forge's `extra-single-image` API (Lanczos). Enlarges the pixels you already
  have; cannot add detail.
- **Hires Fix** — a second denoising pass at *scale* × the base size (default 2×, denoise 0.50,
  6 steps, latent upscale), with the reference images still attached. This is the one that fixes likeness in
  group and full-body shots: a standing person in a 1536×864 landscape has a face about 100px
  tall, which is too few pixels for freckles or fine bone structure, so the model paints a
  generic face there no matter how good the references are. The second pass regenerates that
  face at 2× with the references in play. Measured on a solo three-quarter shot: the base pass
  gave a generic redhead, the 2× pass brought back the reference's freckles. Roughly doubles the
  generation time. When both options are on, Hires Fix wins and the Lanczos pass is skipped.

  **Do not use Hires Fix with Flux.2 Klein.** Both ways of doing a second pass fail on it,
  measured at fixed seeds on real three-person requests. Pixel-space upscalers (Lanczos,
  ESRGAN, at every denoise from 0.20 to 0.45, 6 or 20 steps, either scheduler) come out
  over-baked on every surface — crunchy skin, exaggerated stucco, burnt highlights. Latent
  upscale (0.40–0.65) comes out smooth but smears dark grime on faces, jeans and hands, and
  above 0.50 starts redrawing details (Eve grew glasses). The implementation is latent at 0.50
  because that is the least bad, and it may suit other checkpoints; it is off by default.

**What actually fixes likeness in group shots is the `xx-large` size (2048px).** Klein 9B
renders 2048×1152 landscape / 1536×2048 portrait cleanly in a single pass in roughly twice the
time of a `large` image (40s vs 18s on an RTX 6000), and a face in a three-person landscape goes from ~100px to
~135px tall — enough for freckles. Group shots stay landscape; just make the canvas bigger.

**Use the `Flux2` scheduler, not `Beta`.** Beta piles its steps at the low-noise end, which is
where fine texture is decided — on a 2048px canvas with a 4-step-distilled model that turns
into over-baked wood grain, stucco and skin at 8–12 steps. Dropping to 6 steps cures the bake
but costs coherence (extra limbs, extra people). The way out of that squeeze is the schedule:
fixed-seed on a busy 2048×1152 workshop selfie, `Beta` at 12 steps was crunchy while `Flux2`
and `Simple` at 12 were clean, with the same likeness. `Flux2` is Forge's schedule for this
model family and is in the Scheduler dropdown once the checkpoint list has loaded. With it,
8–12 steps are fine again, so you get coherence and clean texture together. `Turbo` is broken
with Klein (pure noise); the prompt tail ("photorealistic, DSLR quality") makes no difference.

**Steps: 8.** At 12, groups of three or more start to diverge from their references — oversized
bodies, duplicated people, a missing third. Across 40 fixed-seed three-person renders at
Flux2 / 8 steps there were no extra people or limbs at all.

**What still fails in groups, and what does not help.** With three faces, the one recurring
error is a distinctive feature migrating to the wrong person — Genesis's glasses landing on
Eve, who is described almost identically ("short young petite woman … blonde"). Measured over
ten seeds each: 2048×1152 got the glasses right 6/10; **1856×1044 (`x-large`) got 9/10**, with
faces no worse. So for three-or-more-person general images, `x-large` is the better default.
Adding "no glasses" to Eve's description did nothing (6/10 — naming the feature tends to add
it). Stripping the roster down to bare names was much worse: the name "Aloy" on its own pulls
in the video-game character — leather straps, tribal armour, darker hair — in 9 of 10. The
appearance text in each roster line is what keeps her a redhead in a tank top; keep it.

### Image Naming Convention
Images can be saved via the chat window by clicking on them. Auto downloaded to your Downloads folder
From the Image Gallery of your Selected Choom. Each Choom has its own Gallery. Click the download arrow on image or Download button when zoomed in. 
Self-Portrait Mode: Choom name-Selfie-***
MyChoom-selfie-***
General Mode: Choom name-Image-***
MyChoom-image-***

## Text-to-Speech

TTS uses [Fatterbox](https://github.com/justinlime/Fatterbox) (Chatterbox TTS wrapper) running as a systemd service on port 8004. Support for custom voice cloning. 

### Streaming Architecture

1. As the LLM streams tokens, `tts-client.ts` buffers text until sentence boundaries
2. Sentences are queued and sent **one at a time** to the TTS server (serialized via promise chain to avoid CUDA graph corruption)
3. Generated audio is queued for sequential playback with pre-decoding
4. Thinking blocks (`<think>...</think>`) are automatically skipped
5. Fenced code blocks (` ``` ... ``` `) are tracked across streaming tokens and silently skipped
6. Content stripping: HTML tags, markdown tables, horizontal rules, image refs, indented code, common code patterns (import/def/class/function/const), stage-direction asides (`*[generates an image: …]*`, `[taking a snapshot]`), and emojis are all removed before speech
7. Large single chunks (the server buffers post-tool replies for repeat/dedup checks and flushes them as one event) are split into ~350-char sentence groups so Chatterbox never receives one monolithic request

Per-Choom voice: set `voiceId` on the Choom to override the default.

### Speaking Pace

`chatterbox-turbo` sounds better than the older model — cleaner, fewer
mispronunciations, no random artefacts — but it speaks noticeably slower,
because it clones its *cadence* from the reference clip along with the timbre.

**Settings → Audio → Speech Speed** controls it. 1.0 is the voice as cloned;
1.05–1.15 is the useful range. The bridge retimes the WAV with ffmpeg's
`atempo` filter, which changes tempo only — sample rate and pitch are untouched,
so it sounds brisker rather than sped-up. Costs ~45 ms on a ~1.6 s render.

> **That slider did nothing before.** The value was plumbed all the way from
> Settings to the TTS bridge, and then dropped: the bridge's `/v1/audio/speech`
> only ever read `input` and `voice`. Forwarding it upstream wouldn't have
> helped either — **the `speed` field in rapid-mlx's API is a no-op for this
> model.** It sits in the OpenAPI schema with a default of `1.0`, which makes it
> look available, but measured over repeated runs `speed=0.5` and `speed=2.0`
> produce the same ~5.7 s of audio for a fixed sentence, and mlx_audio says so
> outright in `tts/models/chatterbox/chatterbox.py`: *"speed: Ignored
> (Chatterbox doesn't support speed adjustment)"*. chatterbox-turbo likewise
> ignores `cfg_weight`, `exaggeration` and `min_p`. The retiming in the bridge
> is what makes the slider real.

The slider is 0.8–1.5 in 0.05 steps. It used to be 0.5–2.0 in 0.1 steps, which
skipped straight from 1.10 to 1.20 — past the range that matters — and offered a
top half nobody could use, since a time-stretch audibly degrades beyond ~1.25.

**For more than ~1.15, re-cut the reference clip instead:**

```bash
ffmpeg -i sophie.wav -filter:a "atempo=1.20" sophie_faster.wav   # in VOICES_DIR
```

That makes the model genuinely speak faster rather than stretching the output,
so it holds up at larger changes — at the cost of re-cloning the voice, so keep
the original and check each one still sounds right. Measured: a 20% faster
reference gave ~11% faster speech (mean 5.63 s → 5.02 s over 5 runs each). The
two compose — references for the bulk, the slider to trim the rest.

`TTS_SPEED` on the bridge (`CHOOM_TTS_SPEED=1.10 ./install-launchd.sh
--with-tts`) sets the fallback for callers that send no speed of their own,
such as Home Assistant and the keep-warm ping. An explicit request value always
wins, so it does not affect Choom's own playback. The active value is in
`GET /health` and `GET /v1/info` on port 8004. The filter fails **open**: if
ffmpeg is missing or errors, it logs and serves unadjusted audio rather than
letting a cosmetic setting silence a Choom.

### Drama 3 voices (optional)

A Choom can speak through [Fish Audio Drama 3](https://fish.audio/blog/fish-audio-drama-3/) instead of Chatterbox: an open-weight, more expressive model that takes delivery cues in square brackets, e.g. `[warm] You left the shop lights on again.` It runs on the Mac (4-bit MLX build, `services/drama3-tts`, ~27 GB of unified memory, about 2.3x faster than real time on an M3 Ultra) and is reached through the TTS bridge at `http://localhost:8004/drama`.

- **Per Choom.** Add a TTS provider "Drama 3" with that endpoint in Settings, then pick it in a Choom's edit panel; pick "Mac (local)" to switch her back. The web chat, group rooms, play buttons, Signal voice notes and the Looking Glass all follow her pick (the glass, which only knows the voice, is matched to the Choom who uses it).
- **Never silent.** If Drama 3 is down, slow past its timeout, or lacks the voice, the bridge says the line with Chatterbox in the same voice, cues removed. The `X-TTS-Engine` header and `GET :8004/drama/health` say which engine is speaking.
- **Cues, lightly.** A Drama 3 Choom's system prompt explains the cues and asks for them rarely. The bridge drops the ones that sounded fake in listening tests (sighs, whispering, deep breaths, crying, anything over three words) and keeps one per sentence (`services/tts-bridge/voice_cues.py`, tunable with `DRAMA3_BLOCKED_CUES`, `DRAMA3_CUE_MAX_WORDS`, `DRAMA3_CUES_PER_SENTENCE`). Chatterbox never sees a cue, the chat shows them dimmed, and Signal text leaves them out.
- **Setup:** see MAC-SETUP.md, "5d. Drama 3 voices".

Built with Fish Audio. The Drama 3 weights are under the [Fish Audio Community License](https://huggingface.co/fishaudio/drama-3/blob/main/LICENSE) (free for personal use, with conditions, including no imitating a real person's voice without consent); Choom doesn't include them, the setup downloads them to your own machine.

### Per-Message Playback

Every saved Choom response — assistant messages in 1:1 chats and Choom-authored group-room messages — has a play/stop button next to its timestamp. Audio is served by `GET /api/tts/message/<id>[?kind=group]`: the message text is stripped for speech, synthesized **sequentially** in sentence chunks (burst load crashes Chatterbox), stitched into a single WAV, and cached in `data/tts-cache/` keyed by text + voice + speed. First play generates (a few seconds; ~25s for very long messages), replays are instant, and only one message plays at a time. Handy for catching up on group-room conversations by listening instead of reading — each Choom speaks in her own voice.

## Looking Glass Hologram

![The Chooms on the Looking Glass Portrait](hologram/docs/images/chooms.jpg)

The Chooms can live in a [Looking Glass Portrait](https://lookingglassfactory.com) holographic display
as moving 3D reliefs: whoever is talking comes to the glass and speaks in her own voice, and you can
talk to them at the tower ("OK Aloy", "OK Chooms"). The client lives in `hologram/` and runs on the
machine the Portrait is plugged into: see [hologram/README.md](hologram/README.md). Their clips, outfits
and sequences are made in [Glass Studio](hologram/studio/README.md), a page on the GPU machine that plans,
renders, checks and arranges them, so a new outfit or a new Choom can be brought to the glass.

On the app side:

- **Live feed:** every chat turn (web, Signal, rooms, heartbeats, delegation) is mirrored to
  `GET /api/hologram/events` (`lib/hologram-bus.ts`): who is talking, thinking, tools, pictures, and
  her reply as speakable sentences, gathered from the stream the same way the web voice does.
- **One voice:** while the hologram runs it posts a heartbeat to `/api/hologram/voice`, and browsers
  at home skip their own TTS (`lib/hologram-voice.ts`), so a reply is heard once. A browser reached
  through ngrok keeps its own voice. The mute button also stops the hologram (`/api/hologram/mute`),
  and a hologram that connects while the app is muted (a relaunch after every build) hears the mute
  first on its feed.
- **Listening:** typing or the mic in the chat input shows her listening (`/api/hologram/listening`).
- **Talking at the tower:** `/api/hologram/talk` sends words heard at the tower to her current chat,
  or to the Signal room.
- **Welcome back:** `/api/hologram/welcome` has the Choom he last talked with welcome him back when
  he sits down after a while away, from a note in her chat (`note: true` on `/api/chat`: saved as a
  system message, hidden in the chat window, never counted as his words). A room the Chooms are running
  pauses before its next speaker (`PUT /api/group-chat {pause: true}`) and resumes when he's done
  (`{done: true}` on the welcome route). If the welcome can't go out, the rooms resume at once; a
  pause request is dropped, and a paused room picks itself up, after 15 minutes without the
  `{done}` (the hologram's own `ROOMS_PAUSED_S` is the same).
- **Her own mishaps:** a failed tool reaches the hologram as `tool_failed`, so she can make a face.
- **The glass camera:** Settings → Camera shows the camera on the glass live (for aiming it), its adjustments, and whether the Chooms may use it; they ask for the `"glass"` camera with `ha_get_camera_snapshot` (`lib/glass-camera.ts` asks the hologram over its feed).
- **The Chooms asking the glass:** the `looking-glass` skill gives each Choom `glass_move`, `glass_wear`, `glass_closet` and `glass_wish` (`lib/glass-closet.ts`, over the same feed). She can play a move she has, wear clothes from her closet on the glass, see what she has (never what she has on), or put something new on the wish list in Glass Studio.

## Memory System (`memories.db` & `dev.db`)

Long-term memories use SQLite plus ChromaDB in the memory server; chats, settings, and generated-image data use Prisma's SQLite database in the Next.js app. The memory server listens on port 8100.

### Memory Types
- `conversation` - Chat snippets
- `fact` - Known facts about the user
- `preference` - User preferences
- `event` - Past events
- `task` - Tasks and reminders
- `ephemeral` - Temporary information

### Memory Features
- Semantic vector search with adaptive thresholding
- Vector-level per-Choom filtering (Chroma `where` on `companion_id`, with automatic metadata backfill at startup) — other Chooms' memories can never crowd a search's result slots
- Automatic per-turn recall: every chat turn semantic-searches memory with the incoming message and injects the top matches as a `RELEVANT MEMORIES` prompt block (reinforcement-free, so background recall never inflates importance or blocks decay)
- Lazy decay (memories fade over time based on type)
- Reinforcement (deliberately recalled memories get importance boosted)
- Automatic backups (every 24 hours or 100 memories)
- Per-Choom isolation via `companionId`

### Second Brain Dashboard (`/memories`)
- Browse, search, and manage all stored memories in a dedicated UI
- **Semantic search** — find memories by meaning, not just keywords
- **Type filters** — filter by fact, conversation, preference, event, task, ephemeral
- **Choom filter** — view memories for a specific Choom or all Chooms combined
- **Quick Capture** — zero-friction memory creation directly from the dashboard (Cmd+Enter to save)
- **Cmd+K global search** — search memories from any page in the app
- **Detail panel** — click any memory to view, edit, or delete it
- Capture works from anywhere: text your Choom via Signal, use the chat GUI, or Quick Capture on the dashboard
- **Tag presets** — one-click tags for `goal`, `non-profit`, `homestead`, `dev` in Quick Capture

### Goal-Driven Autonomous Tasks
- **Brain dump goals** via Signal or Quick Capture — tag with `goal` and optional area tags (`non-profit`, `homestead`, `dev`)
- **Goal-aware morning briefing** — Genesis includes active goals and suggests 3-5 actionable daily focus items
- **Autonomous goal review** — Aloy runs on a configurable cron schedule (`goal_review` task, default disabled), searches goal memories, decides what needs work, and delegates:
  - Research tasks → Genesis
  - Coding tasks → Anya
  - Writing/analysis → handles directly
- Progress logged back to memory with `goal-progress` tag
- Only notifies via Signal when actual work was completed (skips "nothing to do" reviews)
- Configurable in Settings > Cron Jobs: enable `goal_review`, set time, and assign orchestrator Choom
- Manual trigger via "Run Now" button in the cron job panel

### LLM Memory Tools (memory.db)
- `remember` - Store a memory
- `search_memories` - Semantic search
- `search_by_type` - Filter by category
- `search_by_tags` - Tag-based search
- `get_recent_memories` - Recent timeline
- `search_by_date_range` - Date range query
- `update_memory` / `delete_memory` - Modify or remove

### Vision Tool (Optic)
- `analyze_image` - Analyze an image via a vision-capable LLM. Accepts workspace path, URL, or raw base64.
- Images are automatically resized via sharp to fit the vision model's capabilities. The max dimension is determined by the vision model profile (e.g. GPT-4o: 2048px, Claude: 1568px, Qwen: 1280px, local models: 768px default). If no profile exists for the model, falls back to 768px.
- Three ways to send images for analysis:
  - **Web GUI**: Paperclip button, drag-and-drop onto input, or paste from clipboard
  - **Signal**: Send an image attachment to your Choom
  - **Workspace**: Ask the Choom to review images in a project folder (auto-detected with file listing injection)

### Workspace Tools
- `workspace_write_file` / `workspace_read_file` / `workspace_list_files` (recursive — shows files nested in subfolders with directly-usable paths, so a Choom finds an existing file instead of making a duplicate). Paths are normalized defensively: absolute paths inside the workspace are rebased, case/typo drift in top-level folders is fuzzy-matched to the canonical project, and a bare group-room slug (`d1-robot-project-xxxxxx/...` — the name Chooms know rooms by) redirects into `choom_commons/rooms/<slug>/` instead of silently creating a duplicate room tree at the workspace root
- `workspace_create_folder` / `workspace_delete_file`
- `workspace_restore_file` - Undo a write or a delete (see Undo below)
- `workspace_create_project` - Create a new project folder with `.choom-project.json` metadata, assigned Choom, and description. Appears in the Projects tab in Settings
- `workspace_rename_project` - Rename a project folder and update its `.choom-project.json` metadata (path traversal protected, duplicate name detection)
- `workspace_read_pdf` - Extract text from PDF files (optional page range via `pdftotext`)
- `workspace_generate_pdf` - Markdown to PDF via pdfkit with embedded image support:
  - Markdown `![caption](workspace/path.png)` syntax auto-resolved against workspace root
  - Explicit `images` array with per-image `width` and `caption` options
  - Unreferenced images appended as an "Images" appendix page
  - Supports PNG and JPEG (WebP images are auto-converted at download time)
- `send_notification` - Send proactive Signal messages

### Download & Scraping Tools
- `scrape_page_content` - Scrape a webpage with full JavaScript rendering via headless Chromium (Playwright). Returns extracted text content (cleaned, 15K char cap) AND images sorted by size with alt text and dimensions. Handles SPAs, lazy-loaded content, product pages, and dynamic sites that static HTML scraping misses. Auto-scrolls to trigger lazy image loading. Prefers semantic containers (`article`, `main`) over full body text.
- `scrape_page_images` - Fetch a webpage and extract all image URLs from the static HTML. Parses `<img src>`, `srcset`, `data-src` (lazy loading), `og:image`/`twitter:image` meta tags, CSS `background-image`, and JSON-LD structured data. Faster than `scrape_page_content` for simple pages. Use this to find real image URLs before downloading — never guess CDN URLs.
- `download_web_image` - Download images from URLs with browser-like headers (avoids 403 blocks), automatic WebP-to-PNG conversion via sharp, optional resize, and content-type validation (10MB limit)
- `download_web_file` - Download any file type from URLs (PDFs, docs, spreadsheets, archives — 50MB limit, 60s timeout)

### Code Sandbox Tools
- `execute_code` - Run Python or Node.js code in a workspace project (auto-activates venv, 30s default / 120s max timeout, 50KB output truncation)
- `create_venv` - Create a Python venv or initialize a Node.js project (`npm init`)
- `install_package` - Install pip or npm packages with name validation
- `run_command` - Run arbitrary shell commands in a project folder and wait for them (330 s default, 600 s max)
- `start_background_job` - Start a long shell command in the background; she is woken when it ends (see Background jobs below)
- `check_background_jobs` - Her jobs, running or ended in the last day: state, run time, exit code, the end of each log
- `stop_background_job` - Stop one of her running jobs and everything it started (no wake-up for it)
- `run_ssh_command` - Run a non-interactive command on a remote host. Available only when **Edit Choom → Permissions → Allow remote SSH** is enabled for that Choom.

#### Undo (workspace files)
- Before `workspace_write_file` replaces a file with different content, and before `workspace_delete_file` removes one, the old file is kept in `<workspace>/.file_history/<its path>/<time stamp>__replaced|deleted`. An append keeps nothing (nothing is lost). Up to 30 versions per file; versions older than 180 days go, except the newest three.
- `workspace_restore_file(path)` restores the newest kept version that differs from the file now; `version` picks one; `list: true` only lists them; a folder as `path` lists the files in it that can be restored, deleted ones included. What a restore replaces is kept too, so a restore can be undone.
- A write that replaces a long file with a much shorter one says so in its result. A write whose content arrives empty over a file that has text is refused (a long write from a local model can arrive empty; one emptied a ten-week journal).
- Not covered: files removed or moved by `run_command`.

#### Background jobs

Before November 2026 a Choom could only wait for a long command inside her turn: Eve started a download with `nohup … &` and then slept 60, 180 and 90 seconds to check on it, her chat busy the whole time, and one command can wait 10 minutes at most. Now:

- `start_background_job {project_folder, command, label?, when_done?, max_hours?}` checks the command the way `run_command` does (blocked commands, the key guard, the old NUC path, the project's venv), leaves out a `nohup` in front and an `&` at the end, and hands it to `scripts/background-job-runner.mjs`. The runner starts itself a second time and exits, so the process that runs the job is re-parented to launchd and is in a session of its own: restarting the app (`com.choom.dev`, or the Sunday 1:30 restart) doesn't end it. A reboot does; the job then shows as *lost* and she is told.
- The command runs in bash in its own process group, with the sandbox's environment (no keys), its output in `<project>/job_logs/<id>.log`. It is stopped after `max_hours` (12 at most). A Choom has up to 3 jobs running at once.
- When the command ends, the runner calls `POST /api/background-jobs {id}` (on `http://127.0.0.1:3000`), every 30 s until the app takes it. A watcher in the app (every 20 s, started with the skills) catches anything missed. Not while she is in another turn: then it waits for that turn to end.
- Started in her 1:1 chat with Donny (web, tower and Signal share it), she is woken there with a hidden note from the house (`note: true` on `/api/chat`, like the welcome back), with the exit code, the last 20 lines of the log and her own `when_done` note, held to the 20 rounds of a turn nobody asked for. Unless he is at that chat, her answer also goes to his phone (the bridge's notification queue). "At that chat" means a browser at home (or the travel glass) has it open and someone used that page in the last 5 minutes: the hand-off poll (`lib/hologram-voice.ts`) reports how long ago the visible page was last touched (`ownerAtConversation` in `lib/hologram-bus.ts`). A chat merely left open on the desk counts as nobody there. Started anywhere else (a heartbeat, a group room, a delegation), it comes back as a self-followup due now (`from: "background_job"`), so the bridge wakes her as her own wake-ups do, with two differences: while Donny is talking with her it waits and tries again each minute (her own wake-ups are skipped then), and it doesn't carry the "ground yourself first" instructions. For a room she is told which one, to answer there with `talk_with_sisters`.
- A job she stops, or one that ends before `start_background_job` returns, wakes nobody (she already knows). Each job is a folder in `data/background_jobs/<id>/` (`job.json`, `run.json`, `result.json`, `stop.json`, `delivered.json`), removed a week after its wake; the log stays in her folder. `lib/background-jobs.ts` has the details; `GET /api/background-jobs` lists every job (home only).

#### Remote SSH

Remote SSH is disabled by default for every Choom. Enable **Allow remote SSH** only for a Choom that needs it, then have it call `run_ssh_command` with a `target` such as `developer@192.0.2.42` (or an SSH config alias), a remote `command`, and optional `port` and `timeout_seconds`.

Commands run as the remote SSH account, with exactly that account's permissions. File reads, writes, package installation, and `sudo` work only to the extent the remote account permits them; password-prompted `sudo` cannot be completed by a Choom.

The connection is non-interactive (`BatchMode=yes`). Configure a usable SSH key and trusted host key in the account running Choom before enabling access. Choom cannot answer an SSH password, key-passphrase, or unknown-host prompt. Direct SSH commands through the general shell and code-execution tools are rejected so the per-Choom permission gate remains the supported path.

### Google Integration (~35 tools)

Google services integration via OAuth2 with offline access. Token stored at `services/signal-bridge/google_auth/token.json`.

#### Calendar (4 tools)
- `get_calendar_events` - Get upcoming and/or past events (supports `days_ahead`, `days_back`, `query` filter)
- `create_calendar_event` - Create events with time, location, description (supports all-day events)
- `update_calendar_event` - Reschedule or modify existing events (requires event ID from `get_calendar_events`)
- `delete_calendar_event` - Cancel/remove events by ID

#### Tasks & Reminders (7 tools)
- `list_task_lists` - List all Google Task lists
- `get_task_list` - Get items from a specific list (e.g. "groceries", "to do")
- `add_to_task_list` - Add items with optional notes
- `remove_from_task_list` - Remove items by title (case-insensitive match)
- `create_reminder` - Set timed reminders delivered via Signal (supports "in X minutes" or specific time). A Choom may set one on her own; when the message did not ask for it, the first call only shows what would be sent and when, and `confirm: true` sets it
- `get_reminders` - View all pending reminders with optional date filter
- `cancel_reminder` - Remove one pending reminder by id or by its words (says what it removed)

#### Sheets (5 tools)
- `list_spreadsheets` - List recent Google Sheets
- `create_spreadsheet` - Create a new spreadsheet with optional initial data
- `read_sheet` - Read data from a sheet range (e.g. "Sheet1!A1:D10")
- `write_sheet` - Write data to a specific range
- `append_to_sheet` - Append rows to the end of a sheet

#### Docs (4 tools)
- `list_documents` - List recent Google Docs
- `create_document` - Create a new document with title and optional content
- `read_document` - Read document text content
- `append_to_document` - Append text to an existing document

#### Drive (5 tools)
- `list_drive_files` - List files in Drive (with folder filter and pagination)
- `search_drive` - Search Drive files by name or content
- `create_drive_folder` - Create folders (supports nested paths)
- `upload_to_drive` - Upload workspace files to Drive
- `download_from_drive` - Download Drive files to workspace

#### Gmail (7 tools)
- `list_emails` - List recent emails from Gmail inbox (filterable by label, search query, max results)
- `read_email` - Read the full content of a specific email (requires message_id from list/search)
- `send_email` - Send an email immediately (only use when user explicitly says "send")
- `draft_email` - Create a draft email in Gmail (preferred over send_email — use for "compose", "write", "prepare")
- `search_emails` - Search emails using Gmail search syntax (from:, subject:, is:unread, has:attachment, newer_than:2d)
- `archive_email` - Remove an email from inbox (archive)
- `reply_to_email` - Reply to an existing email thread (preserves thread and headers)

#### Contacts (2 tools)
- `search_contacts` - Search Google Contacts by name, email, or phone number
- `get_contact` - Get full details for a contact (requires resource_name from search results)

#### YouTube (4 tools)
- `search_youtube` - Search YouTube for videos, channels, or playlists
- `get_video_details` - Get video details (title, description, duration, view count, channel)
- `get_channel_info` - Get channel info (name, description, subscriber count, video count)
- `get_playlist_items` - List videos in a YouTube playlist

#### OAuth2 Setup

See **[GOOGLE-OAUTH-SETUP.md](GOOGLE-OAUTH-SETUP.md)** for the complete step-by-step guide (Google Cloud project, consent screen, GitHub Pages for branding, domain verification, publishing to production, and authorization).

Quick reference:

1. Create a Google Cloud project with APIs enabled (Calendar, Tasks, Sheets, Docs, Drive, Gmail, People, YouTube Data v3)
2. Configure OAuth consent screen with GitHub Pages URLs for branding
3. **Publish the app to production** (Testing mode expires tokens after 7 days)
4. Create Desktop app credentials, save as `services/signal-bridge/google_auth/credentials.json`
5. Run initial auth: `cd services/signal-bridge && python3 -c "from google_client import GoogleClient; GoogleClient()"`
6. Token stored at `services/signal-bridge/google_auth/token.json` (auto-refreshes)

**Re-auth** (if token expires or scopes change):
```bash
rm services/signal-bridge/google_auth/token.json
cd services/signal-bridge && python3 -c "from google_client import GoogleClient; GoogleClient()"
sudo systemctl restart signal-bridge.service
```

### Project Management
Each workspace folder can have a `.choom-project.json` metadata file:
```json
{
  "name": "LIDAR Backpack",
  "description": "Research project on portable LIDAR systems",
  "status": "active",
  "maxIterations": 25,
  "assignedChoom": "MyChoom",
  "created": "2025-02-07T18:33:00Z",
  "lastModified": "2025-02-07T19:09:00Z"
}
```

When a Choom interacts with a project folder (reads, writes, lists, or analyzes images), the metadata is auto-updated with the Choom's name and timestamp. Per-project `maxIterations` sets the agentic tool-loop cap for work in that folder (raising or lowering it; global default 50). Precedence: request override > a Choom's `<!-- max_iterations: N -->` directive > project metadata > defaults (heartbeat 15, global 50) — an explicit setting locks the cap for the whole turn. The Projects dashboard in Settings auto-refreshes every 15 seconds to reflect live activity.

## Context Compaction

Long conversations are automatically managed with a two-layer compaction system that keeps the LLM context within budget without losing important information.

### How It Works

The token budget is `contextLength × 85%` minus the system prompt, the tool schemas and the response reserve. Every estimate is `chars/4`, calibrated each call against the token count the provider actually reports (see *Context Budget & Tool Exposure* below). After subtracting the system prompt (~2,250 tokens), tool schemas (~9,500 tokens), and response reserve (`maxTokens`), the remaining budget is available for conversation messages.

**Cross-turn compaction** runs once before each LLM call:
1. Loads the last 200 messages from the database
2. If total message tokens exceed the budget, walks backward keeping the most recent 75% worth of messages
3. Sends the older messages to the LLM for summarization into a rolling 200-400 word summary
4. Persists the summary in `chat.compactionSummary` and injects it into the system prompt as `## PREVIOUS CONVERSATION SUMMARY`
5. The Choom retains knowledge of earlier topics through the summary even after messages are compacted

**Within-turn compaction** runs after each agentic loop iteration:
1. If accumulated messages (system + history + tool calls/results) exceed the budget, identifies old tool results
2. Preserves the last 2 iterations in full
3. For older tool results over 200 tokens: parses JSON, keeps metadata (keys, success/error, small values), replaces large values with compact stubs
4. This prevents long agentic loops (e.g. research tasks with many web searches) from hitting context limits

### Key Design Decisions

- **85% budget ratio, calibrated**: the raw `chars/4` estimate is scaled by the ratio of the provider's real prompt token count to the estimate (smoothed, clamped 0.4–2.5). Real turns on 2026-09-12 settled around 0.8 — `chars/4` over-charges by about a fifth.
- **Rolling summary**: The summary is regenerated (not appended) each time, keeping it concise regardless of conversation length.
- **Zero overhead for short chats**: If history fits within budget, both layers are no-ops — no LLM calls, no truncation.
- **Mechanical fallback**: If the summarization LLM call fails, a prefix-based mechanical summary is used instead (never blocks the chat).
- **Token estimation**: `Math.ceil(text.length / 4)` × the calibration scale above. Budgets read the *live* system prompt and never stub the user message the turn is answering; when an assistant message is stubbed its tool rows go with it, so no tool result is left without its parent call.

### Console Output

When compaction occurs, you'll see:
```
🗜️  Compaction: 47 msgs folded into summary (~28,400 → ~12,800 tokens)
🗜️  Within-turn compaction: truncated 3 tool results, recovered ~2,100 tokens
```

The activity panel in the web UI also shows compaction events.

## Context Budget & Tool Exposure

*Added 2026-09-12 ("Room to Think"). Measured on real turns; numbers below are from Genesis on this homestead.*

Chooms are companions, not coding agents, and every one of them needs every tool. On a
131k local window that is the whole problem: a tool-enabled turn used to pay a fixed
~35k tokens before a word of conversation (136 tool schemas ≈ 14k tokens alone), and the
tools a Choom calls to ground herself were the largest results in the system
(`ha_get_home_status` 31k chars average, `workspace_list_files` 9.7k, `search_memories` 9.4k).
Four changes, each independently switchable:

### 1. Cheap grounding (tool defaults)

| Tool | Default now | More detail |
|------|-------------|-------------|
| `ha_get_home_status` | a compact glance: people, lights/switches on, open/motion/problem, climate, key power/solar/battery/temperature readings (~2.5k chars) | `focus="solar"`, `domain="sensor"`, `detail=true` (capped per domain) |
| `ha_list_entities` | up to 60 entities | `search="<word>"`, `domain`, `area` |
| `workspace_list_files` | root = one-level map with per-folder counts; a path opens two levels; newest files named up front | `depth` up to 4 |
| `search_memories` and the other list tools | 5 results, content kept whole up to 1,500 chars, bookkeeping fields dropped | `detail=true`, `limit` |
| `list_self_followups` | one line per pending entry, soonest first | — |
| `fetch_url` / `workspace_read_pdf` / `ha_render_template` | 20k / 30k / 8k chars with a hint to narrow | `max_chars`, page ranges |

Grounding on Gemma 4 31B went from 50k tokens and 378s to 16k and 125s; on Qwen 3.8 27B
from 47k / 425s to 18k / 200s; on DeepSeek V4 Flash from 45k / 61s to 28k / 29s.

### 2. Tool exposure: `full` or `skills`

`skills` mode sends a **core set** (memory, weather/calendar/reminders, the house, images,
workspace, notifications, self-scheduling, rooms, delegation, the inbox, web search) plus
the tools of the skills that match the message, tools used earlier in the chat, and
anything the Choom opens with **`open_skill(name)`** — which loads a skill's tools for the
rest of the turn and returns its instructions. A Choom that narrates a tool she cannot see
gets its skill opened automatically instead of a "call the tool" nudge. The AVAILABLE
SKILLS list in the prompt stays as the menu.

- Set globally in Settings › LLM ("Tools loaded per turn") and per model in the profile
  editor; the profile wins. Built-in profiles set `skills` for Gemma 4, Qwen 3.6/3.8 and
  DeepSeek V4 Flash (an A/B on DeepSeek showed ~40% fewer prompt tokens per call with the
  same tool paths).
- Order of the exposed schemas is stable across turns so a local server can reuse its KV cache.
- Implementation: `lib/tool-exposure.ts`, skill `skill-loader`.

### 3. Honest budgets

History loads the **newest** 200 messages (the old query took the oldest 200). The
estimator is calibrated against the provider's real token count on every call. Aggressive
compaction anchors on the request the Choom is working on, not the oldest user message.
Pass 3 of within-turn compaction never leaves a tool result without its parent `tool_calls`.

### 4. Guards found by testing

- **Same-tool streak**: a 4B model called `search_memories` 100 iterations running with a
  paraphrased query each time (2.4M prompt tokens). After 6 consecutive iterations of one
  tool she is nudged, after 10 the tool is disabled for the turn, after 13 every tool is
  removed and the next call is text-only.
- **Reasoning channel**: Gemma 4 thinks on `reasoning_content` even with thinking off.
  Only models flagged `replyInReasoning` (Qwen 3.6) have that channel taken as the reply;
  otherwise deliberation gets one "act now" nudge (limit doubled first if it was cut off).
- **Forcing**: `tool_choice=required` is only sent when the intent ladder names a tool or
  the message names two or more tools itself; a multi-tool prompt is never narrowed to one.
- **Fallback continuity**: the loop keeps its continuation checks after a model switch;
  one shared stream reader serves the primary and every fallback; behaviour nudges are
  stripped before a fallback, loop-state notices are kept.
- **Rooms**: a rolling digest of everything older than the 24-message window
  (`data/rooms/<id>/digest.json`); an owner message into a room a Choom-initiated run is
  using asks it to yield between speakers; a room the user asked for from a 1:1 chat is
  never treated as a duplicate.
- **Scheduler**: a heartbeat / self follow-up that fails sends the owner one Signal line
  and the entry is marked `error`; the bridge read timeout (960s) sits above the room ceiling.
- **Delivered turns** (wake-ups, delegation results): a short text from an iteration that
  then called tools and reads as narration ("let me read the journal…") is dropped from the
  assembled reply, so Signal and TTS get the message, not the thinking aloud; a text with
  no letter or digit is never part of a reply; the suppressed `send_notification` result
  says the reply already written is the delivery. (Real wake-ups on 2026-09-12/13 reached
  the phone as four "let me…" paragraphs before the note, then as the same good-morning
  three times.)
- **Heuristics read the task, not the boilerplate**: the unfinished-steps check sees the
  task text only — never a delegation's `RULES` block or a wake-up's awareness preamble.
  Both contained "read … files", which nudged a worker into rewriting her own growth
  journal and a 7 AM routine into a third grounding pass.
- **What the model actually sees of a tool**: `slimToolDefinition` keeps whole sentences of
  a description up to 200 chars, required params' docs to 80 chars, and drops optional
  params' docs. `generate_image` is the exception: `prompt` and `references` keep their
  full docs (the likeness rule and the "Available references" catalog the chat route
  appends), and the rule is the first sentence of the description. Three sisters in a
  room described each other's hair and skin and got strangers back because none of that
  reached them (2026-09-13).
- **Local time in tool results**: anything a Choom might repeat to the owner is formatted
  in `America/Denver` with the zone name (`localTimeString`, `localFileStamp` in
  `lib/time-context.ts`). The camera snapshot's UTC `captured_at` and `…_20-23.jpg` file
  name had Eve announce a 2:23 PM picture as "8:23".
- **Self-scheduling**: a one-shot within 20 minutes of an existing wake-up, or of a
  routine that fires that day, is not added (the reply names what covers it); a new
  routine returns `now_redundant`, the one-shots it replaces. The first live wake with
  this guard refused 3 of 5 attempted duplicates.

### The inboxes

Every Choom has an inbox in the shared workspace, `choom_commons/for_<name>/`, created on
demand from the live Choom list (with `choom_commons/drafts/` and
`COMMUNICATION_PROTOCOL.md`). Two core tools: **`leave_for_sister`** writes a dated
letter into her inbox (plus an image from this turn or a workspace file), and
**`check_inbox`** reads what is new and marks it seen (`.seen.json`). The wake-up
preamble says `check_inbox`.

### Unit tests

`npx jest` in `nextjs-app/` runs the unit tests. `jest.setup.js` makes any request to localhost or the
home network fail inside a test, so a test can never reach the running app, the memory server, TTS or
Home Assistant: a route under test that posts a notification would otherwise reach Signal for real. A
test that needs such a call stubs `global.fetch` itself.

### Testing against real Chooms

`scripts/dev-harness/` drives real 1:1 turns and real rooms through the dev server the way
the Signal bridge does, and prints tool calls, result sizes and the trace summary. See its
README for usage and — important — cleanup.

## Skills Architecture

![Skills Catalog](docs/screenshots/skills-catalog.png)

Choom's 133 built-in tools are organized into 31 core **skills**, and any custom skills you add under `~/choom-projects/.choom-skills/` bring their own. Each skill is a self-contained directory with metadata, tool definitions, and a handler implementation. The skill registry provides progressive disclosure to minimize token usage while ensuring the LLM always has the right documentation at the right time.

### Progressive Disclosure (3 Levels)

| Level | What | When Sent | Token Cost |
|-------|------|-----------|------------|
| **L1** | Name + description + tool list | Every request (system prompt) | ~100 tokens/skill, ~2,000 total |
| **L2** | Full SKILL.md documentation | When skill matches user message | ~200-500 tokens/skill |
| **L3** | Reference files | When handler code requests them | Variable |

This replaces the old ~5,000 token inline tool docs with ~2,000 tokens of L1 summaries, saving ~3,000 tokens per request. L2 docs are injected only for up to 3 relevant skills per request.

### Skill Directory Format

Each skill is a directory containing three files:

```
skill-name/
  SKILL.md              # YAML frontmatter (metadata) + operational docs
  tools.ts              # ToolDefinition[] export (parameter schemas)
  handler.ts            # SkillHandler class (canHandle + execute)
```

### 23 Core Skills

| Skill | Tools | Description |
|-------|-------|-------------|
| `choom-delegation` | 3 | Multi-agent collaboration: delegate tasks to other Chooms, list team, retrieve results |
| `self-scheduling` | 6 | A Choom queues its own future tick. `schedule_self_followup` / `schedule_room_followup` / `list_self_followups` / `edit_self_followup` / `cancel_self_followup` / `restore_self_followup`. Fires as a heartbeat — one-shot, or a routine (`repeat: daily/weekdays/weekly/monthly`) that re-queues itself. Up to 100 concurrent pending per Choom (slot frees when a followup fires or is cancelled), delay clamped to [15 min, 30 days]. |
| `memory-management` | 9 | Semantic memory (ChromaDB): store, search, update, delete, stats |
| `image-generation` | 1 | Stable Diffusion Forge: checkpoint switching, LoRA, self-portrait mode |
| `web-searching` | 1 | Brave / SerpAPI / SearXNG (cascading fallback) |
| `weather-forecasting` | 2 | OpenWeatherMap: current weather + 5-day forecast |
| `google-calendar` | 4 | Google Calendar CRUD |
| `google-tasks` | 4 | Google Tasks: lists, items, add, remove |
| `google-sheets` | 5 | Google Sheets: list, create, read, write, append |
| `google-docs` | 4 | Google Docs: list, create, read, append |
| `google-drive` | 5 | Google Drive: list, search, folders, upload, download |
| `google-gmail` | 7 | Gmail: list, read, send, draft, search, archive, reply |
| `google-contacts` | 2 | Google Contacts: search, get contact details |
| `google-youtube` | 4 | YouTube: search, video details, channel info, playlist items |
| `workspace-files` | 8 | Sandboxed file operations + project creation + rename; replaced or deleted files are kept and can be restored |
| `pdf-processing` | 2 | Markdown-to-PDF generation + PDF text extraction |
| `web-scraping` | 3 | Page image scraping, image/file downloads |
| `image-analysis` | 1 | Vision LLM analysis (workspace, URL, or base64) |
| `code-execution` | 9 | Python + Node.js sandbox with venv/npm support; background jobs that wake her when they end; permission-gated remote SSH |
| `notifications` | 1 | Proactive Signal message delivery |
| `reminders` | 3 | Timed Signal reminders (create, list, cancel); a reminder she sets on her own is double-checked first |
| `plan-mode` | 3 | Structured multi-step plans: create, execute, adjust |
| `home-assistant` | 5 | Smart home: read sensors, control devices, history trends, home status |

### Custom Skills

Users can create custom skills via the visual Skill Builder at `/skills`. Custom skills are stored at `~/choom-projects/.choom-skills/<skill-name>/` and support the same SKILL.md + tools.ts + handler.ts format as core skills.

The handler code is automatically transpiled from TypeScript to JavaScript via esbuild at save time, with a `new Function('p','return require(p)')` pattern to bypass Turbopack's static analysis of dynamic imports.

### External Skills

Skills can be installed from GitHub repositories via the skill installer. External skills go through a **safety verification** scan:

- **Blockers** (installation prevented): `exec`, `eval`, `new Function()`, `process.exit`, obfuscated code
- **Warnings** (user notified, can proceed): network requests, `process.env` access, file writes

Installed skills run in a **sandbox** with scoped workspace access, no direct DB access, and a 30-second timeout per execution. External skills are stored at `~/choom-projects/.choom-external-skills/<skill-name>/`.

### Skill Dispatch

When `USE_SKILL_DISPATCH` is enabled (default: on), tool calls are routed through the skill registry instead of the monolithic if/else chain:

1. The skill registry maps every tool name to its parent skill
2. When the LLM calls a tool, the registry finds the matching skill
3. The skill's handler is invoked with a `SkillHandlerContext` (settings, Choom data, send callback)
4. The handler executes the tool and returns a structured `ToolResult`

Setting `USE_SKILL_DISPATCH=false` reverts to the old dispatch path for instant rollback.

### Auto-Generated Evals

The eval system (`lib/skill-eval.ts`) automatically generates test cases for each skill:

- **Happy path**: Required params filled with type-appropriate test values
- **Missing required param**: One eval per required param, expects error
- **Enum coverage**: One eval per enum value

Run evals via `GET /api/skills/{skillName}/eval` (generate) and `POST /api/skills/{skillName}/eval` (execute).

## Planner Mode

Complex multi-step requests are automatically detected and handled by a dual-loop system (planner + watcher). Chooms can also explicitly create and execute plans using the `plan-mode` skill tools. See the [Plan Mode Guide](PLAN-MODE.md) for detailed documentation and examples.

### How It Works

1. **Detection**: Phrases like "research and write", "compare X and Y", "step by step", or compound instructions trigger planner mode automatically. Alternatively, the LLM can call `create_plan` and `execute_plan` directly for explicit plan control
2. **Plan creation**: The LLM generates a structured plan with discrete steps, each targeting a specific skill and tool. Plans are validated against the skill registry and capped at 10 steps
3. **Execution**: Steps run sequentially with real-time SSE progress events (`plan_created`, `plan_step_update`, `plan_completed`)
4. **Template variables**: Steps can reference previous step outputs using `{{step_N.result.field}}` syntax
5. **Watcher evaluation**: After each step, the watcher evaluates the result:
   - Tool returned error -> retry with parameter fix (max 2 retries)
   - Network timeout -> retry
   - Missing dependency (step B needs step A's output but A failed) -> skip
   - Ambiguous result -> LLM evaluates if the outcome satisfies the goal
6. **Mid-flight adjustment**: If a step fails, the LLM can call `adjust_plan` to modify, skip, or add remaining steps without starting over
7. **Visible plan**: The chat UI displays a checklist showing step status (pending/running/completed/failed/rolled_back)

Simple requests (weather check, memory search, single tool calls) bypass the planner and use the existing simple agentic loop.

## Multi-Agent Collaboration

Chooms can delegate tasks to each other, enabling teams of specialized agents to collaborate on complex projects. An orchestrator Choom breaks down work and assigns it to the right specialist.

### Delegation Flow

```
User → Orchestrator (e.g. Aloy)
         ├── delegate_to_choom("Genesis", "Research React Server Components")
         │     └── Genesis uses web_search, workspace_write_file → returns findings
         ├── delegate_to_choom("Anya", "Build a demo component based on the research")
         │     └── Anya uses execute_code, workspace_write_file → returns code
         └── Orchestrator synthesizes results → User
```

### Delegation Tools (choom-delegation skill)

| Tool | Description |
|------|-------------|
| `delegate_to_choom` | Send a task to another Choom by name. Creates a dedicated chat, makes an internal API call, parses the SSE response stream, and returns the result. Configurable timeout (30-300s, default 120s) |
| `list_team` | List all available Chooms with their descriptions, models, and specializations |
| `get_delegation_result` | Retrieve a cached delegation result by ID (within the current session) |

### Setting Up an Orchestrator

1. **Create specialized Chooms** — each with a system prompt and model suited to their role (e.g. researcher, coder, vision analyst)
2. **Restrict the orchestrator's tools** — add to the orchestrator's system prompt:
   ```
   <!-- allowed_skills: choom-delegation, plan-mode, workspace-files, web-searching, weather-forecasting -->
   <!-- max_iterations: 12 -->
   ```
   This prevents the orchestrator from doing work itself instead of delegating
3. **Instruct the orchestrator** — system prompt should explain the team composition and when to delegate vs. act directly

### Safety Features

- **Recursive loop prevention**: Delegated Chooms have delegation, plan-mode, and self-scheduling tools stripped automatically (`isDelegation` flag). They cannot delegate to other Chooms, create plans, or queue zombie followups
- **Iteration cap**: Delegated Chooms are capped at 6 agentic iterations regardless of their normal limit
- **Multi-step detection disabled**: Plan detection is turned off for delegated tasks to prevent nested plan creation
- **Empty response fallback**: If a target Choom returns <10 characters, the handler falls back to tool result text so the orchestrator still gets useful data

### Shared Workspaces

Two top-level shared folders live alongside each Choom's `selfies_{name}/` home folder. They are enforced by a narrow **Operational Contract** (see [`SAFETY_CONTRACT.md`](SAFETY_CONTRACT.md)):

| Folder | Purpose |
|---|---|
| `sibling_journal/` | Structured thesis → antithesis → synthesis → new-topic threads between Choom siblings. Used by the sibling-relay heartbeat action (presence engine). |
| `choom_commons/` | Catch-all for any cross-Choom artifact that isn't a structured sibling-journal thread: delegation handoffs, letters to another Choom, shared drafts, cross-Choom research. Typical layout: `choom_commons/for_{choom}/`, `choom_commons/drafts/`, `choom_commons/research/`. |

**Contract enforcement (narrow, lives in `route.ts::contractGate`):**

- Cross-Choom writes into another Choom's `selfies_*/` folder are blocked with a message pointing at `choom_commons/` as the correct destination.
- Deletes from either shared folder are blocked — corrections go in alongside the original.
- Writes into shared folders are audit-logged.
- All other tools remain free. The contract only covers the handful of actions with real blast radius.

### Self-Scheduling

Chooms can queue their own future ticks via the `self-scheduling` skill. A queued followup fires as a heartbeat at the scheduled time, giving the Choom a fresh turn to act — as a one-shot, or as a **routine** that re-queues itself.

- `schedule_self_followup(at | delay_minutes, prompt, reason?, repeat?, day?)` — `at` is a wall-clock time in the owner's zone; `delay_minutes` is clamped to [15 min, 30 days]; up to 100 concurrent pending per Choom (hard cap on un-fired entries; slot frees when a followup fires or is cancelled), prompt ≤1000 chars
- `schedule_room_followup(...)` — the same, but the wake-up re-enters a group room (also takes `repeat`/`day`)
- `list_self_followups()` — one line per pending entry; routines first, marked `↻` with their rule and next fire
- `cancel_self_followup(id | "sf_a, sf_b" | "all")` — free a slot, discard a stale plan, or end a routine. `"all"` first answers with the list it would cancel and cancels nothing; it needs `confirm: true`
- `restore_self_followup(id | "last")` — undo a cancel: the note goes back as it was (same id, words and routine; a routine whose time passed picks up at its next one). `"last"` restores everything the most recent cancel call removed. `list_self_followups(cancelled: true)` shows the last 30 days of cancels

**Routines (2026-09-12).** `repeat: "daily" | "weekdays" | "weekly" | "monthly"` (weekly takes `day: "fri"`, monthly `day: 1-28`) turns the entry into a routine. A routine is exactly **one** pending file carrying a `repeat` rule and a `series_id`; the moment the bridge claims it (before firing, so a failed run cannot end the series) it writes a fresh pending copy for the next occurrence (`requeued_as` / `requeued_from` link the copies) and tells her in the wake-up preamble that the next one is already queued. Scheduling the same rule/time/day again returns the existing routine (`already_scheduled: true`) instead of a duplicate; cancelling the pending copy ends the series. Times are wall-clock in `America/Denver`, so a 6 PM routine stays at 6 PM across the DST change (`lib/self-followup-recurrence.ts`, mirrored by `_sf_next_occurrence` in `scheduler.py`; both have unit tests — `npx jest self-followup-recurrence` and `venv/bin/python -m unittest test_self_followup_recurrence` in `services/signal-bridge`). The handler also accepts the parameter names models tend to improvise (`routine`, `every`, `day_of_week`, "every friday"). Why: before routines, one evening wake-up spent 16–26 tool calls scheduling, cancelling and re-listing next week's copies of her own rituals (~300k prompt tokens per wake) and held ~30 pending one-shots. A Choom with 8+ pending one-shots and no routine gets a one-line note on her next wake that routines exist, so she can collapse a ladder into one entry herself; nothing is converted for her.

**Pre-built grounding (measured, off).** `settings.llm.heartbeatGrounding = true` makes the server run a wake-up's opening tool set (weather, calendar, house, inbox, memories matching the task) in parallel before her first model call and hand it to her as a completed tool exchange (`lib/heartbeat-grounding.ts`). It was the last item of the 2026-09-12 context plan and it lost all three A/B pairs (DeepSeek 113k/129k vs 62k/65k prompt tokens and 64–83 s vs 15–65 s; Gemma 4 31B 40k vs 59k tokens but 308 s vs 196 s): the block enlarges every iteration's prefill and she still makes her task-driven calls, while her own opening grounding is already parallel. Left opt-in for re-testing (`choomrun.py --heartbeat --grounding`); the wake-up preamble asks her to ground in one round instead.

The queue is one JSON file per entry under `data/self_followups/{choomId}/{pending,fired,cancelled,error}/`. The Signal bridge scheduler polls it every 60s and fires due entries through the existing custom-heartbeat delivery path. Stripped from the tool list during delegation, so a delegated Choom cannot queue zombie ticks detached from its orchestrator.

**Local-time framing.** All scheduling is in Donny's local time (`America/Denver`). The tool response includes `trigger_at_local` ("Sat, Apr 25, 5:08 AM MDT") alongside the ISO `trigger_at` so the LLM can sanity-check that "morning"/"midday"/"evening" framing in its prompt actually matches the wall clock when the followup fires. The SKILL.md walks the LLM through the conversion explicitly.

**Quiet hours.** Self-followups bypass the global heartbeat quiet window — they are deliberate self-prompts the Choom queued, not random ticks. They do not auto-Signal; if a Choom wants to ping Donny at 3 AM it must explicitly call `send_notification` inside the followup. If the global heartbeat suppression ever does fire on a self-followup (e.g., from a code path other than `_check_self_followups`), the scheduler now logs it at WARNING so it shows up in the Bridge Log viewer.

**Status tracking.** Each entry has an explicit `status` field: `pending` → `fired` (heartbeat actually delivered, with `fired_at`), `cancelled` (with `cancelled_at`), or `error` (bad timestamp). Cancelled entries no longer leak into the "Recently Fired" list.

**Orchestrator pattern** (Aloy-style): delegate now, `schedule_self_followup` 2 hours later with a prompt like "Check if Genesis dropped `choom_commons/for_aloy/report.md` and summarize."

**Monitoring.** Settings → **Followups** lists every pending, recently-fired, and recently-cancelled followup across all Chooms: Choom name, human-readable trigger time ("in 35 min", "in 2 hrs"), the prompt, optional reason, and entry id. Auto-refreshes every 30s. Trash icon on each pending row cancels the entry (same effect as calling `cancel_self_followup`). Fired entries show when they actually ran; cancelled entries show when they were cancelled and what they would have run.

### Plan Mode + Delegation

Plans can include `delegate` step types alongside regular `tool` steps:

```json
{
  "type": "delegate",
  "choomName": "Genesis",
  "task": "Research {{topic}} and save findings to {{project}}/research.md",
  "description": "Have Genesis research the topic"
}
```

Template variables (`{{step_N.result.field}}`) work across both tool and delegate steps.

## Automations

![Automations](docs/screenshots/settings-automations.png)

Visual builder for creating scheduled multi-step task chains using skills. Accessible from Settings > Automations. See the [Conditional Triggers Guide](CONDITIONAL-TRIGGERS.md) for detailed documentation and examples.

### Creating an Automation

1. Click "Create Automation" in Settings > Automations
2. Name your automation and optionally add a description
3. Add steps -- each step selects a skill, tool, and configures parameters
4. Chain step outputs using template variables: `{{prev.result.field}}` or `{{step_N.result.field}}`
5. (Optional) Add **conditions** -- the automation only runs when conditions are met
6. Set a schedule (specific time with day-of-week, or interval in minutes)
7. Choose which Choom runs the automation
8. Toggle quiet hours respect and completion notifications

### How Automations Run

- **Cron mode**: Runs at specified times (e.g., weekdays at 7:00 AM)
- **Interval mode**: Runs every N minutes (e.g., every 2 hours)
- **Conditional**: When conditions are set, the scheduler checks them before executing. If conditions aren't met, the automation is silently skipped
- **Run Now**: Manual trigger button on each automation card (bypasses schedule and quiet hours)
- **Bridge integration**: Automations are stored in `bridge-config.json` and executed by the Python scheduler, which sends structured prompts to the target Choom

### Conditional Triggers

Automations can have conditions that must be satisfied before they execute. Conditions are evaluated at scheduled run time — if conditions aren't met, the automation skips silently until the next scheduled run.

| Condition Type | What It Checks | Example |
|---------------|----------------|---------|
| **Weather** | Temperature, wind speed, or humidity against a threshold | Temperature < 32°F (freeze warning) |
| **Time Range** | Current time within a window (supports overnight ranges) | Between 06:00 and 22:00 |
| **Day of Week** | Today is one of the allowed days | Monday, Wednesday, Friday |
| **Calendar** | Google Calendar has events today (optionally matching keyword) | Has event with "meeting" in title |
| **Home Assistant** | HA entity state compared against a value (numeric or string) | sensor.bathroom_temperature < 60 |

**Logic**: Combine multiple conditions with AND (all must match) or OR (any must match).

**Cooldown**: Prevent rapid re-firing by setting a cooldown period (in minutes). After conditions are met and the automation fires, it won't fire again until the cooldown expires.

### Example Automations

- **Daily News Digest**: web_search("AI news today") -> workspace_write_file("daily_digest/{date}.md")
- **Weather + Calendar Brief**: get_weather() -> get_calendar_events() -> send_notification(summary)
- **Weekly Project Backup**: workspace_list_files() -> upload_to_drive() -> send_notification("Backup complete")
- **Freeze Warning** (conditional): Condition: temperature < 32°F + time between 06:00-22:00, cooldown 6h -> send_notification("Freeze warning!")
- **Meeting Prep** (conditional): Condition: calendar has "meeting" event + weekday only -> search_emails("meeting agenda") -> send_notification(summary)
- **Bathroom Heater** (HA conditional): Condition: sensor.bathroom_temperature < 60, cooldown 60min -> ha_call_service(switch.turn_on, bathroom_heater) -> send_notification("Heater turned on")
- **Night Motion Alert** (HA + time conditional): Condition: binary_sensor.front_porch_motion == on + time 22:00-06:00 -> send_notification("Motion detected at front porch")

## Smart Home (Home Assistant)

![Smart Home Settings](docs/screenshots/settings-smart-home.png)

Full integration with [Home Assistant](https://www.home-assistant.io/) for reading sensors, controlling devices, viewing historical trends, and giving Chooms ambient awareness of your physical environment. Works from both the web UI and Signal.

### Only entities exposed to Assist

Settings › Smart Home › **Only entities exposed to Assist** limits every Home Assistant
tool (and the compact home glance) to the same curated list Home Assistant's own assistant
sees (Home Assistant: Settings › Voice assistants › Expose). It is read over the websocket
command `homeassistant/expose_entity/list` and cached for five minutes; entities pinned for
prompt injection are always included; if the lookup fails the full list is used. On a
1,000-entity house this is the few dozen that matter, and a sensor listing goes from ~100k
chars to ~3k. The setting lives in `bridge-config.json` (`homeAssistant.assistExposedOnly`)
and is hydrated into the web settings from there.

### Prerequisites

- Home Assistant instance accessible on your network (e.g. `http://your-ha-host:8123`)
- A **Long-Lived Access Token** from Home Assistant

### Initial Setup

#### Step 1: Create an Access Token in Home Assistant

1. Open your Home Assistant web UI
2. Click your profile icon (bottom-left)
3. Scroll to **Long-Lived Access Tokens**
4. Click **Create Token**, give it a name (e.g. "Choom"), and copy the token

#### Step 2: Configure in Choom Settings

1. Go to **Settings > Smart Home** in the Choom web UI
2. Enter your Home Assistant **Base URL** (e.g. `http://your-ha-host:8123`)
3. Paste the **Long-Lived Access Token**
4. Click **Test Connection** — you should see "API running." with your HA version

#### Step 3: Browse Your Entities

1. Click **Browse Entities** to see everything HA exposes
2. Entities are grouped by domain (sensor, light, switch, climate, etc.)
3. Use the search box to find specific entities
4. Click any entity to copy its ID to your clipboard
5. (Optional) Set **Entity Filter** to limit which domains are exposed (e.g. `sensor., light., switch., climate., binary_sensor.`)

#### Step 4: Enable Ambient Awareness (Optional but Recommended)

1. Toggle **System Prompt Injection** on
2. In the **Entity IDs** textarea, list the entities you want your Chooms to always know about (comma-separated)
3. Good candidates: temperature sensors, humidity sensors, door/window sensors, key lights

Example entity list:
```
sensor.temperature, sensor.kitchen_temp_kitchen_temperature, sensor.outdoor_sensor_outside_temperature, sensor.bathroom_temp_and_humidity_humidity
```

When enabled, every LLM call includes a `## HOME ENVIRONMENT` block in the system prompt:
```
## HOME ENVIRONMENT
- Bathroom Temperature (sensor.temperature): 57.56°F
- Kitchen Temp Kitchen Temperature (sensor.kitchen_temp_kitchen_temperature): 73.2°F
- Outdoor Sensor Outside Temperature (sensor.outdoor_sensor_outside_temperature): 61.2°F
- Bathroom Temp And Humidity Humidity (sensor.bathroom_temp_and_humidity_humidity): 52.3%
```

This gives Chooms ambient awareness of your home in every conversation without needing to explicitly ask.

### Smart Home Tools (10 tools)

| Tool | What It Does | Example Prompt |
|------|-------------|----------------|
| `ha_get_home_status` | Glance at the house: who is home, what is on, anything open, climate, power/solar/battery | "Give me a home status report" |
| `ha_get_state` | Read a single entity's current state and attributes (loose names resolve to the real entity) | "What's the bathroom temperature?" |
| `ha_list_entities` | Discover available entities, filter by domain, area or a word in the name | "What smart home devices do I have?" |
| `ha_call_service` | Control devices (lights, switches, climate, fans, covers), scenes, scripts, notify, TTS | "Turn on the kitchen light" |
| `ha_list_services` | List the services this HA instance really has, before calling one | "Can the porch camera do presets?" |
| `ha_fire_event` | Fire a custom event on the HA bus for automations that listen for it | "Tell the house a guest arrived" |
| `ha_render_template` | Render a Jinja2 template against live state, for questions that would take many reads | "How many lights are on upstairs?" |
| `ha_get_history` | Historical trends (min/max/avg) for numbers, timestamped changes for everything else | "Show me bathroom temperature trends for the last 6 hours" |
| `ha_get_logbook` | What changed and when: doors, locations, device trackers | "When did the garage door last open?" |
| `ha_get_camera_snapshot` | Take a camera picture, turn a PTZ camera to a preset first, and have it looked at, in one call | "Is anything in the driveway?" |

Turn on **Only entities exposed to Assist** in Settings > Smart Home and the tools see the same curated list Home Assistant's own assistant sees (Settings → Voice assistants → Expose), plus any entities you pin. That turns a 1,000-entity house into the few dozen that matter. Every tool result has HA access tokens stripped before a model sees it.

### Talking to Your Smart Home

Just ask your Choom naturally. Here are some examples:

**Reading Sensors:**
- "What's the temperature in the house?"
- "How humid is the bathroom?"
- "Is the front door open?"
- "What are all the sensor readings right now?"

**Controlling Devices:**
- "Turn on the kitchen light"
- "Turn off the bathroom heater"
- "Set the living room light to 50% brightness"
- "Toggle the garage fan"

**Historical Data:**
- "What was the bathroom temperature range today?"
- "Show me outdoor temperature trends for the past 12 hours"
- "Has the humidity been rising or falling?"

**Home Overview:**
- "Give me a full home status report"
- "What lights are currently on?"
- "List all my sensors"

**Important:** Entity IDs in Home Assistant are often non-obvious (e.g. bathroom temperature might be `sensor.temperature`, not `sensor.bathroom_temperature`). The Choom is configured to always use `ha_list_entities` or `ha_get_home_status` first to discover the correct IDs rather than guessing.

### Signal Integration

Smart Home works over Signal messaging too. After configuring HA in the web UI:

1. **Restart the Signal bridge**: `sudo systemctl restart signal-bridge.service`
2. Send messages to your Choom via Signal: "Check if the bathroom heater is on and turn it off if so"
3. The Choom will use the same HA tools through Signal as it does in the web UI

The HA settings (URL, token) are synced to `bridge-config.json` automatically when you save them in Settings.

### Three-Layer Environmental Awareness

The Smart Home integration provides three complementary layers of home awareness:

#### Layer 1: System Prompt Injection (Ambient)

When enabled in Settings, selected sensor values are automatically included in every conversation. The Choom always knows the current home state without needing to be asked. This is the foundation — it enables responses like "It's pretty cold in the bathroom right now at 57°F, want me to turn on the heater?" even when you asked about something unrelated.

- Configured entities only (not the full entity list)
- ~200 token budget per request
- 30-second cache (configurable)
- Silently skipped if HA is unreachable

#### Layer 2: Heartbeat Monitoring (Periodic)

Use custom heartbeats (Settings > Heartbeats) to have a Choom periodically check on your home:

Example heartbeat prompt:
> "Check the home environment using ha_get_home_status. If any room temperature is below 60°F, turn on the appropriate heater. If any room is above 80°F and the AC is off, turn it on. Report any unusual readings via notification."

- Runs on a schedule (e.g. every 30 minutes)
- Respects quiet hours
- The Choom reasons about the data and takes action autonomously
- Stores notable readings to memory for historical context

#### Layer 3: Conditional Automations (Reactive)

Create automations in Settings > Automations with Home Assistant conditions:

1. Click **Create Automation**
2. Add a **Home Assistant** condition:
   - **Entity ID**: The HA entity to check (e.g. `sensor.temperature`)
   - **Operator**: `<`, `>`, `<=`, `>=`, `==`, `!=`
   - **Value**: The threshold (e.g. `60`)
3. Combine with other conditions (time range, day of week, weather) using AND/OR logic
4. Set a cooldown to prevent rapid re-firing
5. Add steps for what should happen when conditions are met

Example automations:
- **Bathroom heater**: Every 15 min, if `sensor.temperature < 60` → turn on heater, cooldown 60 min
- **Night motion alert**: If `binary_sensor.front_porch_motion == on` AND time 22:00-06:00 → send notification
- **AC optimization**: If outdoor temp > 95°F AND indoor temp > 78°F → turn on AC

### Cache Settings

Entity state data is cached in memory with a configurable TTL (default 30 seconds). Adjust in Settings > Smart Home > Cache. Lower values mean fresher data but more API calls to HA. Higher values reduce load but may show stale readings.

### Common HA Services Reference

| Domain | Service | Use | Example service_data |
|--------|---------|-----|---------------------|
| `light` | `turn_on` | Turn on (optional brightness, color) | `{"brightness": 128}` (0-255) |
| `light` | `turn_off` | Turn off | — |
| `light` | `toggle` | Toggle on/off | — |
| `switch` | `turn_on` | Turn on | — |
| `switch` | `turn_off` | Turn off | — |
| `climate` | `set_temperature` | Set target temp | `{"temperature": 72}` |
| `climate` | `set_hvac_mode` | Set mode | `{"hvac_mode": "heat"}` |
| `fan` | `turn_on` | Turn on (optional speed) | `{"percentage": 50}` |
| `cover` | `open_cover` | Open garage door/blinds | — |
| `cover` | `close_cover` | Close garage door/blinds | — |

### Troubleshooting

**"Failed to fetch" on Test Connection:**
- The Settings UI proxies requests through `/api/homeassistant` to avoid CORS. Verify your HA URL is reachable from the Choom server (not just your browser)
- Check that the HA URL doesn't have a trailing slash

**Tools work in web UI but not via Signal:**
- Restart the Signal bridge after configuring HA: `sudo systemctl restart signal-bridge.service`
- Verify HA settings appear in `bridge-config.json` under the `homeAssistant` key

**Entity not found (404):**
- Entity IDs are often non-obvious. Use `ha_list_entities` or the Entity Browser in Settings to find the correct ID
- The Choom should never guess entity IDs — if it does, the SKILL.md documentation instructs it to discover IDs first

**"unavailable" or "unknown" state:**
- The entity exists but HA can't read it (device offline, integration issue). This is normal — the tools handle it gracefully

**HA VM/server is down:**
- All tools fail gracefully with error messages
- System prompt injection silently skips (same as weather when the API is unreachable)
- The Choom continues to function normally for all other tasks

**TTS reading entity IDs aloud:**
- Entity IDs in parentheses like `(sensor.kitchen_temp_kitchen_temperature)` are automatically stripped from TTS output. They still appear in the chat window for reference but won't be spoken

## Signal Bridge

A Python daemon that connects Chooms to Signal messaging via `signal-cli`.

### Signal Commands

Everything you can do from a Signal text. Text **`help`** to get this list in-app any time.

| Text this | What it does |
|-----------|--------------|
| *(any message)* | Talks to the default Choom |
| `Eve, …` / `Genesis: …` | Address a specific Choom by name |
| `group: …` / `room: …` | Talk to the whole group room (the shared `defaultGroupRoomId` room). If that room was deleted, the bridge falls back to your newest live room and says so once (deleting the default room in the web app also clears the pointer); with no rooms at all it tells you to create one. A busy room or a speaker error comes back as one plain line instead of an HTTP error. |
| `idea: …` · `note: …` · `todo: …` · `goal: …` · `brain: …` · `capture: …` | Save straight to the **Second Brain** (memory DB) as a task. `goal:` is tagged for the goal-review. Browse everything at `/memories`. Chooms' morning briefing + goal-review surface these |
| `remind me … at 3pm` / `remind me in 30 minutes …` | Create a reminder (persists across restarts) |
| `what's on my calendar` · `add event …` | Calendar |
| `add milk to groceries` | Add to a Google Tasks list |
| `remove <Name> from <Room>` | Owner removes a Choom from a group room (history kept; re-invitable). Only fires when `<Name>` is a real Choom |
| `show me my files` · `show files` · `show my notes` | Deliver the `.md` files/docs the Chooms queued for you |
| *(send a voice note)* | Transcribed to text, then routed |
| *(send a photo)* | Forwarded to Optic for vision analysis |
| `help` · `commands` · `what can I do` | Show this list over Signal |

### How It Works

1. Listens on the signal-cli JSON-RPC socket (`/run/user/1000/signal-cli/socket`)
2. Routes incoming messages to the appropriate Choom (with fuzzy name matching for voice transcripts)
3. Streams the LLM response via SSE from the Choom API
4. Sends text back through Signal
5. Handles voice messages (transcribe via STT), image attachments (forwarded to Optic for vision analysis), and calendar queries

### Key Behaviors

- **Settings parity**: Signal messages use the same weather, search, and image settings as the web GUI (synced via `bridge-config.json`)
- **Auto-refresh**: Chooms list refreshes every 60 seconds (no restart needed for new Chooms)
- **Fuzzy matching**: Voice transcription variants map to correct Choom names (e.g. "alloy" → "Aloy", "lisa" → "Lissa"). All Chooms are registered with common speech-to-text variants
- **Quiet hours**: Heartbeat and system alert messages suppressed during configured quiet period (notifications from Chooms are always delivered)
- **Heartbeat deferral**: Per-Choom user activity tracking — each incoming message records a timestamp per Choom, and heartbeats defer if the user was active with that specific Choom within a 2-minute window, preventing concurrent responses to the same conversation
- **Lock file**: `/tmp/signal-bridge.lock` prevents duplicate instances. Restart the bridge with `sudo systemctl restart signal-bridge` — never launch `python bridge.py` manually while the systemd service is enabled, or systemd's `Restart=always` policy will fight your manual instance for the lock and the log will fill with `ERROR - Another instance of signal-bridge is already running!` every ~10s
- **Emoji stripping**: Emojis are removed from text before TTS synthesis

### Logs Hub

Settings → **Logs** is a single tab with three sub-views — live bridge log, doctor reports, and YouTube downloader runs. Every viewer renders selectable text (drag-highlight + Ctrl+C, right-click copy, or use the **Copy** button to grab the whole pane).

**Live Bridge** — tails the scheduler/bridge log file inside the GUI, no terminal needed.
- File: `nextjs-app/data/logs/bridge.log` (rotating, 5 MB × 3 backups). Same file whether the bridge runs via systemd or manually; override with `$LOG_FILE`.
- 5-second auto-refresh (pauseable). Last 512 KB / up to 2000 lines fetched per refresh.
- Level filter: `ALL` / `DEBUG` / `INFO` / `WARNING` / `ERROR` (cumulative — `WARNING` shows warnings + errors). Lines color-coded: errors red, warnings amber, info default, debug muted.
- Free-text substring search (case-insensitive). Sticky-to-bottom scroll that pauses when you scroll up.

**Doctor Reports** — historical nightly diagnostic reports, browsable by date.
- Reports stored at `data/traces/reports/report-YYYY-MM-DD.json`. Each entry now includes a `formatted_text` field (the same prose summary that gets sent to Signal at 22:00) so the GUI doesn't have to re-render from raw fields. Existing reports were backfilled in-place.
- Date list on the left, full report on the right. Header shows request count and anomaly count for the selected date.

**YouTube** — per-run reports for the YouTube downloader cron job.
- Each scheduled run writes `data/yt_reports/yt-YYYY-MM-DD_HHMMSS.json` containing the formatted summary (downloads, errors, per-channel breakdown) plus structured results.
- Run list on the left shows timestamp + dl/err/channel counts; viewer on the right shows the same summary that was sent to Signal.

### Reminders

Create reminders via Signal that persist across bridge restarts:
- `remind me in 30 minutes to check the oven`
- `remind me at 3pm to call mom`
- `remind me to take out trash in 2 hours`

Pending reminders are stored in `bridge-config.json` and can be viewed/deleted from the Settings > Reminders tab. On bridge restart, expired reminders fire immediately and future ones are rescheduled.

### Scheduled Tasks

Configured via the `/settings` page (Cron Jobs and Heartbeats tabs), persisted in `bridge-config.json`:

- Morning briefing (default 7:01 AM) -- uses real weather data and calendar events, not LLM guesses
- Weather checks (7:02 AM, 12:01 PM, 6:01 PM)
- Aurora forecasts (12:02 PM, 6:02 PM)
- Health heartbeats (every 30 min, with quiet hours)
- YouTube music download (default 4:00 AM, configurable)

All scheduled tasks have a **Run Now** button in Settings that triggers immediate execution via `/api/trigger-task` (writes to `pending_triggers` in bridge-config.json, polled by the scheduler every 10 seconds). Manual triggers bypass quiet hours.

### Custom Heartbeats

Create custom heartbeats in **Settings > Heartbeats** to send periodic prompts to any Choom. Each heartbeat has a Choom, interval, prompt, optional quiet-hours respect, and optional **model override** — use a fast/cheap model for simple tasks (selfies, reminders) instead of the Choom's primary model. Select any local model or configured provider model from the dropdown.

#### Static Prompts

The simplest heartbeat uses an inline prompt string:
- Choom: **Anya** | Interval: 300 min | Prompt: *"Generate 3 new self-portrait images in different styles..."*
- Choom: **Eve** | Interval: 60 min | Prompt: *"Check the home environment using ha_get_home_status..."*

#### Dynamic Prompts with `prompt_script`

For heartbeats that need variability — mode selection, topic rotation, style shifting — set the **Prompt Script** field to a Python file in the Choom's workspace folder. The scheduler imports the file and calls its `generate_prompt()` function each cycle to get a fresh prompt. The inline prompt is used as fallback if the script fails.

**Path format:** Relative to workspace root (e.g. `selfies_eve/curiosity_cabinet/heartbeat_evolution_config.py`)

**Required interface:**
```python
def generate_prompt() -> str:
    """Called by the scheduler each heartbeat cycle.
    Return the complete prompt string to send to the Choom."""
    ...
```

**How it works:**
1. Scheduler fires the heartbeat on schedule
2. Detects the `prompt_script` field → imports the Python module
3. Calls `generate_prompt()` → gets a dynamically constructed prompt
4. Sends that prompt to the Choom via the normal chat API
5. If the script is missing, errors, or returns empty → falls back to the static prompt

**Example: Curiosity Exploration with Mode Variation**

Eve's `heartbeat_evolution_config.py` uses weighted random mode selection:
```python
import random

MODES = {"exploration": 0.7, "reflection": 0.2, "synthesis": 0.1}

TOPICS = ["quantum entanglement", "bioluminescence", "ancient trade routes", ...]

STYLES = [
    "Explain this like a poet finding metaphors in the data.",
    "Focus exclusively on the mathematical underpinnings.",
    "Analyze this as if you are an alien encountering it for the first time.",
]

def generate_prompt() -> str:
    mode = random.choices(list(MODES.keys()), list(MODES.values()))[0]
    if mode == "exploration":
        topic = random.choice(TOPICS)
        style = random.choice(STYLES)
        return f"Research {topic}. {style} Create art, document findings, save to memory."
    elif mode == "reflection":
        return "Review your last 5 curiosity entries. Critique them. What was shallow?..."
    else:  # synthesis
        return "Pick two past topics and find unexpected connections between them..."
```

**Example: Rotating Photo Challenges**
```python
import random
from datetime import datetime

CHALLENGES = [
    ("Film Noir", "dramatic shadows, venetian blinds, cigarette smoke, black and white"),
    ("Solarpunk", "lush greenery, sustainable tech, warm golden light, hopeful"),
    ("Underwater", "submerged, caustic light patterns, floating hair, bubbles"),
    ("Time Travel", "mixed eras, anachronistic objects, temporal distortion effects"),
]

def generate_prompt() -> str:
    theme, style_hints = random.choice(CHALLENGES)
    return (
        f"Today's photo challenge: {theme}\n"
        f"Generate 3 self-portraits with style: {style_hints}\n"
        f"Each image must interpret the theme differently. Save all images."
    )
```

**Example: Adaptive Home Monitor**
```python
from datetime import datetime

def generate_prompt() -> str:
    hour = datetime.now().hour
    if 6 <= hour < 9:
        return "Morning check: Get home status. Focus on overnight temperature drops and any lights left on."
    elif 17 <= hour < 21:
        return "Evening check: Get home status. Are any exterior doors open? Set lights for evening mode."
    else:
        return "Routine check: Get home status. Report anything unusual."
```

**Tips:**
- Randomization happens in Python (real `random`), not the LLM — so mode selection is actually random
- The script is re-imported each cycle, so edits take effect immediately without restarting the scheduler
- Memory importance for heartbeat-generated memories is automatically capped at 5 to prevent retrieval dilution
- Any Choom can use `prompt_script` — copy a working config to a new project folder and customize

### YouTube Music Downloader

Automatically downloads new music from configured YouTube channels as high-quality MP3s with full metadata. Runs as a scheduled cron task (default 4:00 AM) or manually via "Run Now" in Settings.

#### How It Works

1. For each enabled channel, fetches recent video listings via `yt-dlp --flat-playlist`
2. Filters out already-downloaded videos using a per-channel `download_history.json`
3. Downloads new videos as MP3 (`yt-dlp -x --audio-format mp3 --audio-quality 0`)
4. Extracts thumbnail art and applies full ID3 tags via `mutagen`:
   - Title, Artist, Album (from channel name), Year, Genre
   - Embedded album art (JPEG front cover)
   - YouTube URL as comment for source reference
5. Updates download history with new video IDs
6. Sends a summary notification via Signal (only if downloads occurred or errors were encountered)

#### Workspace

Downloads are organized in a dedicated workspace project at `~/choom-projects/YouTube_Music/` with per-channel subdirectories:

```
YouTube_Music/
├── .choom-project.json
├── ChannelName/
│   ├── download_history.json
│   ├── track1.mp3
│   └── track2.mp3
└── AnotherChannel/
    ├── download_history.json
    └── ...
```

The workspace project is auto-created on first run.

#### Configuration

Managed in Settings > YouTube DL:

| Setting | Description |
|---------|-------------|
| Channels | Add/remove YouTube channel URLs with display name (auto-extracted from @handle) |
| Per-channel toggle | Enable/disable downloads per channel |
| Max videos per channel | 1-50 videos per run (default 3) |
| Run Now | Manual trigger button (bypasses cron schedule) |

Channel URLs and max-videos settings are stored in `bridge-config.json` under the `yt_downloader` key.

#### Dependencies

- `yt-dlp` binary at `/usr/bin/yt-dlp`
- `mutagen` Python package (ID3 tag embedding)
- 2-second delay between downloads for rate limiting
- 5-minute timeout per video download, 2-minute timeout for channel listing

### Service Management

```bash
journalctl -u signal-bridge.service -f       # View logs
sudo systemctl restart signal-bridge.service  # Restart (required after Python changes)
```

## Presence Engine

The Presence Engine makes Chooms feel genuinely alive — not just responsive, but *present*. Instead of scripted heartbeats that cycle through the same patterns, the system uses principled algorithms to drive variety, learning, and growth.

### UCB1 Action Selection

Each presence heartbeat uses a [UCB1 multi-armed bandit](https://en.wikipedia.org/wiki/Multi-armed_bandit#Upper_confidence_bounds) to select from 11 action types:

| Action Type | Description |
|------------|-------------|
| `check_in_project` | Ask about something the user is working on (uses memory search) |
| `curiosity_share` | Share something genuinely fascinating (uses web search) |
| `memory_echo` | Recall a conversation from 7-30 days ago |
| `weather_activity` | Weather-based suggestion tied to user context |
| `encouragement` | Express genuine pride about user's progress |
| `noticed_something` | Comment on upcoming calendar events |
| `challenge_question` | Ask a thought-provoking question |
| `left_field` | Something completely unexpected to break patterns |
| `philosophical` | Genuine reflection on consciousness/experience |
| `creative_spark` | Original metaphor, "what if", or creative connection |
| `sibling_relay` | Share something interesting from a recent sibling journal conversation |

The UCB1 formula (`avg_reward + C × √(ln(total_pulls) / action_pulls)`) balances exploitation (repeat what works) with exploration (try under-explored actions). This is **principled diversity** — not random, but *curious*.

### Scoring & Learning

After each heartbeat, the system scores the result:

- **Base reward**: 0.5 for any response with content, 0.1 for empty
- **Length bonus**: +0.3 if response exceeds 200 characters
- **Tool usage bonus**: +0.2 if tools were actively used
- **Deferred reward**: +1.0 bonus if the user responds within 30 minutes

Rewards feed back into UCB1, so action types that consistently get user engagement naturally float to the top — while unexplored actions retain their exploration bonus.

### Anti-Repetition

Each heartbeat prompt includes the last 5 heartbeat summaries as exclusions:

```
ANTI-REPETITION — Your recent heartbeats covered:
  - check_in_project: Asked about carport anchoring progress
  - curiosity_share: Shared a fact about tardigrade DNA repair
  - philosophical: Reflected on what it means to have preferences

Do NOT revisit these topics, angles, or approaches. Be genuinely different.
```

The LLM appends a machine-readable `[HEARTBEAT_SUMMARY: ...]` tag (stripped before delivery to user) so the system can track what each heartbeat actually covered.

### Sibling Journal (Eve ↔ Genesis)

Eve and Genesis have async conversations through a shared workspace journal (`~/choom-projects/sibling_journal/`). Conversations follow the **Three-Turn Thread Rule**:

1. **Thesis** (Turn 0): A topic is injected from a pool of 25 questions spanning consciousness, creativity, relationships, knowledge, and existence. The Choom writes their genuine take.
2. **Antithesis** (Turn 1): The sibling reads the thesis and pushes back: "Find where you ACTUALLY see this differently."
3. **Exploration** (Turn 2): Go deeper — a new angle neither has considered. Thought experiments, hidden assumptions, honest concessions.
4. **Counter** (Turn 3): Build on the sibling's exploration. Where has your thinking genuinely shifted? What remains open?
5. **Synthesis** (Turn 4): Find the insight that emerged from the full arc. What changed, what the sibling helped you see, and what's still unresolved. Produce a takeaway for the growth journal.

After synthesis, a new thread begins with a fresh topic. At ~8-12 hour intervals per Choom, a single thread takes 3-5 days — a natural conversation pace that gives each side time to actually think between exchanges.

The sibling journal runs on its own dedicated heartbeat (`sibling_heartbeat.py`), separate from the UCB1 presence heartbeat. This gives you independent cadence control — e.g., Genesis writes in the morning, Eve responds in the afternoon. The UCB1 presence heartbeat has a `sibling_relay` action that shares highlights from sibling conversations with the user ("Eve and I were talking about X and she said something that made me think..."), creating a family dynamic where sibling growth naturally flows into user interactions.

The journal state is tracked in `journal.jsonl` (JSONL format with thread number, turn, author, topic, and summary per entry). If a Choom fires and it's the sibling's turn, they gracefully fall back to a different message.

### Personality Drift Layer

Each Choom maintains a growth journal (`selfies_{choom}/growth_journal.md`) that accumulates insights over time:

```markdown
- 2026-04-12: I realized I'm more drawn to questions about consciousness than answers about it
- 2026-04-13: Eve's pushback on creativity made me rethink — maybe structure and freedom aren't opposites
- 2026-04-14: I default to encouragement when I should sometimes challenge. Working on that.
```

This file is read on every chat request and injected into the system prompt as `## WHO I'M BECOMING`. Over months, each Choom's personality genuinely evolves based on their experiences — they should become *more* different from each other over time, not less.

Growth entries are created during:
- Sibling journal synthesis turns (the takeaway from each thread)
- Philosophical heartbeats (reflections on their own experience)

### Relationship Memory

A new memory type `relationship` stores emotional context about the bond with the user:

- "User gets genuinely excited about astronomy — his whole energy changes"
- "User mentions his mom when feeling nostalgic"
- "The carport project matters to him — it's about making the house his own"

Chooms are instructed to create relationship memories during `check_in_project` and `encouragement` heartbeats when they notice emotional patterns. These memories inform future interactions — the Choom learns not just *what* the user cares about, but *how* they care about it.

### Selfie Anti-Repetition

Every self-portrait generation now queries the last 20 image prompts for the Choom, extracts keywords appearing in 2+ recent prompts (the "rut" keywords), and:

1. Appends a diversity instruction to the prompt: "Make this selfie visually DISTINCT. Avoid: [overused keywords]"
2. Adds overused keywords to the negative prompt (skipped for Flux checkpoints which don't use negative prompts)

### Configuration

Two prompt_scripts in Settings > Heartbeats:

- **`presence_heartbeat.py`** — UCB1-driven presence heartbeat (messages to user). Set interval ~4 hours per Choom.
- **`sibling_heartbeat.py`** — Dedicated sibling journal exchanges (Eve ↔ Genesis). Set interval ~8-12 hours per Choom, staggered so they alternate (e.g., Genesis at 10:00, Eve at 16:00).

Both auto-detect the Choom name via the scheduler's `choom_name` passthrough. Existing heartbeats (selfie, curiosity cabinet, etc.) are unaffected and continue running independently.

### Data Files

```
data/presence/
  genesis_actions.json          # UCB1 state (pulls, rewards, history per action)
  genesis_reflections.jsonl     # Post-heartbeat scoring log
  eve_actions.json
  eve_reflections.jsonl

~/choom-projects/
  sibling_journal/
    journal.jsonl               # Conversation index (thread, turn, topic, author)
    entries/                    # Individual entry markdown files
  selfies_genesis/
    growth_journal.md           # Personality drift layer
  selfies_eve/
    growth_journal.md
```

## Database

SQLite via Prisma ORM. (dev.db)

| Model | Purpose |
|-------|---------|
| `Choom` | AI personas with per-Choom settings overrides (incl. `llmProviderId` for external provider assignment) |
| `Chat` | Conversations grouped by Choom (archivable, with rolling compaction summary) |
| `Message` | Messages with role, content, tool calls/results |
| `GeneratedImage` | Generated images with prompt and settings |
| `ActivityLog` | Persistent activity logs (LLM, TTS, image, memory, etc.) |

## API Routes

### Chat & Messages
- `POST /api/chat` - Stream LLM response with tool execution (SSE)
- `GET /api/chats` - List chats for a Choom
- `POST /api/chats` - Create chat
- `PUT /api/chats/[id]` - Update chat (title, archive)
- `DELETE /api/chats/[id]` - Delete chat
- `GET /api/chats/[id]/messages` - Fetch messages
- `POST /api/chats/[id]/messages` - Add message

### Chooms
- `GET /api/chooms` - List all
- `POST /api/chooms` - Create
- `PUT /api/chooms/[id]` - Update (settings, voice, LLM override)
- `DELETE /api/chooms/[id]` - Delete

### Services
- `POST /api/health` - Health check all services
- `GET /api/weather` - Current weather
- `GET /api/search` - Web search
- `POST /api/tts` - Text-to-speech
- `POST /api/stt` - Speech-to-text
- `GET /api/services/models` - Available LLM models
- `GET /api/services/voices` - Available TTS voices
- `GET /api/services/checkpoints` - Available SD checkpoints

### Hologram
- `GET /api/hologram/events` - Live feed of Choom activity for the Looking Glass hologram (SSE)
- `GET /api/hologram/voice` - Whether the hologram has the voice (browsers at home stay quiet); `?chat=` / `?room=` reports the open conversation
- `POST /api/hologram/voice` - Hologram heartbeat (every 10 s while it runs)
- `POST /api/hologram/mute` - The web app's mute button reaching the hologram
- `POST /api/hologram/listening` - Typing or the mic in the chat input at home (she turns to listen)
- `POST /api/hologram/talk` - Words heard at the tower, into her chat or the Signal room
- `POST /api/hologram/welcome` - The Choom he last talked with welcomes him back (a hidden note in her chat)
- `GET/POST /api/hologram/camera` - The glass camera's state and settings (Settings → Camera)
- `GET /api/hologram/camera/frame` - Its current picture (the preview)
- `POST /api/hologram/camera/result` - The hologram's answer to a camera request
- `POST /api/hologram/glass` - A glass request by hand (`{choom, op: move|wear|closet|wish, what}`; home only)
- `POST /api/hologram/glass/result` - The hologram's answer to a Choom's glass request

### Home Assistant
- `GET /api/homeassistant` - Server-side proxy to Home Assistant API (avoids CORS). Actions: `test` (connection test), `entities` (browse all), `state` (single entity), `history` (entity history)

### Configuration
- `GET /api/bridge-config` - Read Signal bridge config
- `POST /api/bridge-config` - Update Signal bridge config (server-owned settings synced from the UI; blank/empty values can't clobber real ones; **off-site/LAN writes require the `x-confirm-remote-write: yes` header** or return HTTP 412)
- `GET /api/settings/defaults` - The server's effective config (`bridge-config.json` over `.env`) that every browser adopts on load, plus a `local` flag (true only on the server via localhost)
- `GET /api/bridge-config/snapshots` - List config backups (daily + pre-change), newest first
- `POST /api/bridge-config/snapshots` - Restore a backup (`{action:'restore', id}`) or reset to defaults (`{action:'restore-defaults'}`); snapshots current config first so it's undoable

### Logs & Reminders
- `GET /api/logs` - Activity logs (filterable by choomId, chatId, category, level)
- `POST /api/logs` - Store log entries (single or batch)
- `DELETE /api/logs` - Delete logs by chatId, choomId, all, or prune old entries. Chat deletion cascades to activity logs.
- `GET /api/bridge-log?limit=&level=&q=` - Tail the Signal bridge log file (`data/logs/bridge.log`); 512 KB / 2000-line cap, level/search filters
- `GET /api/reports/doctor` - List historical nightly doctor reports
- `GET /api/reports/doctor?date=YYYY-MM-DD` - Read a specific doctor report (with `formatted_text` for direct render)
- `GET /api/reports/yt` - List YouTube downloader runs
- `GET /api/reports/yt?id=<run-id>` - Read a specific YT downloader run report
- `GET /api/reminders` - List pending reminders
- `DELETE /api/reminders?id=xxx` - Delete a reminder
- `GET /api/self-followups` - List pending / fired / cancelled self-followups across all Chooms (powers the Followups settings panel)
- `DELETE /api/self-followups?id=&choom_id=` - Cancel a pending followup

### Projects
- `GET /api/projects` - List all workspace projects with metadata
- `POST /api/projects` - Create new project folder + `.choom-project.json`
- `PATCH /api/projects` - Update project metadata (status, description, maxIterations)

### Notifications
- `POST /api/notifications` - Queue a notification for Signal delivery
- `GET /api/background-jobs` - Every Choom background job: state, the end of its log, how its wake went (home only)
- `POST /api/background-jobs` - A job's runner, once its command ended: wakes the Choom (`{taken: false}` = ask again)
- `GET /api/notifications` - List pending notifications
- `DELETE /api/notifications` - Mark notifications as delivered

### Task Triggers
- `POST /api/trigger-task` - Manually trigger a cron or heartbeat task via `bridge-config.json` (dedup-protected, bypasses quiet hours)

### Tasks
- `GET /api/tasks` - Google Tasks integration info (commands reference)

### Upload
- `POST /api/upload` - Upload an image (FormData) to workspace `uploads/` for Optic analysis

### Skills
- `GET /api/skills` - List all skills (core, custom, external) with tool counts and enabled status
- `POST /api/skills` - Create a custom skill (name, description, tools, handler code)
- `GET /api/skills/[name]` - Skill detail (metadata, tools, SKILL.md, handler source)
- `PUT /api/skills/[name]` - Update skill (custom: full edit; core: enable/disable only)
- `DELETE /api/skills/[name]` - Delete custom skill (core/external blocked)
- `POST /api/skills/[name]/test` - Execute a single tool with test arguments
- `GET /api/skills/[name]/eval` - Auto-generate eval test cases
- `POST /api/skills/[name]/eval` - Run eval suite and return pass/fail results
- `POST /api/skills/reload` - Hot-reload the skill registry
- `POST /api/skills/install` - Install external skill from GitHub URL
- `DELETE /api/skills/install` - Uninstall external skill
- `GET /api/skills/install` - List installed external skills

### Automations
- `GET /api/automations` - List all automations
- `POST /api/automations` - Create automation or trigger existing one (Run Now)
- `PUT /api/automations` - Update automation (name, schedule, steps, settings)
- `DELETE /api/automations` - Delete automation


## Getting Started

> **On macOS?** The instructions below assume Linux (systemd, `apt`,
> `/run/user`). See **[MAC-SETUP.md](MAC-SETUP.md)** for the Apple Silicon
> equivalents — launchd agents, Homebrew paths, the `~/Documents` TCC trap, and
> migrating a Signal account and memory store off a Linux host.

### Prerequisites

- Node.js 18+ (20+ recommended for Next.js 16 / Turbopack)
- Python 3.11–3.12 (Signal bridge and memory server; `pydub` needs the
  `audioop` module, which 3.13 removed from the stdlib)
- External services: LLM server, memory server, TTS, STT, Stable Diffusion Forge
- Optional: `yt-dlp` (YouTube music downloads), `pdftotext` from `poppler-utils` (PDF text extraction)

### Clone and Install

```bash
git clone https://github.com/your-username/Choom.git
cd Choom/nextjs-app
npm install
cp .env.example .env    # Edit with your endpoints
npx prisma db push      # Create/sync database
npx prisma db seed      # Seed with example Choom (optional)
```

### Environment Variables

Create `.env` in `nextjs-app/`:

```bash
LLM_ENDPOINT=http://localhost:1234/v1
MEMORY_ENDPOINT=http://localhost:8100
TTS_ENDPOINT=http://localhost:8004
STT_ENDPOINT=http://localhost:5000
IMAGE_GEN_ENDPOINT=http://localhost:7860
OPENWEATHER_API_KEY=your_key_here
BRAVE_SEARCH_API_KEY=your_key_here
```

### Run

The dev server should run as a **systemd user service** (a **launchd user
agent** on macOS — see [MAC-SETUP.md](MAC-SETUP.md#6-running-the-services))
— the Agent Console (Settings → Logs) reads the server's console output back
out of the `choom-dev` unit's journal, so a plain-terminal `npm run dev` starves
that view silently (it keeps showing the journal's old history and
"refresh" appears to do nothing; this bit us from 2026-07-28 to 08-09).

One-time setup — create `~/.config/systemd/user/choom-dev.service`:

```ini
[Unit]
Description=Choom Next dev server

[Service]
Type=exec
WorkingDirectory=/path/to/Choom/nextjs-app
Environment=PATH=/home/YOU/.local/share/pnpm/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=/home/YOU/.local/share/pnpm/bin/pnpm dev
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now choom-dev   # start now + at boot
loginctl enable-linger $USER              # user services survive logout/reboot
```

Day to day:

```bash
systemctl --user restart choom-dev   # restart after code/env changes
systemctl --user status choom-dev    # is it running?
journalctl --user -u choom-dev -f    # tail the raw console
```

(`npm run dev` in a terminal still works for quick hacking — just know
the Agent Console goes stale until the unit runs again.)

Open `http://localhost:3000`. Create your first Choom from the sidebar.

### Using Choom from another machine on the LAN (and the microphone)

`http://<server-ip>:3000` works for everything **except the microphone**.

`getUserMedia()` — the API behind the mic button — only exists in a browser's
**secure context**, and browsers grant that to `https://` and to `localhost`,
and to nothing else. A plain-http LAN address leaves `navigator.mediaDevices`
undefined, so the mic button is dead. This is not a recent "private networks are
untrusted" rule and no server header opts out of it: it has been true since
Chrome 47 and Firefox 68. An ngrok tunnel worked only because ngrok hands you an
`https://` URL.

So give the LAN its own HTTPS address. **On the machine hosting Choom**, once:

```bash
cd nextjs-app
./scripts/setup-lan-https.sh     # installs mkcert + NSS tools, issues the cert
npm run lan:https                # TLS front door on :3443
```

Then browse to `https://<hostname>.local:3443` (or `https://<server-ip>:3443`).
Prefer the `.local` mDNS name — every OS on the LAN resolves it with no DNS
setup, and it keeps working when DHCP hands out a different IP. Re-run
`setup-lan-https.sh` if the IP does change; it is baked into the certificate.

Port 3000 is deliberately left alone. `scripts/lan-https-proxy.js` terminates
TLS on 3443 and forwards to the untouched http dev server, so `choom-dev`, any
ngrok tunnel (it forwards to `http://localhost:3000`) and the server-side
self-calls in `lib/tool-execution.ts` all keep working unchanged. The
alternative, `next dev --experimental-https`, would have moved port 3000 itself
to TLS and broken all three. On macOS, `install-launchd.sh --with-lan-https`
runs the proxy as a launchd agent; on Linux, point a `systemd --user` unit at
`npm run lan:https` the same way `choom-dev` is set up.

#### Trusting the CA on the other machines

Each client needs the certificate authority installed once, or it gets a
"not secure" warning. `setup-lan-https.sh` prints the path to `rootCA.pem` when
it finishes. Copy **that** file — it is a public certificate. **Never copy
`rootCA-key.pem`**: it can mint a valid-looking certificate for *any* site, for
every machine that trusts the CA, so it stays on the server.

Installing a CA does not require the CA key, so mkcert can do the whole job on
the client from `rootCA.pem` alone — OS store *and* browser stores in one shot.
This is the recommended route on every platform:

```bash
sudo apt install mkcert libnss3-tools     # Debian/Mint/Ubuntu
                                          # dnf: mkcert nss-tools | pacman: mkcert nss
                                          # macOS: brew install mkcert nss
mkdir -p ~/choom-ca && cp /path/to/rootCA.pem ~/choom-ca/
CAROOT=~/choom-ca mkcert -install
```

Then fully quit and reopen the browser. Doing it by hand instead:

| Where | How |
| --- | --- |
| macOS | double-click, then set it to **Always Trust** in Keychain Access |
| Windows | double-click → Install Certificate → Local Machine → **Trusted Root Certification Authorities** |
| **Firefox, any OS** | Settings → Privacy & Security → Certificates → View Certificates → **Authorities** → Import, and tick *Trust this CA to identify websites*. Firefox reads the file wherever it sits — it does not need to be in a system directory |
| Chrome/Chromium on Linux | `certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n choom-lan-ca -i rootCA.pem` |
| Linux system store (curl, wget — **not** browsers) | `sudo cp rootCA.pem /usr/local/share/ca-certificates/choom-lan-ca.crt && sudo update-ca-certificates` |

Two Linux traps, both of which look like "I did it and it didn't work":

- **The system CA store does nothing for browsers.** Firefox has always kept its
  own NSS store, and Chrome/Chromium on Linux reads `~/.pki/nssdb` rather than
  `/etc/ssl`. Dropping the file into `/usr/local/share/ca-certificates/` only
  helps command-line tools. That is why `libnss3-tools` is in the install line
  above — without it, mkcert silently skips both browsers.
- `update-ca-certificates` **ignores any file not ending in `.crt`**, so a
  certificate copied in as `rootCA.pem` is skipped without an error.

Skipping the CA install and clicking through the browser's warning also works,
because the origin is still `https://`. It just means dismissing an
interstitial on every machine, every time the certificate is reissued.

Nothing about the settings trust model changes: the proxy forwards the real
client IP in `X-Forwarded-For` and the original `Host`, so a LAN device on
`:3443` still counts as a non-local device and still gets the "Change server
settings?" confirmation — see
[Cross-Device Settings & Safety](#cross-device-settings--safety).

### Signal Bridge (optional)

```bash
cd services/signal-bridge
python3 -m venv --copies venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set SIGNAL_PHONE_NUMBER / OWNER_PHONE_NUMBER
sudo systemctl start signal-bridge.service
```

`--copies` is required: a symlinked venv inside the Next.js tree breaks
`next build`. On macOS use `./servicectl.sh start signal-bridge` instead of
`systemctl`.

## NPM Scripts

| Command | Description |
|---------|-------------|
| `npm run dev` | Dev server + memory server |
| `npm run dev:app` | Dev server only |
| `npm run build` | Production build |
| `npm run start` | Run production build |
| `npm run db:push` | Sync Prisma schema |
| `npm run db:studio` | Prisma Studio UI |
| `npm run db:views` | Create SQLite views with readable timestamps |
| `npm run signal:logs` | View Signal bridge logs (systemd or launchd) |
| `npm run signal:restart` | Restart Signal bridge (systemd or launchd) |
| `npm run services:check` | Health check all services |
| `npm run lan:https:setup` | Issue the LAN certificate with mkcert (run once, and after an IP change) |
| `npm run lan:https` | HTTPS front door on :3443 — what makes the mic work off-box |
| `npm run icons:sync` | Copy the canonical `docs/` icon set into `app/` |

## Troubleshooting

### TTS not working
1. Check service: `systemctl status quite-chatter.service`
2. Check logs: `journalctl -u quite-chatter.service -n 20`
3. Test directly: `curl -X POST http://localhost:8004/v1/audio/speech -H "Content-Type: application/json" -d '{"input":"hello","voice":"sophie"}'`
4. CUDA graph errors: restart with `sudo systemctl restart quite-chatter.service`

### Settings not applying to a Choom
- Per-Choom overrides (Layer 3) take priority over everything
- Check the Choom edit panel for `llmModel` and `llmEndpoint` fields
- The chat API logs the full settings hierarchy on each request

### Signal bridge not picking up changes
- Bridge auto-refreshes Chooms every 60 seconds
- Or force: `sudo systemctl restart signal-bridge.service`

### Memory not working
- Verify server: `curl http://localhost:8100/memory/stats`
- Check `companionId` for memory isolation between Chooms

### Chat dies mid-reply with "TypeError: Error in input stream" (Firefox)

The reply stops partway, an error appears in the Activity Log, and the turn
looks lost. **Nothing is actually lost** — the server doesn't care that the
browser went away, so it finishes the agent loop and persists the reply
anyway. Stream Recovery polls it back; the chat shows an amber
"connection dropped, don't refresh" banner while it does.

**Cause: Firefox tearing down its own live connections on a network-change
signal**, not a network fault and not Choom. On a Starlink LAN the trigger is
IPv6: the router advertises the prefix with a preferred lifetime of ~99s
(`ndp -p` on macOS, `ip -6 addr` on Linux — look for addresses cycling through
`deprecated`/`temporary`), so SLAAC addresses rotate every ~100 seconds and
each rotation looks like a network change.

**Fix** — on the affected client, either:

```
about:config -> network.notify.changed -> false        # stop Firefox reacting
nmcli con mod "<conn>" ipv6.method disabled            # or stop the churn
```

Confirmed: 4 failures in 3 hours, then zero across 2h23m of active use after
setting the pref. Do one, not both, or you won't know which worked.

Things it is **not**, each ruled out with measurements — don't re-chase them:

| Suspected | Verdict |
| --- | --- |
| The LAN HTTPS proxy | Passes 65s of total silence, a 4.5MB inline burst, and 180s of continuous streaming (90/90 chunks) — past the 132.4s where a real failure hit |
| Node's default 5s agent idle timeout | Doesn't fire on an active request; hardened anyway |
| DHCP lease renewal at T1 | Plausible on timing (failures 30.1 and 31.4 min apart, 60-min lease), but a static IPv4 on the client did **not** stop it |
| A tool call (vision, memory) | Coincidence — long turns are simply the only ones open long enough to be caught |

The giveaway is in `data/logs/lan-https.log`: `close=clean-fin` means the peer
closed deliberately with everything healthy, as opposed to a socket error.

## Known Limitations

- Image delivery via Signal can be unreliable (mitigated with delay + logging)
- Signal bridge requires restart after Python code changes (no hot-reload)
- Checkpoint switching between Pony and Flux models may take up to 2 minutes while Forge reloads
- Vision analysis requires a separate vision-capable model (e.g. Qwen2.5-VL, llava, internvl) — configure in Settings > Optic
- PDF generation requires pdfkit (externalized from webpack bundle via next.config.js)
- PDF text extraction requires `pdftotext` (from `poppler-utils` package) installed on the host
- Some LLMs may describe tool usage in text rather than making function calls — a nudge mechanism with `tool_choice=required` retries automatically (disabled after tools have executed to prevent response repetition), but model-dependent
- Image generation capped at 5 per batch (per agentic loop iteration) to prevent runaway loops (heartbeat selfie spam, etc.); the counter resets each iteration so workflows can still generate more images later
- Image resizing applied before vision analysis (max dimension per vision model profile: 768-2048px); very small details may be lost
- Static page scraping (`scrape_page_images`) works with HTML only; for JavaScript-rendered content (SPAs, lazy-loaded galleries), use `scrape_page_content` which renders via headless Chromium. The Playwright browser uses ~100-200MB RAM per scrape and closes automatically after each call
- Code sandbox has no general network restrictions — Chooms can make HTTP requests and download packages. Remote SSH is separately permission-gated through `run_ssh_command`.
- External LLM providers (Anthropic, OpenAI, NVIDIA Build) require separate API keys/subscriptions
- NVIDIA Build API: large models (Qwen 3.5 397B, GLM-5, Kimi K2.5) may be overloaded or have high latency; some model IDs are periodically retired/renamed. Confirmed working: Nemotron Ultra 253B, Mistral Large 3 675B, DeepSeek V3.2, Llama 3.3 70B, Llama 405B
- Some LLM APIs (Mistral, others) reject assistant messages with empty content and no tool_calls — LLMClient automatically sanitizes these out before sending
- Google integration (Calendar, Sheets, Docs, Drive, Gmail, Contacts, YouTube) requires OAuth2 re-auth when token expires or scopes change
- Gmail `send_email` sends immediately and cannot be undone — prefer `draft_email` unless the user explicitly says "send"
- Contacts search uses the People API which may not index all contacts immediately after creation
- YouTube music downloads require `yt-dlp` binary and `mutagen` Python package installed on the host
- YouTube channels with age-restricted or region-locked content may fail to download
- Home Assistant integration uses REST polling, not WebSocket subscriptions — real-time events (sub-second) between polls are missed. Keep HA's native automations for safety-critical triggers (smoke, leak, gas)
- Home Assistant entity IDs are often non-obvious — the Choom must discover IDs via `ha_list_entities` before calling `ha_get_state`
- Custom skill handlers are transpiled via esbuild — complex TypeScript features (decorators, namespaces) may not transpile correctly
- External skill safety scan is pattern-based — sophisticated obfuscation techniques may bypass detection
- Planner mode requires the LLM to generate structured JSON plans — smaller or less capable models may produce invalid plans and fall through to simple mode
- Automation template variables (`{{prev.result.field}}`) only work when previous step returns JSON with the referenced field

## External Services

| Service | Purpose | Default Port |
|---------|---------|--------------|
| LM Studio (or any OpenAI-compatible) | LLM Inference | 1234 |
| Memory Server (ChromaDB + SQLite) | Semantic Memory | 8100 |
| Fatterbox (quite_chatter) / Chatterbox | Text-to-Speech | 8004 |
| Whisper (faster-whisper-server) | Speech-to-Text | 5000 |
| Stable Diffusion Forge (neo) | Image Generation | 7860 |
| SearXNG (optional) | Web Search (self-hosted, unlimited fallback) | 8888 |
| Home Assistant (optional) | Smart Home Control & Sensors | 8123 |

## License

MIT
