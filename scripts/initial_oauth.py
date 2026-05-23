"""Cafe24 OAuth 2.0 — initial refresh token issuance (manual paste flow).

Run once to get the first refresh token. After this, refresh tokens rotate
automatically with each refresh call. Re-run if you haven't refreshed in 2 weeks
(refresh token expiry).

Usage:
    python scripts/initial_oauth.py
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def load_env(path: Path) -> dict[str, str]:
    if not path.exists():
        sys.exit(f".env not found at {path}")
    env: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        env[key.strip()] = val.strip()
    return env


def save_refresh_token(path: Path, token: str) -> None:
    text = path.read_text(encoding="utf-8")
    new_text, n = re.subn(
        r"^CAFE24_REFRESH_TOKEN=.*$",
        f"CAFE24_REFRESH_TOKEN={token}",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if n == 0:
        new_text = text.rstrip() + f"\nCAFE24_REFRESH_TOKEN={token}\n"
    path.write_text(new_text, encoding="utf-8")


def post_form(url: str, data: dict[str, str]) -> dict:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def http_get(url: str, headers: dict[str, str]) -> tuple[int, dict | str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def main() -> int:
    env = load_env(ENV_PATH)
    required = ["CAFE24_MALL_ID", "CAFE24_CLIENT_ID", "CAFE24_CLIENT_SECRET", "CAFE24_REDIRECT_URI"]
    missing = [k for k in required if not env.get(k)]
    if missing:
        sys.exit(f"Missing env vars: {missing}")

    mall_id = env["CAFE24_MALL_ID"]
    client_id = env["CAFE24_CLIENT_ID"]
    client_secret = env["CAFE24_CLIENT_SECRET"]
    redirect_uri = env["CAFE24_REDIRECT_URI"]
    scopes_raw = env.get(
        "CAFE24_SCOPES",
        "mall.read_product,mall.read_order,mall.read_customer",
    )
    scopes = ",".join(scopes_raw.replace(",", " ").split())

    auth_params = {
        "response_type": "code",
        "client_id": client_id,
        "state": "ailab-initial-oauth",
        "redirect_uri": redirect_uri,
        "scope": scopes,
    }
    auth_url = (
        f"https://{mall_id}.cafe24api.com/api/v2/oauth/authorize?"
        + urllib.parse.urlencode(auth_params)
    )

    print("=" * 60)
    print("Cafe24 OAuth — initial refresh token issuance")
    print("=" * 60)
    print(f"Mall ID:      {mall_id}")
    print(f"Redirect URI: {redirect_uri}")
    print(f"Scopes:       {scopes}")
    print("=" * 60)
    print("\n[1/4] Open this URL in your browser (auto-opening now if possible):\n")
    print(auth_url + "\n")
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    print("[2/4] Log in as the shopping mall ADMIN and approve the permissions.")
    print("[3/4] Browser will redirect to your registered URL (may show error — OK).")
    print("      Copy the FULL URL from the address bar.\n")
    pasted = input("Paste the redirected URL here: ").strip()

    parsed = urllib.parse.urlparse(pasted)
    query = urllib.parse.parse_qs(parsed.query)
    code_list = query.get("code")
    if not code_list and not pasted.startswith("http"):
        code = pasted
    elif code_list:
        code = code_list[0]
    else:
        sys.exit(f"\nNo 'code' parameter found in URL. Got:\n{pasted}")

    print(f"\nExtracted code (length {len(code)}, prefix {code[:8]}...)")
    print("\n[4/4] Exchanging code for tokens...")

    token_url = f"https://{mall_id}.cafe24api.com/api/v2/oauth/token"
    try:
        tokens = post_form(
            token_url,
            {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        sys.exit(f"\nToken exchange failed: HTTP {e.code}\n{body}")

    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]
    print("\n[OK] Tokens received.")
    print(f"     access_token  expires_at:         {tokens.get('expires_at', '?')}")
    print(f"     refresh_token expires_at:         {tokens.get('refresh_token_expires_at', '?')}")
    print(f"     scopes granted:                   {tokens.get('scopes', '?')}")

    save_refresh_token(ENV_PATH, refresh_token)
    print(f"     refresh_token saved to {ENV_PATH.name}")

    print("\n" + "=" * 60)
    print("Test API call: GET /api/v2/admin/products/count")
    print("=" * 60)
    status, body = http_get(
        f"https://{mall_id}.cafe24api.com/api/v2/admin/products/count",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
    )
    print(f"HTTP {status}")
    if isinstance(body, dict):
        print(json.dumps(body, ensure_ascii=False, indent=2))
    else:
        print(body)

    return 0 if status == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
