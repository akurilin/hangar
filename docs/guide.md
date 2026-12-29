# Hangar setup and usage

## Run

Install [uv](https://docs.astral.sh/uv/) and run these commands from this checkout.

```sh
uv sync
uv tool install --editable .
hangar install
hangar open
```

Install starts the dashboard and registers it for future logins. Repeat it after a dashboard update. To choose another port, use the same `--port` argument for `install` and `open`. For foreground development, use `uv run hangar serve` instead of installing. Run a single dashboard for your library.

## CLI

Once installed with `uv tool install --editable .`, `hangar` is available globally on `PATH`:

- `hangar list` (`hangar ls`) — show Library apps, status, port, and URL (`--all` includes Discover projects; `--json` outputs JSON).
- `hangar start [target]` / `hangar stop [target]` / `hangar restart [target]` — control an app by name, folder, path, or ID (defaults to the current directory).
- `hangar logs [target]` — print the app's recent launch log.
- `hangar enroll [directory]` — enroll the manifest in `directory` (defaults to `.`).
- `hangar open [target]` — open the dashboard, or the named app. If both instances exist, the local one takes precedence. Use `hangar open --production my-app` for the deployment.

## Use the grid

- **Library** includes enrolled projects, detected local web servers and declared production deployments. Use **/** to search by name, folder, port, host, provider or environment.
- **Click a thumbnail** to open a running app, or start an offline app and navigate there when ready. **Start** keeps the grid open. A grayed-out thumbnail is the last cached screenshot.
- **Stop** works even if you started the app in a terminal. Hangar unloads its own job or asks the verified server processes to exit gracefully. A separate process manager may restart them. Enroll an app to start it again from the grid.
- **Start at login** controls the next login. It has no effect on the current process, and Stop leaves the preference unchanged. Avoid enabling two login jobs for the same server.
- **•••** opens the app details, command, log tail and removal control. Removal forgets enrollment and removes the app's login job. The project and manifest stay in place.
- **Discover** is a read-only list of possible web projects in `~/code`. A visible tab checks the catalog and local servers every five seconds, more frequently during startup. Hidden tabs pause and catch up when visible. Scanning never executes a project.

## Show a production deployment

Create `hangar.toml` in a project directly under `~/code`. If the project already has a manifest, add just the `[production]` section.

```toml
[app]
name = "Field Notes"
icon = "public/favicon.svg"

[production]
url = "https://notes.example.com/journal"
provider = "Render"
# image = "docs/journal.webp"
```

The next refresh adds a **Production** card to Library. Use an HTTPS URL you can open in your browser. Keep credentials and tokens out of the URL. The optional provider label can be anything, including `DigitalOcean`. Private deployments still require your usual network access and sign-in.

Hangar reads the declaration on each scan. It only visits the URL when you open it, so the card shows where the app is deployed without reporting uptime. To remove the card, delete the section or delete the manifest if it only described production.

No enrollment is needed. If you also run a local server, Hangar shows it separately with a **Local** label. Add and enroll a `[server]` section to start it from Hangar. Stopping or removing the local instance leaves the deployment link in place.

### Choose card artwork

Set `icon` under `[app]` to use your logo on the production card and on local cards without a cached screenshot. For a full-width production preview, set `image` under `[production]` to a screenshot or illustration. A wide image around 1.8 times as wide as it is tall fits the card.

Both fields are optional. Use SVG, PNG, JPEG or WebP files inside the project, with paths relative to `hangar.toml`. Hangar picks up changes on refresh. If the production image is missing, Hangar uses the icon, then initials.

## Enroll an app with a coding agent

Ask your coding agent to enroll the project in Hangar. The agent should check the launch script and available port, create or review `hangar.toml` in the project, then run the following command with the project directory as its argument.

```sh
uv run --project ~/code/hangar hangar enroll ~/code/my-app
```

The CLI submits the existing manifest to the running dashboard. It also works for nested projects. A new card appears automatically with Start at login off. If the approved arguments or port change, stop the app and repeat enrollment after reviewing the changes. A name change alone appears automatically. For a custom dashboard port, append `--port` and its value.

Example for Vite with dependencies already installed:

```toml
[app]
name = "Demo"

[server]
start = ["node_modules/.bin/vite", "--host", "127.0.0.1", "--port", "{port}", "--strictPort"]
port = 5173
health = "/"
```

Choose a distinct fixed port per project. Hangar exports `PORT` and substitutes `{port}` in each argument. Programs that ignore both need their own flag or wrapper. Use a foreground process, no shell expansion, no automatic browser launch and a loopback bind. Choose an HTTP health path returning a success or redirect. The default is `/`. Install dependencies and start any shared infrastructure separately.

Commands run as your user with the project as working directory. The launch environment includes `~/.local/bin`, Homebrew, `/usr/local/bin` and system tools. Use project-specific executables for virtual environments or version managers. A terminal profile is not loaded. macOS can restrict background access to Documents or Desktop.

Only enroll trusted code. A launch checks the declared arguments and port against approval, but the scripts those commands run can change. The dashboard binds to loopback. Chrome previews of local apps use a temporary profile and a mock keychain to avoid macOS prompts. Authenticated apps may show their sign-in page. Hangar caches each screenshot locally and updates it when it sees a new server process. A browser is optional for capture and missing images use initials.

## How it works

```text
Browser ──► Hangar dashboard ──► launchctl ──► macOS per-user jobs
  │               │                             ├─ app A
  │               ├─ project manifests          └─ app B
  │               └─ local enrollment state
  └──── Open ────────────────────────────────► app's own URL
```

A project ID comes from its canonical directory. The dashboard reads the user's job list and checks TCP ownership and HTTP readiness. It never stops an app by port. Each app's job checks the manifest and then replaces its launcher process with the approved command. Jobs run once when loaded. Only the dashboard uses KeepAlive.

| Location | Purpose |
| --- | --- |
| `~/Library/Application Support/Hangar/state.json` | Enrolled paths, approved arguments and ports |
| `~/Library/Application Support/Hangar/agents/` | Job definitions for manual starts |
| `~/Library/Application Support/Hangar/thumbnails/` | Local screenshots, possibly containing private data |
| `~/Library/LaunchAgents/local.hangar.app.<id>.plist` | Created or removed by Start at login |
| `~/Library/LaunchAgents/local.hangar.dashboard.plist` | Dashboard login job |
| `~/Library/Logs/Hangar/` | Dashboard and per-app logs |

**Uninstall.** To remove everything that runs, first turn off login and stop each managed app. Then run `uv run hangar uninstall`. That command removes only the dashboard job. Installed app jobs reference this checkout and its Python environment, so disable them before moving or deleting it. Local data and logs are retained.

## Check changes

```sh
uv run ruff check
uv run ruff format --check
```

The [End-to-end workflow](../.github/workflows/e2e.yml) runs on a fresh
GitHub-hosted Mac after a push to `main` or from **Actions → End-to-end →
Run workflow**. Local pytest runs skip both scenarios. The browser tests
use temporary projects to launch and stop an enrolled app, stop a server
started outside Hangar and open a separate production link.
