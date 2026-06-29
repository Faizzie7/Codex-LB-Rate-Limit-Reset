#!/usr/bin/env python3
"""
Interactive Codex reset manager for codex-lb account stores.

Reads ~/.codex-lb/store.db and ~/.codex-lb/encryption.key, lists active
codex-lb accounts, shows available reset credits and current usage windows,
then lets the operator choose an account and redeem a reset credit.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_BASE = "https://chatgpt.com/backend-api"
USER_AGENT = "codex-reset/0.2 codex-lb-cli"


def label(text: str) -> str:
    return f"{text:<10}"


def default_codex_lb_dir() -> Path:
    return Path.home() / ".codex-lb"


def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def defaulted(value: Any) -> str:
    return "unknown" if value in (None, "") else str(value)


def load_codex_lb_key(codex_lb_dir: Path) -> bytes:
    key_path = codex_lb_dir / "encryption.key"
    try:
        return key_path.read_bytes().strip()
    except FileNotFoundError:
        die(f"codex-lb encryption key not found: {key_path}")


def active_codex_lb_accounts(codex_lb_dir: Path) -> list[dict[str, Any]]:
    db_path = codex_lb_dir / "store.db"
    if not db_path.exists():
        die(f"codex-lb database not found: {db_path}")
    return [
        row for row in read_codex_lb_accounts(db_path)
        if row["status"] == "active"
        and row["chatgpt_account_id"]
        and row["access_token_encrypted"]
    ]


def read_codex_lb_accounts(db_path: Path) -> list[dict[str, Any]]:
    uri_path = urllib.parse.quote(db_path.resolve().as_posix(), safe="/:")
    uri = f"file:{uri_path}?mode=ro"
    conn = None
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT
                id,
                chatgpt_account_id,
                email,
                plan_type,
                access_token_encrypted,
                last_refresh,
                status,
                alias
            FROM accounts
            ORDER BY last_refresh DESC, created_at DESC
            """
        )
        return [dict(row) for row in rows]
    except sqlite3.Error as e:
        die(f"could not read codex-lb database: {db_path}: {e}")
    finally:
        if conn is not None:
            conn.close()


def select_codex_lb_accounts(
    rows: list[dict[str, Any]],
    account_selector: str | None,
) -> list[dict[str, Any]]:
    if not account_selector:
        return rows
    selected = [
        row for row in rows
        if account_selector in (
            row["id"],
            row["chatgpt_account_id"],
            row["email"],
            row["alias"],
        )
    ]
    if not selected:
        die(f"no active codex-lb account matched: {account_selector}")
    return selected


def decrypt_fernet(encrypted: bytes, key: bytes) -> str:
    try:
        from cryptography.fernet import Fernet, InvalidToken
    except ImportError:
        die(
            "codex-lb auth requires the optional `cryptography` package.\n"
            "Install it with `python -m pip install cryptography`."
        )
    try:
        return Fernet(key).decrypt(encrypted).decode()
    except InvalidToken:
        die("codex-lb token could not be decrypted; check encryption.key")
    except ValueError as e:
        die(f"codex-lb encryption key is invalid: {e}")


def token_for_account(row: dict[str, Any], key: bytes) -> str:
    return decrypt_fernet(row["access_token_encrypted"], key)


