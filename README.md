# Hangar

**A visual launcher for your local and production web apps.**

You remember what your recipe app looks like. Six weeks later, you might have forgotten which folder it lives in, which command starts it, or whether it runs on port 3000 or 8000.

Hangar gives you one page to bookmark. Click a screenshot to open a running app. Once you’ve added a project to Hangar, the same click works when it’s offline too. Hangar starts the app and opens it when it’s ready.

![Hangar showing three running apps, one Render deployment and two offline apps](docs/hangar.png)

## Pick up where you left off

- **Find a project by sight.** Even offline apps keep their last screenshot. Press `/` to search by name, folder, or port.
- **See what’s running.** Hangar finds live web apps under `~/code`, including ones you started in a terminal. Stop one from the grid without hunting for the right terminal tab.
- **Open production.** [Declare a deployment URL](docs/guide.md#show-a-production-deployment) to get a separate card, even when you never run the app locally.
- **Keep your favorites ready.** Turn on **Start at login** for the tools you use every day. Close Hangar whenever you like. Your apps keep running.

## Get started

On macOS, install [uv](https://docs.astral.sh/uv/) and run these commands from this checkout.

```sh
uv run hangar install
uv run hangar open
```

Bookmark [localhost:7474](http://localhost:7474). Look in **Library** for apps that are already running, or **Discover** for other projects. To launch a project from Hangar, [add it once](docs/guide.md#enroll-an-app-with-a-coding-agent).

[Try the sample library](demo/README.md) · [Setup and usage guide](docs/guide.md)
