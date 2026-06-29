# Codex Reset Manager For Codex-LB

Interactive command-line reset manager for Codex-LB accounts.

This tool reads your local Codex-LB account store, shows each active account, lists available reset credits, displays current usage windows, and lets you redeem a reset credit from the terminal.

## Features

- Reads accounts from `~/.codex-lb/store.db`
- Uses `~/.codex-lb/encryption.key` to decrypt Codex-LB access tokens locally
- Shows full account emails in the CLI
- Lists available reset credits with grant and expiry times
- Shows primary and secondary usage windows
- Lets you choose an account and redeem a reset credit interactively
- Supports filtering to one account by local id, ChatGPT account id, email, or alias
- Includes `--dry-run` mode so you can preview the selected reset without consuming it

## Requirements

- Python 3.10 or newer
- A working Codex-LB setup at `~/.codex-lb`
- The Python `cryptography` package

Install the only external Python dependency:

```bash
python -m pip install cryptography
```

## Usage

Run the interactive manager:

```bash
python codex_reset.py
```

Use a different Codex-LB data directory:

```bash
python codex_reset.py --codex-lb-dir "C:\Users\YourName\.codex-lb"
```

Filter to one account:

```bash
python codex_reset.py --account user@example.com
```

Preview redemption without consuming a reset credit:

```bash
python codex_reset.py --dry-run
```

Skip the final confirmation prompt:

```bash
python codex_reset.py --yes
```

## Options

```text
--codex-lb-dir PATH        Codex-LB data directory. Default: ~/.codex-lb
--account VALUE            Filter by Codex-LB local id, ChatGPT account id, email, or alias
--base URL                 Backend base URL. Default: https://chatgpt.com/backend-api
-y, --yes                  Skip redemption confirmation prompt
--dry-run                  Show what would be redeemed without redeeming
```

## What It Does

1. Opens the Codex-LB SQLite store in read-only mode.
2. Loads active accounts that have encrypted access tokens.
3. Decrypts tokens locally using Codex-LB's encryption key.
4. Calls the backend to fetch reset credits and usage windows.
5. Displays the accounts in a plain terminal menu.
6. Lets you select an account and redeem one available reset credit.

## Safety Notes

- The script does not print access tokens.
- The script does not print reset credit IDs in the normal CLI output.
- Use `--dry-run` first if you want to confirm what would happen.
- Redeeming a reset credit is a real account action.

## Example

```text
==============================================================================
 Codex Reset Manager For Codex-LB
==============================================================================

[1] user@example.com
    Plan       plus
    Refreshed  2026-06-28 23:43:46
    Resets     2 available resets
    Reset #1   granted 2026-06-18T09:24:49Z
               expires 2026-07-18T00:09:24Z
    Primary    20% used | window 5.0h | resets in 4.8h
    Secondary  3% used | window 7.0d | resets in 7.0d
```

## License

Use and modify this project however you want. Add a license file before publishing if you want a formal open-source license.
