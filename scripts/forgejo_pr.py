"""Forgejo pull request helper (`just pr`) for astra.

Replaces `gh pr create --fill`, `gh pr merge --auto --rebase`, and `gh pr status` against
the self-hosted Forgejo instance derived from `origin` (token read from ~/.config/forgejo/token).
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TOKEN_PATH = Path.home() / ".config" / "forgejo" / "token"
_SSH_REMOTE = re.compile(r"^(?:ssh://)?git@([^:/]+)(?::\d+)?[:/]([^/]+)/(.+?)(?:\.git)?$")
_HTTPS_REMOTE = re.compile(r"^https?://([^/]+)/([^/]+)/(.+?)(?:\.git)?$")

JsonObj = dict[str, object]


@dataclass(frozen=True)
class RepoRef:
    host: str
    owner: str
    name: str

    @property
    def api_path_prefix(self) -> str:
        return f"/api/v1/repos/{self.owner}/{self.name}"


def _git(*args: str) -> str:
    proc = subprocess.run(["git", *args], check=True, capture_output=True, text=True)
    return proc.stdout.strip()


def _detect_repo() -> RepoRef:
    url = _git("remote", "get-url", "origin")
    for pattern in (_SSH_REMOTE, _HTTPS_REMOTE):
        match = pattern.match(url)
        if match:
            return RepoRef(match.group(1), match.group(2), match.group(3))
    raise SystemExit(f"forgejo_pr: cannot parse origin remote URL: {url}")


def _read_token() -> str:
    if not TOKEN_PATH.is_file():
        raise SystemExit(
            f"forgejo_pr: missing {TOKEN_PATH} (run `just sync-forgejo-token` in /ruby/data/infra)"
        )
    token = TOKEN_PATH.read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit(f"forgejo_pr: {TOKEN_PATH} is empty")
    return token


def _api(
    repo: RepoRef,
    method: str,
    path: str,
    payload: JsonObj | None = None,
) -> tuple[int, object]:
    token = _read_token()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    conn = http.client.HTTPSConnection(repo.host, timeout=30)
    try:
        conn.request(method, f"{repo.api_path_prefix}{path}", body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            raise SystemExit(f"forgejo_pr: {method} {path} failed ({resp.status}): {raw}")
        return resp.status, json.loads(raw) if raw else None
    finally:
        conn.close()


def _as_dict(value: object, context: str) -> JsonObj:
    if not isinstance(value, dict):
        raise SystemExit(f"forgejo_pr: unexpected {context} response")
    return {str(k): v for k, v in value.items()}


def _current_branch() -> str:
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch in {"", "HEAD", "main"}:
        raise SystemExit(f"forgejo_pr: expected a feature branch, got {branch!r}")
    return branch


def _fill_from_commits(base: str) -> tuple[str, str]:
    subjects = _git("log", f"origin/{base}..HEAD", "--reverse", "--format=%s").splitlines()
    if not subjects:
        raise SystemExit(f"forgejo_pr: no commits ahead of origin/{base}")
    if len(subjects) == 1:
        body = _git("log", "-1", "--format=%b", "HEAD")
        return subjects[0], body
    bullet_list = "\n".join(f"- {line}" for line in subjects)
    return subjects[-1], bullet_list


def _find_open_pr(repo: RepoRef, branch: str) -> JsonObj | None:
    _, raw = _api(repo, "GET", "/pulls?state=open&limit=50")
    if not isinstance(raw, list):
        return None
    for item in raw:
        if not isinstance(item, dict):
            continue
        pr = _as_dict(item, "pull")
        head = pr.get("head")
        if isinstance(head, dict) and head.get("ref") == branch:
            return pr
    return None


def _resolve_pr(repo: RepoRef, number: int | None) -> JsonObj:
    if number is not None:
        _, raw = _api(repo, "GET", f"/pulls/{number}")
        return _as_dict(raw, f"pull #{number}")
    branch = _current_branch()
    pr = _find_open_pr(repo, branch)
    if pr is None:
        raise SystemExit(f"forgejo_pr: no open pull request found for branch {branch!r}")
    return pr


def _pr_number(pr: JsonObj) -> int:
    num = pr.get("number")
    if not isinstance(num, int):
        raise SystemExit("forgejo_pr: missing pull request number in response")
    return num


def _cmd_create(repo: RepoRef, args: argparse.Namespace) -> JsonObj:
    branch = _current_branch()
    existing = _find_open_pr(repo, branch)
    if existing is not None:
        print(f"PR #{_pr_number(existing)} already open: {existing.get('html_url')}")
        return existing

    default_title, default_body = _fill_from_commits(args.base)
    title = args.title or default_title
    body = args.body if args.body is not None else default_body
    _, raw = _api(
        repo,
        "POST",
        "/pulls",
        {"title": title, "body": body, "head": branch, "base": args.base},
    )
    pr = _as_dict(raw, "create pull")
    print(f"Created PR #{_pr_number(pr)}: {pr.get('html_url')}")
    return pr


def _cmd_merge(repo: RepoRef, pr_num: int | None, *, auto: bool, admin: bool) -> None:
    pr = _resolve_pr(repo, pr_num)
    num = _pr_number(pr)
    payload: JsonObj = {
        "Do": "rebase",
        "delete_branch_after_merge": True,
        "merge_when_checks_succeed": auto,
        "force_merge": admin,
    }
    status, _ = _api(repo, "POST", f"/pulls/{num}/merge", payload)
    if status == 201 or auto:
        print(f"Scheduled auto-rebase merge for PR #{num}: {pr.get('html_url')}")
    else:
        print(f"Merged PR #{num} (rebase): {pr.get('html_url')}")


def _cmd_status(repo: RepoRef, pr_num: int | None) -> None:
    pr = _resolve_pr(repo, pr_num)
    head = _as_dict(pr.get("head"), "pull head")
    sha = str(head.get("sha", ""))
    _, raw = _api(repo, "GET", f"/commits/{sha}/status")
    combined = _as_dict(raw, "commit status")
    print(
        f"PR #{_pr_number(pr)} [{pr.get('state')}] mergeable={pr.get('mergeable')} "
        f"head={sha[:8]} ({pr.get('html_url')})"
    )
    print(f"Combined status: {combined.get('state', 'unknown')}")
    statuses = combined.get("statuses")
    if isinstance(statuses, list):
        for item in statuses:
            if isinstance(item, dict):
                print(f"  - {item.get('context')}: {item.get('status')}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="just pr", description="Forgejo pull request helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Create a PR from the current branch")
    p_create.add_argument("--title", default=None)
    p_create.add_argument("--body", default=None)
    p_create.add_argument("--base", default="main")

    p_merge = sub.add_parser("merge", help="Rebase-merge a PR (use --auto to wait for ci-ok)")
    p_merge.add_argument("number", nargs="?", type=int, default=None)
    p_merge.add_argument("--auto", action="store_true")
    p_merge.add_argument("--admin", action="store_true")

    p_ship = sub.add_parser("ship", help="Create a PR and enable auto-rebase merge")
    p_ship.add_argument("--title", default=None)
    p_ship.add_argument("--body", default=None)
    p_ship.add_argument("--base", default="main")

    p_status = sub.add_parser("status", help="Show PR state and commit check statuses")
    p_status.add_argument("number", nargs="?", type=int, default=None)

    args = parser.parse_args(argv)
    repo = _detect_repo()

    if args.cmd == "create":
        _cmd_create(repo, args)
    elif args.cmd == "merge":
        _cmd_merge(repo, args.number, auto=args.auto, admin=args.admin)
    elif args.cmd == "ship":
        pr = _cmd_create(repo, args)
        _cmd_merge(repo, _pr_number(pr), auto=True, admin=False)
    elif args.cmd == "status":
        _cmd_status(repo, args.number)
    return 0


if __name__ == "__main__":
    sys.exit(main())
