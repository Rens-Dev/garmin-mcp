"""garmin-mcp command line: login, status, serve, check-types."""

from __future__ import annotations

import argparse
import getpass
import json
import sys

from . import auth


def cmd_login(_: argparse.Namespace) -> int:
    from garminconnect import Garmin

    print("Logging in to Garmin Connect. Your password is not stored; only the tokens go to your Keychain.")
    email = input("Email: ").strip()
    password = getpass.getpass("Password: ")

    def mfa() -> str:
        return input("MFA code (from email or authenticator app): ").strip()

    api = Garmin(email, password, prompt_mfa=mfa)
    try:
        api.login()
    except Exception as e:  # noqa: BLE001
        print(f"Login failed: {type(e).__name__}: {e}", file=sys.stderr)
        print("Do not retry right away: after a few failed attempts Garmin temporarily blocks the account.", file=sys.stderr)
        return 1
    finally:
        del password
    auth.save_tokens(api.client.dumps())
    st = auth.token_status()
    print(f"Logged in as {api.get_full_name() or email}.")
    print(f"Access token valid until: {st.get('access_token_valid_until')} (renewed automatically)")
    print(f"Refresh token valid until: {st.get('refresh_token_valid_until')}")
    print("The tokens are in the macOS Keychain (service 'garmin-mcp').")
    return 0


def cmd_logout(_: argparse.Namespace) -> int:
    print("Tokens removed from the Keychain." if auth.delete_tokens() else "There were no tokens.")
    return 0


def cmd_status(_: argparse.Namespace) -> int:
    print(json.dumps(auth.token_status(), indent=2, ensure_ascii=False))
    return 0


def cmd_http_token(args: argparse.Namespace) -> int:
    if args.rotate:
        import keyring
        import secrets

        keyring.set_password(auth.SERVICE, auth.HTTP_KEY_ACCOUNT, secrets.token_urlsafe(32))
    print(auth.http_bearer(create=True))
    return 0


def cmd_check_types(_: argparse.Namespace) -> int:
    from .client import GarminService
    from .constants import CONDITIONS, SPORTS, STEP_TYPES, STROKES, TARGETS

    types = GarminService().call(lambda g: g.get_workout_types())
    problems = []

    def check(live: list[dict], id_key: str, key_key: str, ours: dict[str, tuple[int, str]], label: str) -> None:
        live_map = {t.get(key_key): t.get(id_key) for t in live or []}
        for name, (i, key) in ours.items():
            if live_map.get(key) != i:
                problems.append(f"{label} {name}: ours {i}/{key}, Garmin {live_map.get(key)}")

    check(types.get("workoutSportTypes"), "sportTypeId", "sportTypeKey",
          {k: (v["sportTypeId"], v["sportTypeKey"]) for k, v in SPORTS.items()}, "sport")
    check(types.get("workoutStepTypes"), "stepTypeId", "stepTypeKey", STEP_TYPES, "step type")
    check(types.get("workoutConditionTypes"), "conditionTypeId", "conditionTypeKey",
          {k: (v[0], v[1]) for k, v in CONDITIONS.items()}, "end condition")
    check(types.get("workoutTargetTypes"), "workoutTargetTypeId", "workoutTargetTypeKey", TARGETS, "target")
    check(types.get("workoutStrokeTypes"), "strokeTypeId", "strokeTypeKey", STROKES, "stroke")
    if problems:
        print("Differences with Garmin:\n  " + "\n  ".join(problems))
        print("\nLive stroke types:", json.dumps(types.get("workoutStrokeTypes"), ensure_ascii=False))
        return 1
    print("All IDs match Garmin.")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import mcp

    if not args.http:
        mcp.run(transport="stdio", show_banner=False)
        return 0
    from fastmcp.server.auth.providers.jwt import StaticTokenVerifier

    token = auth.http_bearer(create=True)
    mcp.auth = StaticTokenVerifier(tokens={token: {"client_id": "owner", "scopes": []}})
    print(f"HTTP mode on http://{args.host}:{args.port}/mcp (bearer token required; see `garmin-mcp http-token`).",
          file=sys.stderr)
    # Hostnames a reverse proxy/tunnel may put in the Host header (e.g. the Tailscale Funnel name).
    # Without them the SDK's DNS-rebinding protection answers 421 Misdirected Request.
    mcp.run(transport="http", host=args.host, port=args.port, show_banner=False,
            allowed_hosts=args.allowed_host or None)
    return 0


def main() -> None:
    p = argparse.ArgumentParser(prog="garmin-mcp", description="Garmin Connect MCP server")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("login", help="Log in once (with MFA); tokens go to the Keychain").set_defaults(fn=cmd_login)
    sub.add_parser("logout", help="Remove the tokens from the Keychain").set_defaults(fn=cmd_logout)
    sub.add_parser("status", help="Show token status (offline)").set_defaults(fn=cmd_status)
    sub.add_parser("check-types", help="Compare our IDs with Garmin's workout dictionary").set_defaults(fn=cmd_check_types)
    t = sub.add_parser("http-token", help="Show (or create) the secret key for HTTP mode")
    t.add_argument("--rotate", action="store_true", help="Create a new key")
    t.set_defaults(fn=cmd_http_token)
    s = sub.add_parser("serve", help="Start the MCP server (stdio by default)")
    s.add_argument("--http", action="store_true", help="Streamable HTTP instead of stdio (for a tunnel)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--allowed-host", action="append", metavar="HOST",
                   help="Public hostname of the tunnel (repeatable), e.g. my-mac.tailnet-name.ts.net")
    s.set_defaults(fn=cmd_serve)
    args = p.parse_args()
    if not getattr(args, "fn", None):
        args = p.parse_args(["serve"])
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
