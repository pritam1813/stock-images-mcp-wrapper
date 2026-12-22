# Stock Images Remote MCP Server (Unsplash + Pexels)

Stateless Streamable HTTP MCP server ready for Google Cloud Run.

## Tools
- `search_unsplash(query, per_page=10, page=1, orientation=None)`
- `search_pexels(query, per_page=10, page=1, orientation=None)`
- `search_stock_images(query, per_page=5, orientation=None)` — queries both in parallel

## Environment Variables
| Variable | Required | Description |
| --- | --- | --- |
| `UNSPLASH_ACCESS_KEY` | For Unsplash | Unsplash API Access Key |
| `PEXELS_API_KEY` | For Pexels | Pexels API Key |
| `MCP_API_KEY` | Optional | If set, requires `Authorization: Bearer <MCP_API_KEY>` on `/mcp` |
| `PORT` | Auto (Cloud Run) | Defaults to `8080` |

## Deploy from Google Cloud Console
1. Push this folder to a GitHub repository.
2. Open **Cloud Run** → **Deploy container** → **Repository (Continuously deploy from a repository)**.
3. Connect your repo and set **Build Type** to **Dockerfile** (auto-detected).
4. Under **Authentication**, choose either:
   - **Allow public access** + set `MCP_API_KEY` for Bearer auth, or
   - **Require authentication** (IAM).
5. Under **Container(s) → Variables & Secrets**, add `UNSPLASH_ACCESS_KEY`, `PEXELS_API_KEY`, and optionally `MCP_API_KEY`.
6. Click **Create**.

## Connect an MCP Client
- **Endpoint URL:** `https://<your-cloud-run-url>/mcp`
- **Transport:** Streamable HTTP
- **Header (if `MCP_API_KEY` is set):** `Authorization: Bearer <MCP_API_KEY>`
- **Health check:** `GET https://<your-cloud-run-url>/health` → `{"ok":true}`
