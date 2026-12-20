# Try Hangar with sample apps

From the repository root, run `uv run python -m demo --serve` and open
[localhost:7475](http://localhost:7475). No Hangar installation is needed.

Try starting Field Notes, stopping Beatlab, or searching for `5173`.
Opening a sample shows its full preview. The controls change only the
sample library in memory. Stop the demo with Ctrl+C and restart it to reset.

## Refresh the README screenshot

With Google Chrome installed on your Mac, run the following from the repository root.

```sh
uv run python -m demo
```

This starts a fresh sample library on a temporary local port, captures the
dashboard in Chrome, and shuts down the sample server. Review
[the screenshot](../docs/hangar.png) and commit it with your UI changes.

The demo uses Hangar’s templates, CSS, and JavaScript. The six fictional
app previews in [previews](previews/) were generated once with OpenAI image
generation. Capture uses the checked-in files and never reads your projects
or cached screenshots.
