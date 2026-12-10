# AI-Powered Open-Source Contribution Tracker

Track and score contributions to **NSOC** and **WOCS** open-source programs.
Features GitHub OAuth login, AI-powered issue analysis, automatic PR tracking,
and a program-year–specific scoring engine.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)  
2. [Prerequisites](#prerequisites)  
3. [Local Setup (Docker)](#local-setup-docker)  
4. [Local Setup (Manual)](#local-setup-manual)  
5. [GitHub OAuth Setup](#github-oauth-setup)  
6. [GitHub Webhook Setup](#github-webhook-setup)  
7. [Admin: Configuring Programs](#admin-configuring-programs)  
8. [Scoring Rules Reference](#scoring-rules-reference)  
9. [API Reference](#api-reference)  
10. [Running Tests](#running-tests)  
11. [Production Deployment](#production-deployment)  

---

## Architecture Overview

```
Next.js Frontend ←→ FastAPI Backend ←→ PostgreSQL
                              ↓
                         Celery Workers (3 queues)
                              ↓
                     Redis (broker + dedup cache)
```

**Queues:**
- `webhooks` — processes GitHub webhook events, awards points
- `analysis` — runs AI issue analysis via OpenAI
- `sync` — periodic GitHub data refresh

**Security:**
- GitHub tokens encrypted with Fernet at rest
- Webhook HMAC-SHA256 signature validated before any processing
- Webhook delivery IDs deduplicated in Redis (24 h TTL) + PostgreSQL unique constraint
- JWT tokens in Authorization header; never in cookies
- Points from maintainer labels only; AI estimates are advisory

---

## Prerequisites

- Docker + Docker Compose (recommended)
- **OR** Python 3.12+, Node.js 20+, PostgreSQL 15+, Redis 7+
- A GitHub account to create an OAuth App
- OpenAI API key

---

## Local Setup (Docker)

```bash
# 1. Clone
git clone <repo-url>
cd OpenGit

# 2. Configure secrets
cp .env.example .env
# Edit .env — fill in all required values (see below)

# 3. Start all services
docker compose up -d

# 4. Verify
curl http://localhost:8000/health        # {"status":"ok"}
open http://localhost:3000               # Frontend
```

The API server automatically runs Alembic migrations and seeds the database on startup.

### Required .env values

| Variable | How to get it |
|---|---|
| `SECRET_KEY` | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `ENCRYPTION_KEY` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `GITHUB_CLIENT_ID` | From your GitHub OAuth App |
| `GITHUB_CLIENT_SECRET` | From your GitHub OAuth App |
| `GITHUB_WEBHOOK_SECRET` | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `GEMINI_API_KEY` | From https://aistudio.google.com/apikey |
| `GEMINI_MODEL` | Defaults to `gemini-3.8-flash` |

---

## Local Setup (Manual)

### Backend

```bash
cd backend

# Create virtual environment
python -m venv venv && source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp ../.env.example .env
# Edit .env

# Start PostgreSQL and Redis (or use Docker for just those)
docker compose up -d postgres redis

# Run migrations
alembic upgrade head

# Seed database (creates NSOC and WOCS program rows)
python -m app.db.seed

# Start API
uvicorn app.main:app --reload

# Start Celery workers (each in a separate terminal)
celery -A app.tasks.celery_app worker -Q webhooks -c 2 -l info
celery -A app.tasks.celery_app worker -Q analysis -c 2 -l info
celery -A app.tasks.celery_app worker -Q sync -c 1 -l info
```

### Frontend

```bash
cd frontend
npm install

# Create environment file
echo "NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1" > .env.local

npm run dev
# → http://localhost:3000
```

---

## GitHub OAuth Setup

1. Go to https://github.com/settings/developers → **OAuth Apps** → **New OAuth App**
2. Fill in:
   - **Application name:** Contribution Tracker (local)
   - **Homepage URL:** `http://localhost:3000`
   - **Authorization callback URL:** `http://localhost:8000/api/v1/auth/github/callback`
3. Click **Register application**
4. Copy **Client ID** and generate a **Client Secret**
5. Add both to your `.env` file:
   ```
   GITHUB_CLIENT_ID=your_client_id
   GITHUB_CLIENT_SECRET=your_client_secret
   ```

For production, use your actual domain in the callback URL.

---

## GitHub Webhook Setup

Webhooks are **automatically registered** when you add a repository via the admin API.

The backend registers webhooks pointing to: `{BACKEND_URL}/webhooks/github`

For local development, your server must be publicly reachable. Use a tunnel:

```bash
# Option A: ngrok
ngrok http 8000
# Copy the https URL to BACKEND_URL in .env, then restart the API

# Option B: cloudflared
cloudflare tunnel --url http://localhost:8000
```

Events subscribed per repository: `issues`, `issue_comment`, `pull_request`, `label`

---

## Admin: Configuring Programs

After seeding, program rows exist for NSOC and WOCS. You must configure program years, scoring rules, and repositories before contributions can be tracked.

### Step 1: Get program IDs

```bash
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/programs
```

### Step 2: Create a program year

```bash
curl -X POST \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"year": 2024, "label": "2024", "is_active": true}' \
  http://localhost:8000/api/v1/programs/{program_id}/years
```

### Step 3: Add scoring rules

Replace `{program_id}` and `{year_id}` with actual UUIDs:

```bash
# NSOC example
for rule in '{"difficulty_level":"level 1","points":3}' \
            '{"difficulty_level":"level 2","points":5}' \
            '{"difficulty_level":"level 3","points":10}'; do
  curl -X POST \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H "Content-Type: application/json" \
    -d "$rule" \
    http://localhost:8000/api/v1/programs/{program_id}/years/{year_id}/rules
done

# WOCS example  
for rule in '{"difficulty_level":"level 1","points":2}' \
            '{"difficulty_level":"level 2","points":5}' \
            '{"difficulty_level":"level 3","points":11}'; do
  curl -X POST \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H "Content-Type: application/json" \
    -d "$rule" \
    http://localhost:8000/api/v1/programs/{program_id}/years/{year_id}/rules
done
```

### Step 4: Add repositories

```bash
curl -X POST \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"program_year_id": "{year_id}", "owner": "your-org", "name": "repo-name"}' \
  http://localhost:8000/api/v1/repositories
```

This registers a GitHub webhook automatically and kicks off an initial issue sync.

---

## Scoring Rules Reference

| Program | Level | Points |
|---------|-------|--------|
| NSOC | Level 1 | 3 |
| NSOC | Level 2 | 5 |
| NSOC | Level 3 | 10 |
| WOCS | Level 1 | 2 |
| WOCS | Level 2 | 5 |
| WOCS | Level 3 | 11 |

**Rules:**
- Points are awarded only when a PR is merged.
- One award per issue, ever (enforced by DB unique constraint).
- Difficulty comes from maintainer-applied GitHub labels only.
- Labels are matched case-insensitively with whitespace trimmed.
- If multiple conflicting difficulty labels exist, the issue is flagged for manual review.
- AI difficulty estimates never trigger point awards.
- Historical awards are immutable: rule changes do not retroactively change them.
- NSOC and WOCS points are always separate.

---

## API Reference

```
GET  /health                                      System health check

POST /api/v1/auth/github/login                    Begin GitHub OAuth
GET  /api/v1/auth/github/callback                 OAuth callback (GitHub redirects here)
GET  /api/v1/auth/me                              Current user profile
POST /api/v1/auth/logout                          Logout

GET  /api/v1/programs                             List programs
GET  /api/v1/programs/{id}/years                  List program years
POST /api/v1/programs/{id}/years                  Create program year (admin)
GET  /api/v1/programs/{id}/years/{yid}/rules      List scoring rules
POST /api/v1/programs/{id}/years/{yid}/rules      Create scoring rule (admin)

GET  /api/v1/repositories                         List repositories
POST /api/v1/repositories                         Add repository (admin)
DELETE /api/v1/repositories/{id}                  Remove repository (admin)

GET  /api/v1/issues                               List issues (filterable)
GET  /api/v1/issues/{id}                          Get issue detail
POST /api/v1/issues/{id}/analyze                  Enqueue AI analysis
GET  /api/v1/issues/{id}/analysis                 Get analysis result
POST /api/v1/issues/{id}/assignment-draft         Generate assignment draft
POST /api/v1/issues/{id}/post-assignment-request/{draft_id}  Post to GitHub

GET  /api/v1/contributions/me                     Contribution overview
GET  /api/v1/contributions/me/assignments         My assigned issues
GET  /api/v1/contributions/me/pull-requests       My pull requests
GET  /api/v1/contributions/me/points              My points by program/year
GET  /api/v1/contributions/me/awards              My point award records

GET  /api/v1/leaderboard/{program_slug}/{year}    Leaderboard for program/year

POST /webhooks/github                             GitHub webhook receiver
```

---

## Running Tests

```bash
cd backend

# Install test dependencies (included in requirements.txt)
pip install -r requirements.txt

# Run the full test suite
pytest -v

# Run with coverage report
pytest --cov=app --cov-report=term-missing

# Run only scoring tests
pytest tests/test_scoring.py -v
```

The test suite uses SQLite in-memory, so no live database is needed.

---

## Production Deployment

1. Use real PostgreSQL and Redis instances (AWS RDS + ElastiCache, or self-hosted).
2. Set `APP_ENV=production` in environment.
3. Use a proper reverse proxy (nginx/caddy) in front of the API.
4. Set `BACKEND_URL` to your public domain — GitHub needs this for webhooks and OAuth.
5. Create a production GitHub OAuth App with the production callback URL.
6. Run migrations explicitly before deploying new versions: `alembic upgrade head`
7. Scale Celery workers independently by queue based on load.
8. Enable PostgreSQL SSL (`sslmode=require` in `DATABASE_URL`).
9. Store secrets in a vault (AWS Secrets Manager, Vault, etc.).

---

## Notes on NSOC and WOCS

Official URLs, repository lists, and program rules for NSOC and WOCS are **not hardcoded** in this application. The seed script creates the program database rows, but all repository mappings, program year configuration, and scoring rules must be configured by an administrator before the system can track contributions.

This is intentional: official program details change, and the application should reflect accurate current information rather than potentially stale hardcoded data.
