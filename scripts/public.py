#!/usr/bin/env python3
"""The version of Chunktra that other people can use.

    make public-setup                       copy the documents, index them, build the website
    make public                             start it on this computer: http://localhost:8080
    make public URL=https://my-mac.ts.net   start it for a public address
    make public-invite                      print a sign-up code, for INVITE_ONLY=true
    make public-access EMAIL= ROLE=         change what somebody may see
    make public-accounts                    list the accounts
    make public-pack                        put the documents, index and website in one
                                            file, to run the site on another computer

Everything it uses is in data/public/: its own documents, index, accounts, logs
and reviews. The documents are the synthetic samples and the public CUAD
contracts. Nothing uploaded to your own copy is included.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = "data/public"
PORT = 8080
# These win over .env, so the public version never touches your own data
FIXED = {
    "REQUIRE_LOGIN": "true",
    "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "",
    "RAW_DIR": f"{HOME}/raw", "INDEX_DIR": f"{HOME}/index",
    "ACCOUNTS_FILE": f"{HOME}/accounts/accounts.db", "AUDIT_FILE": f"{HOME}/audit/audit.jsonl",
    "ERROR_FILE": f"{HOME}/logs/errors.log",
    "REVIEWS_DIR": f"{HOME}/reviews", "OUTBOX_DIR": f"{HOME}/outbox",
}
# used where .env sets no limit
LIMITS = {"questions_per_day": 50, "reviews_per_day": 5, "site_questions_per_day": 200,
          "site_reviews_per_day": 10, "sign_ups_per_day": 20}


def documents(raw: Path, samples: Path) -> list[Path]:
    """The samples, and the contracts filed with the SEC (their names carry an exhibit number).

    Only files directly in `raw`: uploads are kept in a folder below it.
    """
    return sorted(samples.glob("*.txt")) + sorted(
        p for p in raw.glob("*.pdf") if re.search(r"[_-]EX-?\d", p.name))


def setup() -> int:
    files = documents(ROOT / "data/raw", ROOT / "data/samples")
    target = ROOT / HOME / "raw"
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    for f in files:
        shutil.copy2(f, target / f.name)
    print(f"Copied {len(files)} documents to {HOME}/raw/")
    web = ROOT / "web"
    for command, folder in (([sys.executable, "scripts/ingest.py"], ROOT),
                            (["npm", "install", "--no-audit", "--no-fund"], web),
                            (["npm", "run", "build"], web)):
        if code := subprocess.run(command, cwd=folder).returncode:
            return code
    print("\nReady. Start it with: make public")
    return 0


def pack() -> int:
    """Only what the site shows. Never accounts, logs, reviews or .env."""
    parts = [f"{HOME}/raw", f"{HOME}/index", "web/out"]
    if missing := [p for p in parts if not (ROOT / p).is_dir()]:
        print(f"Missing: {', '.join(missing)}. Run: make public-setup", file=sys.stderr)
        return 1
    target = ROOT / HOME / "site.tgz"
    with tarfile.open(target, "w:gz") as tar:
        for part in parts:
            tar.add(ROOT / part, arcname=part)
    print(f"{HOME}/site.tgz ({target.stat().st_size / 1e6:.0f} MB)")
    return 0


def set_limits(settings) -> None:
    for name, value in LIMITS.items():
        if not getattr(settings, name):
            setattr(settings, name, value)


def run(url: str) -> int:
    os.environ["SITE_URL"] = url or f"http://localhost:{PORT}"
    import uvicorn

    from app.config import settings
    from app.public import NotSafe, build
    from app.retrieval import store
    set_limits(settings)
    try:
        app = build(ROOT / "web/out")
    except NotSafe as e:
        print(e, file=sys.stderr)
        return 1
    if not store.stats().get("chunks_indexed"):
        print("Nothing is indexed yet. Run: make public-setup", file=sys.stderr)
        return 1
    if shutil.which("caffeinate"):      # a Mac that falls asleep takes the site with it
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    print(f"Open {os.environ['SITE_URL']}")
    # this computer only, unless it is in a container behind another server
    host = os.environ.get("PUBLIC_HOST", "127.0.0.1")
    uvicorn.run(app, host=host, port=PORT, server_header=False, limit_concurrency=100)
    return 0


def main(argv: list[str]) -> int:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ.update(FIXED)
    if argv == ["setup"]:
        return setup()
    if argv == ["pack"]:
        return pack()
    if argv[:1] == ["run"] and len(argv) <= 2:
        return run(argv[1] if len(argv) == 2 else "")
    if argv[:1] and argv[0] in ("invite", "access", "list"):
        from app import accounts
        from app.config import settings
        if argv[0] == "invite" and not settings.invite_only:
            print("Anyone can sign up, so no code is needed. To need one, put INVITE_ONLY=true "
                  "in .env and restart.", file=sys.stderr)
            return 1
        return accounts.main(argv)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
