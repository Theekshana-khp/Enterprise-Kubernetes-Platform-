# ORBIT – Enterprise Cloud-Native Kubernetes Platform

ORBIT is an enterprise cloud platform foundation. Milestone 1 provides a working React frontend, FastAPI backend, PostgreSQL persistence, JWT authentication, protected dashboard APIs, and Docker Compose setup.

## Milestone 1 scope

Included:
- React/Vite/TypeScript/Tailwind dashboard
- FastAPI, SQLAlchemy, Alembic, Pydantic
- PostgreSQL
- Registration, login, logout, and JWT-protected endpoints
- Real project and deployment dashboard counts
- Authenticated project listing
- Docker Compose for local development

Not included in this milestone:
- Docker image building for user projects
- AWS EKS provisioning or management
- Argo CD management

## Application URLs

- Frontend: http://localhost:5173
- Backend: http://localhost:8000 (API requests from the frontend are proxied through the frontend origin)
- Swagger: http://localhost:8000/docs
- Health: http://localhost:8000/api/health
- PostgreSQL: localhost:5432

## Docker Compose

Copy the environment template:

```bash
cp .env.example .env
```

Start the complete stack:

```bash
docker compose up --build
```

Stop it:

```bash
docker compose down
```

Remove the PostgreSQL volume:

```bash
docker compose down -v
```

Alembic migrations run automatically before the backend starts.

## Local development

### Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd backend
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

When running outside Docker, use a local PostgreSQL URL in `.env`, for example:

```text
DATABASE_URL=postgresql://orbit_user:orbit_password@localhost:5432/orbit_db
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env
npm run dev -- --host 0.0.0.0
```

## Backend tests

```bash
source .venv/bin/activate
cd backend
pytest -q
```

The test suite uses an isolated in-memory SQLite database.

## Main structure

```text
backend/
  app/
    api/
    core/
    database/
    models/
    schemas/
    services/
  alembic/
  tests/
frontend/
  src/
    components/
    context/
    layouts/
    pages/
    services/
    types/
docker-compose.yml
.env.example
```

## Authentication flow

1. Register through `POST /api/auth/register`.
2. Log in through `POST /api/auth/login` with email and password.
3. The backend returns a signed JWT.
4. The frontend stores the token locally and uses it for API requests.
5. Protected endpoints validate the token and load the current user.

## GitHub App integration

GitHub integration is disabled until the backend is configured. Create a GitHub App with read-only repository metadata and contents permissions, then set these backend variables:

```text
GITHUB_APP_ID=123456
GITHUB_CLIENT_ID=...
GITHUB_CLIENT_SECRET=...
GITHUB_PRIVATE_KEY_PATH=/run/secrets/orbit-github-app-private-key.pem
GITHUB_CALLBACK_URL=http://localhost:8000/api/github/callback
```

Set the GitHub App callback URL to the same `GITHUB_CALLBACK_URL`, install the App on the desired account or organization, and make the private key available only to the backend. With Docker Compose, mount the key into the backend container at `/run/secrets/orbit-github-app-private-key.pem` using a local Compose override; do not commit it.

For Compose, put the GitHub App values in the ignored root `.env`, place the key at `backend/secrets/orbit-github-app-private-key.pem`, copy `docker-compose.github.yml.example` to the ignored `docker-compose.github.yml`, then start with `docker compose -f docker-compose.yml -f docker-compose.github.yml up --build`.

The repository flow is available at `/repositories` and uses these endpoints:

- `GET /api/github/connect` — create a short-lived OAuth state and authorization URL.
- `GET /api/github/callback` — validate state, exchange the code, verify the user installation, and store encrypted credentials.
- `GET /api/github/status` — return connection state without secrets.
- `GET /api/github/repositories` — list all repositories accessible to the verified installation.
- `GET /api/github/repositories/{owner}/{repo}/branches` — list branches and commit SHAs.
- `POST /api/github/repositories/connect` — persist a verified repository, branch, and optional ORBIT project association.
- `DELETE /api/github/disconnect` — revoke the ORBIT-side connection and remove saved repository links.

Repository analysis is available for connected repositories at `/repositories/{repositoryId}`. Analysis uses the selected branch and keeps a history of runs:

- `POST /api/repositories/{repositoryId}/analyze` — start an asynchronous analysis.
- `GET /api/repositories/{repositoryId}/analysis` — return the latest analysis and detected services.
- `GET /api/repositories/{repositoryId}/analyses` — return analysis history.
- `GET /api/repositories/{repositoryId}/services` — return services from the latest completed analysis.
- `GET /api/repositories/{repositoryId}/branches` — return cached/synchronized branch records.
- `PATCH /api/repositories/{repositoryId}/branch` — select a branch for future analysis.
- `GET /api/repositories/{repositoryId}/details` — return repository metadata and latest analysis.

The analyzer uses bounded Git Trees and Contents API requests (at most 10,000 tree entries and 80 small configuration files per run). It detects languages from manifests and source extensions, frameworks from declared dependencies, and stores evidence with each detected service. Analysis runs in the backend process using FastAPI background tasks; a production deployment should move the worker to a durable queue when one is introduced.

## Dockerfile management

Open a connected repository's details and choose **Manage Dockerfiles**. ORBIT scans the selected GitHub branch, stores existing Dockerfile snapshots, and keeps generated or edited drafts as separate database versions. Generated and edited versions are never committed to GitHub automatically.

The API supports scanning, retrieval, generation, editing, static validation, approval, selection, version history, and retrieval of build eligible selections under `/api/repositories/{repository_id}/dockerfiles`. Only approved, validated and selected versions are returned by `/selected`. Dockerfile validation is static and does not execute repository code or claim that a Docker build will succeed.

Typical authenticated requests:

```text
POST /api/repositories/123/dockerfiles/scan
GET  /api/repositories/123/dockerfiles
POST /api/repositories/123/dockerfiles/generate  {"service_id": 7}
POST /api/repositories/123/dockerfiles/45/validate
POST /api/repositories/123/dockerfiles/45/approve  {"acknowledge_warnings": true}
POST /api/repositories/123/dockerfiles/45/select   {"acknowledge_warnings": true}
GET  /api/repositories/123/dockerfiles/selected
GET  /api/repositories/123/dockerfiles/45/versions
```

Rule based templates use completed repository analysis plus manifests and entry point files for Python, Node.js/React, Go, and Java/Maven or Gradle applications. If a production startup command cannot be inferred safely, generation asks for one. This checkout has no AI provider integration configured, so **Improve existing** returns a clear unavailable response while preserving the original Dockerfile. Configure an AI provider integration before enabling AI assisted improvements.

The Dockerfile Management schema is applied automatically by Alembic when the backend starts. For manual migration, run `cd backend && alembic upgrade head`.

Apply the database migration with `alembic upgrade head`; Docker Compose applies it automatically on backend startup.

## Data and cluster status

Dashboard project and deployment counts are calculated from PostgreSQL. If no deployment records exist, deployment activity is shown as an empty state and the recent activity API clearly identifies demo activity where appropriate. Kubernetes cluster status is always `NOT_CONNECTED` in Milestone 1.
