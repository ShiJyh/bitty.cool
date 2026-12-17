# Contributing

Thanks for wanting to make Bitty better. Issues and pull requests are welcome.

- **Bugs**: an issue with what you did, what you expected, what happened, and
  what `bitty-server doctor` says. Leave out anything said near your watch,
  keys, tokens and addresses.
- **Changes**: for anything larger than a fix, open an issue first, so we agree
  on the shape before you build it.
- **Each area is its own project**, with its own README and checks: `apps/server`,
  `apps/worker` and `apps/hermes` (Python, `uv run pytest`, `uv run ruff check`),
  `apps/console` and `apps/web` (`npm run check`, `npm run lint`), `apps/watch`
  (`./gradlew testDebugUnitTest lintRelease`), `deploy` (`shellcheck install.sh`;
  `COMPOSE_FILE=compose.yml:compose.build.yml` in its `.env` runs the server and
  the worker built from your checkout). Run the checks of what you touched.
- **Read `AGENTS.md`** at the root and in the area you change: it holds the
  rules the code keeps (what's logged, what a key may do, what's public).
- **Nothing tied to one setup**: no machine names, addresses or people in code
  or docs; what a deployment needs comes from its configuration. Bitty is used
  around the world, so nothing tied to one country or language unless it comes
  from the user's settings.

By contributing, you agree that your contribution is licensed under the MIT
License (`LICENSE`).
