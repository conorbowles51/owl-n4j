# Loupe Read-Only MCP Server (`/api/mcp`)

Exposes Loupe's investigative case data — Neo4j graph, timeline, geocoded map, discovery documents, embeddings/semantic search, transcripts, reconciled financial ledgers, Cellebrite phone extractions, Pattern of Life, dossiers, and casework — over **stateless Streamable HTTP** so any external MCP client (Antigravity, Claude Code, Claude Desktop, Cursor) can investigate authorized cases directly.

## Transport & Deployment

- **Endpoint:** `POST /api/mcp` (both `/api/mcp` and `/api/mcp/` accepted with zero redirects).
- **Transport:** Stateless Streamable HTTP (`stateless_http=True`, `json_response=True`) — safe across multi-worker Uvicorn (`--workers 2` on Google Cloud Linux) and behind Loupe's existing nginx `/api` proxy (`deploy/nginx-loupe-frontend.conf`).
- **Authentication:** `Authorization: Bearer <token>` accepting either:
  - A revocable **Personal Access Token** (`loupe_pat_...`, created via `POST /api/auth/tokens`), or
  - A standard Loupe sign-in **JWT** (`POST /api/auth/login`).
- **Authorization:** Every request resolves an active Loupe `User`, enforces admin two-step enrolment, and checks `check_case_access(db, case_id, user, ("case", "view"))` before touching any datastore.
- **Strictly Read-Only:** PostgreSQL queries run in `REPEATABLE READ` + `SET TRANSACTION READ ONLY` transactions; Neo4j queries use `READ_ACCESS` and fail-closed `cypher_safety.py`.

## Local Testing on Windows (Against Local Docker)

1. Start your local Docker services (Postgres, Neo4j, ChromaDB) and apply the Alembic migration:
   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -m alembic upgrade head
   ```
2. Start the lightweight local MCP HTTP runner (avoids Linux-only `fcntl` background sweeps in `main.py` while serving the exact same `/api/mcp` + `/api/auth/*` routes):
   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -m uvicorn services.mcp.dev_app:app --host 127.0.0.1 --port 8004
   ```
3. Sign in and mint a Personal Access Token (or use the JWT directly):
   ```powershell
   $login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8004/api/auth/login -ContentType application/json -Body '{"username":"you@example.com","password":"..."}'
   $pat = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8004/api/auth/tokens -Headers @{ Authorization = "Bearer $($login.access_token)" } -ContentType application/json -Body '{"name":"Antigravity local","expires_in_days":90}'
   $pat.token
   ```
4. Connect your MCP client (Antigravity / Claude Code / Cursor / MCP Inspector):
   ```json
   {
     "mcpServers": {
       "loupe": {
         "url": "http://127.0.0.1:8004/api/mcp",
         "headers": {
           "Authorization": "Bearer loupe_pat_REPLACE_ME"
         }
       }
     }
   }
   ```

## Production on Linux Google Cloud

On production, `/api/mcp` is automatically mounted inside `backend/main.py` and proxied by nginx's existing `location /api` block. Point any client at:

```json
{
  "mcpServers": {
    "loupe": {
      "url": "https://<your-loupe-host>/api/mcp",
      "headers": {
        "Authorization": "Bearer loupe_pat_REPLACE_ME"
      }
    }
  }
}
```
