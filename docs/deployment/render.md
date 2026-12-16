# Deploying Zyvera OS on Render

Zyvera OS includes a root Blueprint file (`render.yaml`), an idempotent database bootstrap module (`apps/api/app/db/bootstrap.py`), and a Linux startup script (`apps/api/start-render.sh`) configured for Render.

## Files Included

- `render.yaml` — provisions `zyvera-db` (PostgreSQL), `zyvera-api` (FastAPI), and `zyvera-web` (Next.js)
- `apps/api/start-render.sh` — runs `alembic upgrade head`, `python -m app.db.bootstrap`, and starts `uvicorn`
- `apps/api/app/db/bootstrap.py` — initializes LangGraph `checkpoints` / `checkpoint_writes` tables on fresh PostgreSQL instances
- `apps/api/app/core/config.py` — normalizes Render's `postgres://` connection string into `postgresql+psycopg://` and derives `DATABASE_SYNC_URL` automatically

## Step-by-Step Deployment

### 1. Push the Repository to GitHub
Commit and push `render.yaml` and the updated backend files to your GitHub repository.

### 2. Generate Your Fernet Encryption Key Locally
Run this once locally and save the generated key safely (do **not** commit it):

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 3. Deploy via Render Blueprint
1. Open the Render Dashboard → **New +** → **Blueprint**.
2. Connect your `zyvera-os` GitHub repository (`render.yaml` is detected automatically).
3. When prompted for `sync: false` environment variables on `zyvera-api`:
   - `MASTER_ENCRYPTION_KEY`: paste the Fernet key generated in Step 2.
   - `CORS_ORIGINS`: temporarily enter `https://zyvera-web.onrender.com` (then update it to the exact `zyvera-web` `.onrender.com` URL once created if Render adds a random suffix).
4. Click **Apply** and wait for `zyvera-db`, `zyvera-api`, and `zyvera-web` to go live.

### 4. Register Your First Account & Grant `SUPER_ADMIN`
1. Open your deployed `zyvera-web` URL → **`/register`** and create your organization + owner user.
2. Open **Render Dashboard → `zyvera-api` → Shell** and run:

```bash
python -c "
from sqlalchemy import create_engine, text
from app.core.config import get_settings
e = create_engine(get_settings().database_sync_url)
with e.begin() as c:
    c.execute(text(\"SET LOCAL app.rls_bypass = 'on'\"))
    c.execute(text(\"UPDATE users SET platform_role = 'SUPER_ADMIN' WHERE email = :e\"), {'e': 'YOUR_EMAIL_HERE'})
"
```

3. Refresh the web app, open **`/dashboard/settings` → AI Provider Gateway**, and configure your real AI provider credentials (remember `MockProvider` is automatically blocked when `APP_ENV=production`).

## Free Tier Limitations on Render
- **Web service spin-down:** Free services sleep after 15 minutes of inactivity (~50s cold start on the next request).
- **Ephemeral disk (`/tmp/zyvera-sandboxes`):** Local task workspaces are wiped on restart/redeploy; configure a GitHub PAT in each project's repository panel so changes can be pushed as PRs right after orchestration finishes.
- **Free PostgreSQL expiration:** Free Render PostgreSQL databases expire after **30 days** (with a 14-day grace period before deletion). Upgrade the database plan before real client use.
