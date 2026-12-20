# Hangar

- Keep only a few end-to-end tests for the basic happy paths. Check that
  users can complete Hangar’s core workflows. Skip unit tests, corner
  cases, and tests added just to increase coverage.
- Run end-to-end tests only on a fresh GitHub-hosted macOS runner. Never
  run them against a developer’s Mac, library, or login session.
- Commit and push completed work immediately. No additional confirmation is needed.
