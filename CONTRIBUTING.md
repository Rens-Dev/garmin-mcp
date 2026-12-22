# Contributing

Thanks for helping. Bug reports, fixes and small features are all welcome.

## Before you start

- For anything bigger than a small fix, open an issue first so we can agree on the approach.
- Security problems go through [SECURITY.md](SECURITY.md), not issues.
- Never paste tokens, your secret key or raw Garmin data in an issue.

## Making a change

1. `uv sync`
2. Add a test for what you changed in `tests/`.
3. Check that everything passes: `uv run pytest -q`
4. Open a pull request saying what changed and why.

## Ground rules

- Tests never talk to Garmin: too many requests or failed logins can block an account. `tests/conftest.py` enforces it.
- The server never logs in with a password. Login is a separate step the user does in Terminal.
- Read and write stay in separate tools. Every tool that writes has `dry_run`; deleting and overwriting also need `confirm`.
- After a write, read the result back and return it.
- Test data is made up, never copied from a real account.

## Checking against Garmin

`uv run garmin-mcp check-types` compares the built-in IDs with Garmin's own list (one request).
`uv run python scripts/demo.py create` makes, schedules and reads back a real test workout in your account; remove it afterwards with `delete <workout_id> --confirm`.
