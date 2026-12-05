# Idea Validator UI

Run the gateway on port 8000 using [the frontend handoff](../../docs/frontend-handoff.md).
Sign-up, sign-in, profile editing and manual validation work with SQLite without a hosted model.
Discover and agent-led validation require a configured model and a seeded knowledge base.

From this directory, with Node.js 22.12 or newer and npm:

```sh
npm ci
npm run dev
npm test
npm run build
```

Open http://localhost:5173. Vite proxies `/api` to the gateway during development.
The browser reads `window.API_BASE_URL` from `/config.js` on every page load.
A run URL can be opened again after reloading or signing in with the same account.
The UI links public evidence in the shipped knowledge-base snapshot to its original source. Citations missing from the snapshot remain visible as IDs.

Build the container from the repository root:

```sh
docker build -f services/ui/Dockerfile -t idea-validator-ui .
docker run --rm -p 127.0.0.1:8080:8080 -e API_BASE_URL=http://localhost:8000 idea-validator-ui
```

In Kubernetes, the Ingress routes `/` to the UI and `/api` to the gateway.
The deployment defaults to `API_BASE_URL=/api`. The container serves separate health and readiness endpoints.

The root Compose file also serves the UI at http://127.0.0.1:5174. Start it with `docker compose up --build ui` and apply the gateway migrations using the repository quick start.