def request(
    method: str,
    url: str,
    *,
    token: str,
    account_id: str,
    body: dict | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict | str]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, method=method, data=data)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("ChatGPT-Account-Id", account_id)
    req.add_header("User-Agent", USER_AGENT)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return r.status, parse_json(raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        return e.code, parse_json(raw)
    except urllib.error.URLError as e:
        die(f"network error talking to {url}: {e.reason}")


def parse_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def fetch_reset_snapshot(base: str, token: str, account_id: str) -> dict[str, Any]:
    credits_status, credits_body = request(
        "GET", f"{base}/wham/rate-limit-reset-credits",
        token=token, account_id=account_id,
    )
    if credits_status != 200:
        return {
            "credits": None,
            "usage": None,
            "error": summarize_http_error("listing credits", credits_status, credits_body),
        }

    usage_status, usage_body = request(
        "GET", f"{base}/wham/usage",
        token=token, account_id=account_id,
    )
    if usage_status != 200:
        return {
            "credits": credits_body,
            "usage": None,
            "error": summarize_http_error("fetching usage", usage_status, usage_body),
        }

    return {
        "credits": credits_body,
        "usage": usage_body,
        "error": None,
    }


def summarize_http_error(action: str, status: int, body: Any) -> str:
    if isinstance(body, str):
        detail = " ".join(body[:240].split()) or "empty response"
    else:
        detail = " ".join(json.dumps(body, sort_keys=True)[:240].split())
    return f"{action} failed (HTTP {status}): {detail}"


def consume_credit(
    base: str,
    token: str,
    account_id: str,
    credit_id: str,
    redeem_request_id: str,
) -> dict:
    status, body = request(
        "POST", f"{base}/wham/rate-limit-reset-credits/consume",
        token=token,
        account_id=account_id,
        body={"credit_id": credit_id, "redeem_request_id": redeem_request_id},
    )
    if status != 200:
        die_api("consuming credit", status, body)
    return body


def get_usage(base: str, token: str, account_id: str) -> dict:
    status, body = request("GET", f"{base}/wham/usage", token=token, account_id=account_id)
    if status != 200:
        die_api("fetching usage", status, body)
    return body


def die_api(action: str, status: int, body: Any) -> None:
    if isinstance(body, str):
        pretty = " ".join(body[:500].split())
    else:
        pretty = json.dumps(body, indent=2)
    die(f"{action} failed (HTTP {status})\n{pretty}", code=2)


def build_snapshots(
    base: str,
    rows: list[dict[str, Any]],
    key: bytes,
) -> list[dict[str, Any]]:
    snapshots = []
    for row in rows:
        token = token_for_account(row, key)
        snapshot = fetch_reset_snapshot(base, token, row["chatgpt_account_id"])
        snapshot.update({
            "row": row,
            "token": token,
            "account_id": row["chatgpt_account_id"],
        })
        snapshots.append(snapshot)
    return snapshots


def human_secs(seconds: int | float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}h"
    return f"{seconds / 86400:.1f}d"


def fmt_window(window: dict | None) -> str:
    if not window:
        return "n/a"
    used = window.get("used_percent")
    window_s = window.get("limit_window_seconds")
    reset_s = window.get("reset_after_seconds")
    parts = [f"{used}% used" if used is not None else "?% used"]
    if window_s:
        parts.append(f"window {human_secs(window_s)}")
    if reset_s is not None:
        parts.append(f"resets in {human_secs(reset_s)}")
    return " | ".join(parts)


def email_for(row: dict[str, Any]) -> str:
    return defaulted(row.get("email"))


def account_title(row: dict[str, Any]) -> str:
    alias = row.get("alias")
    email = email_for(row)
    return f"{email}  ({alias})" if alias else email


def available_credits(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    credits = (snapshot.get("credits") or {}).get("credits") or []
    return [credit for credit in credits if credit.get("status") == "available"]


def available_credit_count(snapshot: dict[str, Any]) -> int:
    credits = snapshot.get("credits") or {}
    count = credits.get("available_count")
    return len(available_credits(snapshot)) if count is None else count


def plural_reset(count: int) -> str:
    return "reset" if count == 1 else "resets"


def print_dashboard(snapshots: list[dict[str, Any]]) -> None:
    print()
    print("=" * 78)
    print(" Codex Reset Manager For Codex-LB")
    print("=" * 78)
    for idx, snapshot in enumerate(snapshots, start=1):
        row = snapshot["row"]
        print(f"\n[{idx}] {account_title(row)}")
        print(f"    {label('Plan')} {defaulted(row.get('plan_type'))}")
        print(f"    {label('Refreshed')} {defaulted(row.get('last_refresh'))}")
        if snapshot.get("error"):
            print(f"    {label('Status')} {snapshot['error']}")
            continue

        count = available_credit_count(snapshot)
        print(f"    {label('Resets')} {count} available {plural_reset(count)}")
        for credit_idx, credit in enumerate(available_credits(snapshot), start=1):
            print(f"    {label(f'Reset #{credit_idx}')} granted {defaulted(credit.get('granted_at'))}")
            print(f"    {label('')} expires {defaulted(credit.get('expires_at'))}")

        usage = snapshot.get("usage") or {}
        rate_limit = usage.get("rate_limit") or {}
        print(f"    {label('Primary')} {fmt_window(rate_limit.get('primary_window'))}")
        print(f"    {label('Secondary')} {fmt_window(rate_limit.get('secondary_window'))}")


def print_selected(snapshot: dict[str, Any]) -> None:
    row = snapshot["row"]
    count = available_credit_count(snapshot)
    print()
    print("-" * 78)
    print(f" Selected: {account_title(row)}")
    print("-" * 78)
    print(f" {label('Plan')} {defaulted(row.get('plan_type'))}")
    print(f" {label('Refreshed')} {defaulted(row.get('last_refresh'))}")
    print(f" {label('Resets')} {count} available {plural_reset(count)}")
    if snapshot.get("usage"):
        rate_limit = (snapshot["usage"].get("rate_limit") or {})
        print(f" {label('Primary')} {fmt_window(rate_limit.get('primary_window'))}")
        print(f" {label('Secondary')} {fmt_window(rate_limit.get('secondary_window'))}")


def print_available_credits(credits: list[dict[str, Any]]) -> None:
    print("\nAvailable reset credits")
    for idx, credit in enumerate(credits, start=1):
        print(f"  [{idx}] Reset #{idx}")
        print(f"      granted {defaulted(credit.get('granted_at'))}")
        print(f"      expires {defaulted(credit.get('expires_at'))}")
        if credit.get("title"):
            print(f"      title   {credit.get('title')}")


def prompt_index(prompt: str, count: int) -> int | None:
    while True:
        try:
            raw = input(prompt).strip().lower()
        except EOFError:
            return None
        if raw in ("q", "quit", "exit", ""):
            return None
        if raw.isdigit():
            selected = int(raw)
            if 1 <= selected <= count:
                return selected - 1
        print(f"enter a number from 1 to {count}, or q to quit.")


def prompt_yes_no(prompt: str, *, default: bool = False) -> bool:
    suffix = " [Y/n] " if default else " [y/N] "
    try:
        raw = input(prompt + suffix).strip().lower()
    except EOFError:
        return default
    if not raw:
        return default
    return raw in ("y", "yes")


def refresh_snapshot(base: str, snapshot: dict[str, Any]) -> dict[str, Any]:
    refreshed = fetch_reset_snapshot(base, snapshot["token"], snapshot["account_id"])
    refreshed.update({
        "row": snapshot["row"],
        "token": snapshot["token"],
        "account_id": snapshot["account_id"],
    })
    return refreshed


def run_menu(args) -> int:
    codex_lb_dir = args.codex_lb_dir.expanduser()
    key = load_codex_lb_key(codex_lb_dir)
    rows = select_codex_lb_accounts(active_codex_lb_accounts(codex_lb_dir), args.account)
    if not rows:
        die(f"no active codex-lb accounts with tokens found in {codex_lb_dir}")

    snapshots = build_snapshots(args.base, rows, key)
    print_dashboard(snapshots)
    selectable = [snapshot for snapshot in snapshots if not snapshot.get("error")]
    if not selectable:
        print("\nNo accounts could be checked.")
        return 1

    while True:
        selected_idx = prompt_index(
            f"\nSelect account [1-{len(snapshots)}, q]: ",
            len(snapshots),
        )
        if selected_idx is None:
            print("aborted.")
            return 0
        selected = snapshots[selected_idx]
        if selected.get("error"):
            print(f"account is not selectable: {selected['error']}")
            continue
        return run_selected_account_menu(
            args.base,
            selected,
            yes=args.yes,
            dry_run=args.dry_run,
        )


def run_selected_account_menu(
    base: str,
    snapshot: dict[str, Any],
    *,
    yes: bool,
    dry_run: bool,
) -> int:
    while True:
        if snapshot.get("error"):
            print(f"selected account could not be refreshed: {snapshot['error']}")
            return 1
        print_selected(snapshot)
        credits = available_credits(snapshot)
        if not credits:
            print("\nNo available reset credits for this account.")
            return 0

        print("\nActions")
        print("  [1] Redeem reset credit")
        print("  [2] Refresh this account")
        action_idx = prompt_index("Choose action [1-2, q]: ", 2)
        if action_idx is None:
            print("aborted.")
            return 0
        if action_idx == 1:
            snapshot = refresh_snapshot(base, snapshot)
            continue
        return redeem_credit_interactive(base, snapshot, yes=yes, dry_run=dry_run)


def redeem_credit_interactive(
    base: str,
    snapshot: dict[str, Any],
    *,
    yes: bool,
    dry_run: bool,
) -> int:
    credits = available_credits(snapshot)
    if not credits:
        print("No available reset credits to redeem.")
        return 0

    if len(credits) == 1:
        target = credits[0]
    else:
        print_available_credits(credits)
        credit_idx = prompt_index(f"Select credit [1-{len(credits)}, q]: ", len(credits))
        if credit_idx is None:
            print("aborted.")
            return 0
        target = credits[credit_idx]

    print()
    print("Ready to redeem")
    print("-" * 15)
    print(f"{label('Account')} {account_title(snapshot['row'])}")
    print(f"{label('Reset')} {defaulted(target.get('reset_type'))}")
    print(f"{label('Granted')} {defaulted(target.get('granted_at'))}")
    print(f"{label('Expires')} {defaulted(target.get('expires_at'))}")

    if not yes and not prompt_yes_no("Proceed?"):
        print("aborted.")
        return 1

    if dry_run:
        print("\n--dry-run: skipping POST.")
        return 0

    result = consume_credit(
        base,
        snapshot["token"],
        snapshot["account_id"],
        target["id"],
        str(uuid.uuid4()),
    )
    print()
    print(f"Consumed. windows_reset={result.get('windows_reset')}, "
          f"code={result.get('code')}, "
          f"redeemed_at={(result.get('credit') or {}).get('redeemed_at')}")
    print("\nNew usage:")
    usage = get_usage(base, snapshot["token"], snapshot["account_id"])
    rate_limit = usage.get("rate_limit") or {}
    print(f"  {label('Primary')} {fmt_window(rate_limit.get('primary_window'))}")
    print(f"  {label('Secondary')} {fmt_window(rate_limit.get('secondary_window'))}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex-reset",
        description="Interactive reset-credit CLI for codex-lb accounts.",
    )
    parser.add_argument(
        "--codex-lb",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--codex-lb-dir",
        type=Path,
        default=default_codex_lb_dir(),
        help="codex-lb data directory (default: ~/.codex-lb)",
    )
    parser.add_argument(
        "--account",
        "--codex-lb-account",
        dest="account",
        help="filter by codex-lb local id, ChatGPT account id, email, or alias",
    )
    parser.add_argument(
        "--base",
        default=DEFAULT_BASE,
        help=f"backend base URL (default: {DEFAULT_BASE})",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="skip redemption confirmation prompt",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show what would be redeemed without redeeming",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    # Keep the previous `menu` entry point working without showing subcommands.
    if argv and argv[0] == "menu":
        argv = argv[1:]
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_menu(args)


if __name__ == "__main__":
    sys.exit(main())
