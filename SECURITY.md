# Security policy

garmin-mcp gives an AI assistant write access to a Garmin Connect account, so security reports matter a lot.

## Reporting a vulnerability

Please **don't open a public issue**. Report it privately through
[GitHub's private vulnerability reporting](https://github.com/Rens-Dev/garmin-mcp/security/advisories/new).

Include what you found, how to reproduce it, and what an attacker could do with it. I aim to answer within a week.

## In scope

- Using the HTTP server without the secret key
- Leaking the password, Garmin tokens or the secret key (files, logs, tool results)
- Deleting or overwriting something without `confirm: true`, or writing during a `dry_run`
- `upload_activity` sending files other than FIT, GPX or TCX

## Out of scope

- Someone who already controls your Mac, Claude account or Garmin account
- Problems in Garmin Connect itself
- Servers exposed with changed security settings
