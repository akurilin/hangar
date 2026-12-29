# Hangar

Build a local dashboard for a developer who has dozens of web projects on
their Mac. They should be able to recognize an app by its last screenshot,
click once to open it even when it's offline, and close Hangar without
interrupting any server.

## User experience

- **Library** is a responsive grid of enrolled apps, production deployments
  and live web apps found under `~/code`. Put apps with URLs first, then sort by name. Show a preview,
  name, status, port and available actions. Support light and dark mode.
  Press `/` to search by name, path or port.
- **Production** appears automatically for projects with a `[production]`
  section in `hangar.toml`. Read the HTTPS `url` and optional `provider`.
  The local `[server]` section is optional for these projects. Give each
  instance its own card. Only visit production on Open and keep all
  process controls and readiness checks local. Display a project-relative
  `[production]` image when declared. Fall back to the `[app]` icon on
  cards without a preview, then initials.
- **Click a preview** to open a live app at its own URL. For a launchable
  offline app, start it and navigate once it's ready. **Start** alone keeps
  the grid open. If launch fails, stay on the grid and explain why.
- **Details** shows the project path, approved command, recent log output
  and any problem. Removing a stopped app clears enrollment and its login
  job while preserving the project and manifest.
- **Discover** lists other likely web projects and their manifest status.
  Scan visible top-level folders in `~/code` for `hangar.toml`, web scripts
  or common server entry points. Discovery is read-only. Never run a project
  to find out what it does.

Refresh visible views every few seconds, faster during startup. Pause when
hidden and catch up on return. Capture previews in the background using an
isolated browser profile without prompting for Keychain access. Cache them
locally, refresh on a new server process, gray them out offline and fall
back to initials if capture is unavailable.

## Enrollment

A developer or coding agent reviews a trusted project's launch command,
chooses a free fixed port and writes `hangar.toml` in the project directory.
This example assumes Vite is already installed in the project.

```toml
[app]
name = "Demo"

[server]
start = ["node_modules/.bin/vite", "--host", "127.0.0.1", "--port", "{port}", "--strictPort"]
port = 5173
health = "/"
```

`hangar enroll <directory>` submits the reviewed manifest to the running
dashboard. Verify it still matches the file on disk. Store the resolved
arguments and port locally, keyed by canonical directory. First enrollment
adds a card with **Start at login** off and launches nothing.

Run the foreground command directly in the project directory, without a
shell. Export `PORT` and substitute `{port}` in arguments. Recheck approval
at every launch, including login. Display name changes appear automatically.
If the manifest is missing, invalid or changes the command or port, block
launch and show **Review**. Stop any managed job before approving new
settings through re-enrollment. Approval cannot guarantee that scripts
invoked by the command stay unchanged.

## Architecture and lifecycle

Use one loopback-only dashboard at `http://localhost:7474` by default.
Validate the host and require matching origins for changes. The dashboard
owns enrollment state. Provide `hangar install` to start it now and at login,
`serve` for foreground use, `open` for browser access and `uninstall` to
remove only the dashboard job.

Give each app its own macOS LaunchAgent so it survives dashboard restarts.
Only the dashboard auto-restarts. **Start at login** changes the next login
without affecting the current process. **Stop** preserves the login
preference. Block enrollment or launch when another
login job keeps the project alive, even if its port is temporarily free.

Derive status from the OS job list, TCP listeners and HTTP responses.
Show the same **Running**, **Open** and **Stop** controls regardless of who
started the app. Stop unloads Hangar's job when present. Otherwise recheck
the project, port, listener identities and HTTP response against the card
before sending SIGTERM to the server processes. Leave their launcher alone.
Warn if a login job may restart the app. Never kill a process by port alone.

| Observation | Dashboard behavior |
| --- | --- |
| Approved app, free port, no active server or competing manager | Show **Offline** and offer Start. |
| Hangar's job or its descendants own the assigned listener and the health path returns success or a redirect | Show **Running** and open the app root. Health defaults to `/`. |
| The job is alive but unready | Show **Starting**, then **Not ready** after a timeout. Keep Stop and logs available. |
| The job exits with an error | Show **Failed** and offer logs and retry. |
| A server started elsewhere serves HTML from the project, even on another port | Use its live URL and prevent duplicate starts. Restart from the grid requires enrollment. |
| An unrelated process occupies the assigned port | Show **Port busy** and leave the listener alone. |

Match external servers by working directory, preferring the deepest enrolled
ancestor so nested projects appear once. Exclude Hangar itself.

## Acceptance checks

1. Discover a project, enroll it, then click its offline preview. The browser
   opens the app only when ready.
2. Restart the dashboard and toggle login. The same server process survives
   both operations and can still be stopped.
3. Change the approved command on disk. Neither manual start nor the next
   login runs the replacement before review.
4. Start the app from a terminal and stop it from the grid. An unrelated
   server using the same port must remain untouched.
