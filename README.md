# PratGPT

A personal AI assistant controlled via Telegram. Researches people, drafts outreach, tracks PhD applications, and manages workflows -- all from a chat interface.

## Architecture

```
pratgpt/
  main.py                  Orchestrator + Telegram handler
  router.py                LLM intent classifier (Haiku)
  profile.py               User profile context for AI drafts
  db.py                    SQLite interface, all table creation
  config.py                Env vars, permitted users
  events.py                Inter-minion event bus (SQLite-backed)
  scheduler.py             Background job scheduler

  minions/
    base.py                Abstract BaseMinion interface
    outreach.py            Research + draft emails/LinkedIn messages
    phd_tracker.py         Application deadlines, checklists, status
    content.py             Social media content (skeleton)
    budget.py              Spending tracker (skeleton)

  services/
    anthropic_client.py    Shared async Anthropic client
    gmail.py               Gmail OAuth2 send + poll (stub)
    linkedin.py            LinkedIn automation (stub)
```

## How It Works

```
Message received
  -> Sender in PERMITTED_USERS? No -> silent ignore
  -> User onboarded? No -> onboarding flow
  -> Command? -> route to minion
  -> Free text? -> router classifies intent -> minion handles it
  -> Response sent to Telegram
  -> Events fired to event bus
```

Every draft requires explicit approval before anything is sent. Reply `send` to approve, `edit: <instructions>` to revise, or `cancel` to discard.

## Commands

### Outreach
| Command | Description |
|---------|-------------|
| `/phd <name>` | Research professor, draft PhD outreach email |
| `/phd <name>, <university>` | Same, with university hint |
| `/job <name>, <company>` | Research person + company, draft job email |
| `/person <name>` | General outreach (email or LinkedIn) |
| `/tracker` | View outreach log |
| `/pending` | Unanswered outreach only |
| `/stats` | Summary counts |

### PhD Tracker
| Command | Description |
|---------|-------------|
| `/addapp <uni>, <type>, <deadline>` | Add an application (e.g. `/addapp NTU, PhD, 2026-12-15`) |
| `/removeapp <uni>` | Remove an application |
| `/deadlines` | View upcoming deadlines sorted by date |
| `/checklist [uni]` | Full checklist (all apps, or one) |
| `/update <uni> <field> [value]` | Update a field (e.g. `/update NTU sop_done`) |
| `/appstatus` | Application status overview |

### Gmail
| Command | Description |
|---------|-------------|
| `/gmailauth` | One-time Gmail OAuth2 authorization |
| `/testemail <email>` | Send pending draft to yourself as a test (no logging) |

After a draft is generated, you can also reply `send <email>` to send via Gmail and log, or just `send` to log only.

Inbox is polled every 20 minutes. When a reply is detected, the outreach status is updated and you get a Telegram notification.

### System
| Command | Description |
|---------|-------------|
| `/start` | Welcome / onboarding |
| `/help` | Show all commands |
| `/ping` | Health check |
| `/setprofile` | View or update your profile |
| `/cancel` | Cancel pending action |

## Event Bus

Minions communicate through a SQLite-backed event bus. Events fire automatically and trigger cross-minion updates.

| Event | Fired By | Handled By | Action |
|-------|----------|------------|--------|
| `professor_emailed` | Outreach | PhD Tracker | Sets `professor_contacted = true` |
| `professor_replied` | Outreach | PhD Tracker | Sets `professor_responded = true`, sends Telegram alert |
| `deadline_approaching` | PhD Tracker | Outreach | Prompts to draft email if no professor contacted |
| `60_days_out` | PhD Tracker | Content | Biases drafts toward research-heavy content |

## Setup

### 1. Environment Variables

```bash
cp .env.example .env
```

| Variable | Source |
|----------|--------|
| `TELEGRAM_BOT_TOKEN` | [@BotFather](https://t.me/BotFather) on Telegram |
| `ANTHROPIC_API_KEY` | [console.anthropic.com/settings/keys](https://console.anthropic.com/settings/keys) |
| `PERMITTED_USERS` | Comma-separated Telegram usernames (default: `PrathamHegde16`) |
| `GMAIL_CLIENT_ID` | Google Cloud Console OAuth2 credentials |
| `GMAIL_CLIENT_SECRET` | Google Cloud Console OAuth2 credentials |

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Run

```bash
python -m pratgpt.main
```

The bot starts in polling mode (no public URL needed). SQLite DB is created automatically at `pratgpt.db`.

### 4. Inspect the Database

```bash
sqlite3 pratgpt.db -header -column "SELECT * FROM outreach;"
sqlite3 pratgpt.db -header -column "SELECT * FROM phd_apps;"
sqlite3 pratgpt.db -header -column "SELECT * FROM events;"
```

## Deployment

Configured for Railway out of the box.

```
Procfile       -> worker: python -m pratgpt.main
railway.toml   -> nixpacks build, restart on failure
```

Set the same env vars in the Railway dashboard. No web server needed -- the bot uses Telegram polling.

## Stack

- **Python** + `python-telegram-bot`
- **Anthropic API** (Sonnet for research/drafting, Haiku for intent routing)
- **SQLite** (WAL mode, concurrent-read safe)
- **Railway** for deployment

## Security

- Bot silently ignores messages from users not in `PERMITTED_USERS`
- Anthropic API key is read from environment, never hardcoded
- All pending actions expire after 30 minutes
- Nothing is sent without explicit user approval
