"""Upstream GitHub update checker and safe self-updater for aistudio-api oneclick.

Designed to be called by ``scripts/launcher.ps1`` (menu item 10) with zero
third-party dependencies beyond Python stdlib (plus optional ``git`` detection):

- ``check``: query upstream GitHub repository (default ``sitingge/aistudio-api-oneclick``),
  compare against local state (``.git`` HEAD > ``data/update_state.json`` > ``VERSION.txt``),
  and print structured JSON with ``has_update``, commits, and changed files.
- ``apply``: download the upstream branch zip (with proxy + mirror fallback),
  safely copy updated files while preserving user ``data/``, ``config.yaml``,
  ``.venv/``, ``dumps/``, and ``waa-signer/.deps/``, and record the applied commit.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_REPO = "sitingge/aistudio-api-oneclick"
DEFAULT_BRANCH = "save"
USER_AGENT = "aistudio-api-oneclick-updater/1.0"
GITHUB_MIRRORS: tuple[str, ...] = (
    "",
    "https://ghfast.top/",
    "https://ghproxy.net/",
)

# Paths relative to project root that must NEVER be overwritten during update
PRESERVED_TOP_LEVEL: frozenset[str] = frozenset(
    {
        "data",
        "dumps",
        ".venv",
        ".git",
        ".pytest_cache",
        ".ruff_cache",
        "config.yaml",
    }
)
PRESERVED_PREFIXES: tuple[str, ...] = (
    "data/",
    "dumps/",
    ".venv/",
    ".git/",
    "web/node_modules/",
    "waa-signer/.deps/",
)

# Text extensions whose CRLF/LF differences should NOT be treated as real content changes
TEXT_FILE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".vue",
        ".json",
        ".html",
        ".htm",
        ".css",
        ".scss",
        ".toml",
        ".yaml",
        ".yml",
        ".txt",
        ".md",
        ".ps1",
        ".bat",
        ".cmd",
        ".sh",
        ".cfg",
        ".ini",
        ".env",
        ".gitignore",
        ".gitattributes",
        ".dockerignore",
        ".repomixignore",
        ".svg",
        ".xml",
    }
)
TEXT_FILE_NAMES: frozenset[str] = frozenset(
    {
        "Dockerfile",
        "LICENSE",
        "NOTICE",
        ".gitignore",
        ".gitattributes",
        ".dockerignore",
        ".repomixignore",
        ".env.example",
    }
)


def _is_text_file(path: Path) -> bool:
    return path.suffix.lower() in TEXT_FILE_EXTENSIONS or path.name in TEXT_FILE_NAMES


def _files_have_same_content(src: Path, dst: Path) -> bool:
    """Compare src and dst bytes, ignoring pure CRLF vs LF line-ending differences for text files."""
    if not dst.is_file():
        return False
    try:
        src_bytes = src.read_bytes()
        dst_bytes = dst.read_bytes()
    except OSError:
        return False
    if src_bytes == dst_bytes:
        return True
    if _is_text_file(src) and b"\x00" not in src_bytes and b"\x00" not in dst_bytes:
        return src_bytes.replace(b"\r\n", b"\n") == dst_bytes.replace(b"\r\n", b"\n")
    return False


def _extract_pyproject_dependency_spec(path: Path) -> Any:
    """Extract only dependency declarations from pyproject.toml so version/tool edits don't trigger deps_updated."""
    if not path.is_file():
        return None
    try:
        import tomllib

        data = tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
        proj = data.get("project") if isinstance(data, dict) else {}
        if not isinstance(proj, dict):
            return None
        return {
            "requires-python": proj.get("requires-python"),
            "dependencies": proj.get("dependencies"),
            "optional-dependencies": proj.get("optional-dependencies"),
        }
    except Exception:
        # 解析失败时退回按文本内容比对
        try:
            return path.read_bytes().replace(b"\r\n", b"\n")
        except OSError:
            return None


def _pyproject_deps_changed(src: Path, dst: Path) -> bool:
    if not dst.is_file():
        return True
    return _extract_pyproject_dependency_spec(src) != _extract_pyproject_dependency_spec(dst)


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            with contextlib.suppress(Exception):
                stream.reconfigure(encoding="utf-8", errors="replace")


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _data_dir(root: Path) -> Path:
    env_dir = (os.getenv("AISTUDIO_DATA_DIR") or "").strip()
    if env_dir and root.resolve() == _project_root().resolve():
        return Path(env_dir)
    return root / "data"


def _state_file(root: Path) -> Path:
    return _data_dir(root) / "update_state.json"


def _detect_repo_and_branch(
    root: Path, repo_arg: str | None = None, branch_arg: str | None = None
) -> tuple[str, str]:
    repo = (repo_arg or os.getenv("AISTUDIO_UPDATE_REPO") or "").strip()
    branch = (branch_arg or os.getenv("AISTUDIO_UPDATE_BRANCH") or "").strip()

    if not repo and (root / ".git").exists():
        try:
            url = subprocess.check_output(
                ["git", "-C", str(root), "config", "--get", "remote.origin.url"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip()
            m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", url)
            if m:
                repo = m.group(1)
        except Exception:
            pass

    if not branch and (root / ".git").exists():
        try:
            b = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip()
            if b and b != "HEAD":
                branch = b
        except Exception:
            pass

    return repo or DEFAULT_REPO, branch or DEFAULT_BRANCH


def _parse_iso_ts(value: str | None) -> float | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp()
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt).astimezone()
            return dt.timestamp()
        except Exception:
            continue
    return None


def _format_local_time(iso_str: str | None) -> str:
    ts = _parse_iso_ts(iso_str)
    if ts is None:
        return str(iso_str or "")
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def read_app_version_metadata(root: Path) -> tuple[str, str]:
    """Read semantic app version from pyproject.toml and build summary from VERSION.txt."""
    app_version = ""
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            txt = pyproject.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'^\s*version\s*=\s*["\']([^"\']+)["\']', txt, re.M)
            if m:
                app_version = m.group(1).strip()
        except Exception:
            pass

    version_summary = ""
    ver_path = root / "VERSION.txt"
    if ver_path.is_file():
        try:
            txt = ver_path.read_text(encoding="utf-8", errors="replace")
            m_inc = re.search(r"(?:包含|说明|summary)\s*[:：]\s*(.+)", txt, re.I)
            if m_inc:
                version_summary = m_inc.group(1).strip()
        except Exception:
            pass

    return app_version or "0.1.0", version_summary


def read_local_version_info(root: Path) -> dict[str, Any]:
    """Read local commit SHA and build timestamp from .git, update_state.json, or VERSION.txt.

    When both ``.git`` and ``data/update_state.json`` exist (e.g. a user who ``git clone``d
    and later updated via menu item 10's zip overlay, which intentionally preserves ``.git``),
    pick whichever record is newer so applied updates are never shadowed by a stale ``.git`` HEAD.
    """
    app_version, version_summary = read_app_version_metadata(root)
    info: dict[str, Any] = {
        "app_version": app_version,
        "version_summary": version_summary,
        "commit_sha": "",
        "short_sha": "",
        "updated_at": "",
        "updated_ts": None,
        "source": "unknown",
    }

    git_info: dict[str, Any] | None = None
    if (root / ".git").exists():
        try:
            sha = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip()
            dt = subprocess.check_output(
                ["git", "-C", str(root), "show", "-s", "--format=%cI", "HEAD"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip()
            if sha:
                git_info = {
                    "app_version": app_version,
                    "version_summary": version_summary,
                    "commit_sha": sha.lower(),
                    "short_sha": sha[:7].lower(),
                    "updated_at": _format_local_time(dt),
                    "updated_ts": _parse_iso_ts(dt),
                    "source": "git",
                }
        except Exception:
            pass

    state_info: dict[str, Any] | None = None
    state_effective_ts: float | None = None
    st_path = _state_file(root)
    if st_path.is_file():
        try:
            data = json.loads(st_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("commit_sha"):
                sha = str(data["commit_sha"]).strip().lower()
                commit_ts = _parse_iso_ts(str(data.get("commit_date") or ""))
                applied_ts = _parse_iso_ts(str(data.get("applied_at") or ""))
                ts_candidates = [t for t in (commit_ts, applied_ts) if t is not None]
                state_effective_ts = max(ts_candidates) if ts_candidates else None
                state_info = {
                    "app_version": app_version,
                    "version_summary": version_summary,
                    "commit_sha": sha,
                    "short_sha": sha[:7],
                    "updated_at": str(data.get("commit_date_local") or data.get("applied_at") or ""),
                    "updated_ts": commit_ts or applied_ts,
                    "source": "update_state",
                }
        except Exception:
            pass

    if git_info is not None and state_info is not None:
        git_ts = git_info.get("updated_ts")
        if state_effective_ts is not None and (
            git_ts is None or state_effective_ts >= float(git_ts)
        ):
            return state_info
        return git_info
    if git_info is not None:
        return git_info
    if state_info is not None:
        return state_info

    # 3. VERSION.txt metadata (for freshly unpacked one-click packages)
    ver_path = root / "VERSION.txt"
    if ver_path.is_file():
        try:
            txt = ver_path.read_text(encoding="utf-8", errors="replace")
            m_sha = re.search(r"(?:提交|commit|sha)\s*[:：]\s*([0-9a-fA-F]{7,40})", txt, re.I)
            if m_sha:
                sha = m_sha.group(1).strip()
                info["commit_sha"] = sha
                info["short_sha"] = sha[:7]
                info["source"] = "version_txt"
            m_time = re.search(
                r"(?:构建时间|更新时间|build_time)\s*[:：]\s*([0-9T:\-\s/+Z]+)", txt, re.I
            )
            if m_time:
                raw_t = m_time.group(1).strip()
                info["updated_at"] = raw_t
                info["updated_ts"] = _parse_iso_ts(raw_t)
                if info["source"] == "unknown":
                    info["source"] = "version_txt"
        except Exception:
            pass

    # Fallback: latest mtime of src/aistudio_api/*.py (useful if VERSION.txt wasn't bumped)
    src_dir = root / "src" / "aistudio_api"
    if src_dir.is_dir():
        try:
            latest_mtime = max(
                (p.stat().st_mtime for p in src_dir.rglob("*.py")),
                default=0.0,
            )
            if latest_mtime > 0 and (
                info["updated_ts"] is None or latest_mtime > float(info["updated_ts"])
            ):
                info["updated_ts"] = latest_mtime
                info["updated_at"] = datetime.fromtimestamp(latest_mtime).astimezone().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
                if info["source"] == "unknown":
                    info["source"] = "file_mtime"
        except Exception:
            pass

    return info


def _build_opener(proxy_url: str | None = None) -> urllib.request.OpenerDirector:
    resolved_proxy = (
        proxy_url
        if proxy_url is not None
        else (
            os.getenv("AISTUDIO_PROXY")
            or os.getenv("HTTPS_PROXY")
            or os.getenv("https_proxy")
            or os.getenv("HTTP_PROXY")
            or os.getenv("http_proxy")
            or ""
        )
    ).strip()
    if resolved_proxy:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": resolved_proxy, "https": resolved_proxy})
        )
    return urllib.request.build_opener()


def _http_get_json(
    url: str, *, timeout: float = 8.0, proxy_url: str | None = None
) -> Any:
    opener = _build_opener(proxy_url)
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    token = (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _http_get_text(
    url: str, *, timeout: float = 8.0, proxy_url: str | None = None
) -> str:
    opener = _build_opener(proxy_url)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/atom+xml, application/xml, text/xml, */*",
        },
    )
    with opener.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_github_commits_atom(xml_text: str, *, limit: int = 10) -> list[dict[str, Any]]:
    """Parse GitHub's public commits/{branch}.atom feed into GitHub API commit shape."""
    root = ET.fromstring(xml_text)
    entries: list[dict[str, Any]] = []
    for elem in root:
        if not elem.tag.endswith("entry"):
            continue
        entry_id = ""
        link_href = ""
        title_text = ""
        content_text = ""
        updated_text = ""
        for child in elem:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "id" and child.text:
                entry_id = child.text.strip()
            elif tag == "link":
                href = (child.attrib.get("href") or "").strip()
                if href:
                    link_href = href
            elif tag == "title" and child.text:
                title_text = child.text.strip()
            elif tag == "content" and child.text:
                content_text = child.text
            elif tag == "updated" and child.text:
                updated_text = child.text.strip()

        sha = ""
        for candidate in (entry_id, link_href):
            m = re.search(r"(?:Commit/|/commit/)([0-9a-fA-F]{7,40})", candidate)
            if m:
                sha = m.group(1).lower()
                break
        if not sha:
            continue

        msg = ""
        if content_text:
            cleaned = re.sub(r"<[^>]+>", "", content_text)
            msg = html.unescape(cleaned).strip()
        if not msg:
            msg = html.unescape(title_text).strip()

        entries.append(
            {
                "sha": sha,
                "commit": {
                    "message": msg,
                    "committer": {"date": updated_text},
                },
            }
        )
        if len(entries) >= limit:
            break
    return entries


def _fetch_commits_via_atom(
    repo_name: str,
    branch_name: str,
    *,
    timeout: float = 8.0,
    proxy_url: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch commit list from github.com Atom feed (no 60/hr api.github.com rate limit)."""
    raw_url = f"https://github.com/{repo_name}/commits/{branch_name}.atom"
    last_err: Exception | None = None
    for prefix in GITHUB_MIRRORS:
        target = f"{prefix}{raw_url}" if prefix else raw_url
        try:
            xml_text = (
                _http_get_text(target, timeout=timeout, proxy_url=proxy_url)
                if proxy_url is not None
                else _http_get_text(target, timeout=timeout)
            )
            parsed = _parse_github_commits_atom(xml_text, limit=10)
            if parsed:
                return parsed
        except Exception as exc:
            last_err = exc
            continue
    if last_err is not None:
        raise last_err
    raise RuntimeError("Atom 订阅源未返回有效提交记录")


def _fetch_head_via_git_ls_remote(
    repo_name: str, branch_name: str, *, timeout: float = 8.0
) -> list[dict[str, Any]]:
    """Last-resort fallback: query remote branch HEAD SHA via git ls-remote (zero API quota)."""
    git_bin = shutil.which("git")
    if not git_bin:
        return []
    url = f"https://github.com/{repo_name}.git"
    out = subprocess.check_output(
        [git_bin, "ls-remote", "--heads", url, branch_name],
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=max(3.0, timeout),
    ).strip()
    for line in out.splitlines():
        parts = line.split()
        if parts and re.fullmatch(r"[0-9a-fA-F]{40}", parts[0]):
            return [
                {
                    "sha": parts[0].lower(),
                    "commit": {
                        "message": f"上游分支 {branch_name} 最新提交（git ls-remote）",
                        "committer": {"date": ""},
                    },
                }
            ]
    return []


def _http_download_bytes(
    url: str, *, timeout: float = 60.0, proxy_url: str | None = None
) -> bytes:
    opener = _build_opener(proxy_url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


def check_upstream_update(
    root: Path,
    *,
    repo: str | None = None,
    branch: str | None = None,
    timeout: float = 6.0,
    include_files: bool = True,
    proxy_url: str | None = None,
) -> dict[str, Any]:
    """Check upstream GitHub repository for newer commits and summarize changes."""
    repo_name, branch_name = _detect_repo_and_branch(root, repo, branch)
    local = read_local_version_info(root)
    app_version = str(local.get("app_version") or "0.1.0")
    version_summary = str(local.get("version_summary") or "")
    repo_url = f"https://github.com/{repo_name}/commits/{branch_name}"

    api_ok = False
    commits_raw: Any = None
    last_err: Exception | None = None
    try:
        commits_url = f"https://api.github.com/repos/{repo_name}/commits?sha={branch_name}&per_page=10"
        commits_raw = (
            _http_get_json(commits_url, timeout=timeout, proxy_url=proxy_url)
            if proxy_url is not None
            else _http_get_json(commits_url, timeout=timeout)
        )
        api_ok = isinstance(commits_raw, list) and bool(commits_raw)
    except Exception as exc:
        last_err = exc

    # GitHub API 触发 403 rate limit 或网络失败时，自动切换至无 API 限额的 Atom 订阅源（含镜像兜底）
    if not api_ok:
        try:
            commits_raw = (
                _fetch_commits_via_atom(
                    repo_name, branch_name, timeout=timeout, proxy_url=proxy_url
                )
                if proxy_url is not None
                else _fetch_commits_via_atom(repo_name, branch_name, timeout=timeout)
            )
        except Exception as atom_exc:
            try:
                commits_raw = _fetch_head_via_git_ls_remote(
                    repo_name, branch_name, timeout=timeout
                )
            except Exception:
                commits_raw = None
            if not commits_raw:
                detail = str(last_err or atom_exc)
                return {
                    "ok": False,
                    "has_update": False,
                    "app_version": app_version,
                    "version_summary": version_summary,
                    "repo": repo_name,
                    "branch": branch_name,
                    "repo_url": repo_url,
                    "local": local,
                    "error": f"无法连接上游仓库 ({repo_name}): {detail}",
                }

    if not isinstance(commits_raw, list) or not commits_raw:
        return {
            "ok": False,
            "has_update": False,
            "app_version": app_version,
            "version_summary": version_summary,
            "repo": repo_name,
            "branch": branch_name,
            "repo_url": repo_url,
            "local": local,
            "error": "上游仓库未返回有效提交记录",
        }

    latest = commits_raw[0]
    remote_sha = str(latest.get("sha") or "")
    remote_commit = latest.get("commit") if isinstance(latest.get("commit"), dict) else {}
    remote_committer = (
        remote_commit.get("committer")
        if isinstance(remote_commit.get("committer"), dict)
        else {}
    )
    remote_date_iso = str(remote_committer.get("date") or "")
    remote_ts = _parse_iso_ts(remote_date_iso)
    remote_msg_full = str(remote_commit.get("message") or "").strip()

    local_sha = str(local.get("commit_sha") or "").strip().lower()
    local_ts = local.get("updated_ts")

    has_update = False
    pending_commits: list[dict[str, str]] = []

    if local_sha:
        matched_idx: int | None = None
        for idx, item in enumerate(commits_raw):
            c_sha = str(item.get("sha") or "").strip().lower()
            if not c_sha:
                continue
            if c_sha == local_sha or c_sha.startswith(local_sha) or local_sha.startswith(c_sha[:7]):
                matched_idx = idx
                break
        if matched_idx == 0:
            has_update = False
        else:
            has_update = True
            slice_items = commits_raw[:matched_idx] if matched_idx is not None else commits_raw[:5]
            for item in slice_items:
                c_obj = item.get("commit") or {}
                c_dt = (c_obj.get("committer") or {}).get("date") or ""
                pending_commits.append(
                    {
                        "sha": str(item.get("sha") or "")[:7],
                        "date": _format_local_time(c_dt),
                        "message": str(c_obj.get("message") or "").strip(),
                    }
                )
    else:
        # Without a recorded SHA, compare remote commit timestamp vs local build/code mtime
        # (allow 180s grace so freshly synced local copies don't false-trigger).
        if remote_ts is not None and isinstance(local_ts, (int, float)):
            has_update = (remote_ts - float(local_ts)) > 180.0
        else:
            has_update = True
        for item in commits_raw[:5]:
            c_obj = item.get("commit") or {}
            c_dt = (c_obj.get("committer") or {}).get("date") or ""
            c_ts = _parse_iso_ts(c_dt)
            if (
                has_update
                and isinstance(local_ts, (int, float))
                and c_ts is not None
                and c_ts <= float(local_ts) + 180.0
            ):
                break
            pending_commits.append(
                {
                    "sha": str(item.get("sha") or "")[:7],
                    "date": _format_local_time(c_dt),
                    "message": str(c_obj.get("message") or "").strip(),
                }
            )
        if not pending_commits:
            pending_commits.append(
                {
                    "sha": remote_sha[:7],
                    "date": _format_local_time(remote_date_iso),
                    "message": remote_msg_full,
                }
            )

    changed_files: list[dict[str, str]] = []
    if include_files and api_ok and remote_sha:
        try:
            if local_sha and has_update:
                cmp_url = f"https://api.github.com/repos/{repo_name}/compare/{local_sha}...{remote_sha}"
                cmp_data = (
                    _http_get_json(cmp_url, timeout=timeout, proxy_url=proxy_url)
                    if proxy_url is not None
                    else _http_get_json(cmp_url, timeout=timeout)
                )
                raw_files = cmp_data.get("files") if isinstance(cmp_data, dict) else []
            else:
                det_url = f"https://api.github.com/repos/{repo_name}/commits/{remote_sha}"
                detail = (
                    _http_get_json(det_url, timeout=timeout, proxy_url=proxy_url)
                    if proxy_url is not None
                    else _http_get_json(det_url, timeout=timeout)
                )
                raw_files = detail.get("files") if isinstance(detail, dict) else []
            if isinstance(raw_files, list):
                for f in raw_files[:30]:
                    if isinstance(f, dict) and f.get("filename"):
                        changed_files.append(
                            {
                                "status": str(f.get("status") or "modified"),
                                "filename": str(f.get("filename")),
                            }
                        )
        except Exception:
            pass

    recent_commits: list[dict[str, str]] = []
    for item in commits_raw[:8]:
        c_obj = item.get("commit") if isinstance(item.get("commit"), dict) else {}
        c_committer = (
            c_obj.get("committer") if isinstance(c_obj.get("committer"), dict) else {}
        )
        c_dt = str(c_committer.get("date") or "")
        c_sha = str(item.get("sha") or "")
        if c_sha:
            recent_commits.append(
                {
                    "sha": c_sha[:7],
                    "date": _format_local_time(c_dt),
                    "message": str(c_obj.get("message") or "").strip(),
                }
            )

    return {
        "ok": True,
        "has_update": has_update,
        "app_version": app_version,
        "version_summary": version_summary,
        "repo": repo_name,
        "branch": branch_name,
        "repo_url": repo_url,
        "local": local,
        "remote": {
            "commit_sha": remote_sha,
            "short_sha": remote_sha[:7],
            "date_iso": remote_date_iso,
            "date_local": _format_local_time(remote_date_iso),
            "message": remote_msg_full,
        },
        "commits": pending_commits,
        "recent_commits": recent_commits,
        "changed_files": changed_files,
    }


def _should_preserve(rel_posix: str) -> bool:
    top = rel_posix.split("/", 1)[0]
    if top in PRESERVED_TOP_LEVEL:
        return True
    return any(rel_posix.startswith(prefix) for prefix in PRESERVED_PREFIXES)


def _download_archive(
    repo_name: str,
    branch_name: str,
    *,
    commit_sha: str = "",
    timeout: float = 90.0,
    proxy_url: str | None = None,
) -> bytes:
    base_urls: list[str] = []
    sha = commit_sha.strip()
    if re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        base_urls.append(f"https://github.com/{repo_name}/archive/{sha}.zip")
    base_urls.extend(
        [
            f"https://github.com/{repo_name}/archive/refs/heads/{branch_name}.zip",
            f"https://codeload.github.com/{repo_name}/zip/refs/heads/{branch_name}",
        ]
    )
    errors: list[str] = []
    for mirror in GITHUB_MIRRORS:
        for base_url in base_urls:
            if mirror and "codeload.github.com" in base_url:
                continue
            url = f"{mirror}{base_url}"
            try:
                data = (
                    _http_download_bytes(url, timeout=timeout, proxy_url=proxy_url)
                    if proxy_url is not None
                    else _http_download_bytes(url, timeout=timeout)
                )
                if data and data[:2] == b"PK":
                    return data
                errors.append(f"{url}: 响应不是有效的 ZIP 包")
            except Exception as exc:
                errors.append(f"{url}: {exc}")
    raise RuntimeError("下载上游更新包失败: " + " | ".join(errors[:3]))


def _save_update_state(root: Path, *, repo: str, branch: str, remote: dict[str, Any]) -> None:
    st_path = _state_file(root)
    st_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "repo": repo,
        "branch": branch,
        "commit_sha": remote.get("commit_sha") or "",
        "short_sha": remote.get("short_sha") or "",
        "commit_date": remote.get("date_iso") or "",
        "commit_date_local": remote.get("date_local") or "",
        "commit_message": remote.get("message") or "",
        "applied_at": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
    }
    tmp = st_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(st_path)


def apply_upstream_update(
    root: Path,
    *,
    repo: str | None = None,
    branch: str | None = None,
    archive_bytes: bytes | None = None,
    remote_override: dict[str, Any] | None = None,
    proxy_url: str | None = None,
) -> dict[str, Any]:
    """Download and safely overlay upstream files onto ``root`` while preserving user data."""
    repo_name, branch_name = _detect_repo_and_branch(root, repo, branch)

    if remote_override is not None:
        remote = dict(remote_override)
    else:
        check = check_upstream_update(
            root,
            repo=repo_name,
            branch=branch_name,
            timeout=10.0,
            include_files=False,
            proxy_url=proxy_url,
        )
        if not check.get("ok"):
            return {"ok": False, "error": check.get("error") or "检查上游更新失败"}
        remote = dict(check.get("remote") or {})

    raw_zip = (
        archive_bytes
        if archive_bytes is not None
        else _download_archive(
            repo_name,
            branch_name,
            commit_sha=str(remote.get("commit_sha") or ""),
            proxy_url=proxy_url,
        )
    )

    updated_files: list[str] = []
    unchanged_count = 0
    skipped_files: list[str] = []
    failed_files: list[str] = []
    extension_changed_files: list[str] = []
    deps_changed_files: list[str] = []
    extension_updated = False
    deps_updated = False

    with tempfile.TemporaryDirectory(prefix="aistudio_update_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            zf.extractall(tmp_path)

        # GitHub archives wrap everything inside a single top-level directory
        entries = list(tmp_path.iterdir())
        extract_root = entries[0] if len(entries) == 1 and entries[0].is_dir() else tmp_path

        # 若更新包包含新版前端编译产物，清理本地旧版带旧哈希/无哈希的残留静态资源
        new_static_assets_dir = extract_root / "src" / "aistudio_api" / "static" / "assets"
        dst_static_assets_dir = root / "src" / "aistudio_api" / "static" / "assets"
        if new_static_assets_dir.is_dir() and dst_static_assets_dir.is_dir():
            new_asset_names = {
                p.name for p in new_static_assets_dir.iterdir() if p.is_file()
            }
            for old_asset in dst_static_assets_dir.iterdir():
                if old_asset.is_file() and old_asset.name not in new_asset_names:
                    with contextlib.suppress(OSError):
                        old_asset.unlink()

        for src_file in extract_root.rglob("*"):
            if not src_file.is_file():
                continue
            rel = src_file.relative_to(extract_root)
            rel_posix = rel.as_posix()
            if _should_preserve(rel_posix):
                skipped_files.append(rel_posix)
                continue
            dst_file = root / rel
            if _files_have_same_content(src_file, dst_file):
                unchanged_count += 1
                continue
            # 在覆盖前精准判断 pyproject.toml 是否真的改动了依赖声明
            pyproject_dep_diff = (
                rel_posix == "pyproject.toml"
                and _pyproject_deps_changed(src_file, dst_file)
            )
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(src_file, dst_file)
                updated_files.append(rel_posix)
                if rel_posix.startswith(("extension/", "extension-firefox/")):
                    extension_updated = True
                    extension_changed_files.append(rel_posix)
                if rel_posix in ("requirements.txt", "uv.lock") or pyproject_dep_diff:
                    deps_updated = True
                    deps_changed_files.append(rel_posix)
            except PermissionError:
                failed_files.append(rel_posix)

    _save_update_state(root, repo=repo_name, branch=branch_name, remote=remote)
    return {
        "ok": True,
        "repo": repo_name,
        "branch": branch_name,
        "remote": remote,
        "updated_count": len(updated_files),
        "unchanged_count": unchanged_count,
        "skipped_count": len(skipped_files),
        "updated_files": updated_files[:30],
        "failed_files": failed_files,
        "extension_updated": extension_updated,
        "extension_changed_files": extension_changed_files,
        "deps_updated": deps_updated,
        "deps_changed_files": deps_changed_files,
    }


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    parser = argparse.ArgumentParser(description="aistudio-api upstream updater")
    parser.add_argument("action", choices=("check", "apply"))
    parser.add_argument("--root", default="", help="Project root directory")
    parser.add_argument("--repo", default="", help="GitHub owner/repo")
    parser.add_argument("--branch", default="", help="GitHub branch")
    parser.add_argument("--timeout", type=float, default=5.0, help="HTTP timeout in seconds")
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Skip extra compare/file-list API call (fast menu badge check)",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve() if args.root else _project_root()
    if args.action == "check":
        res = check_upstream_update(
            root,
            repo=args.repo or None,
            branch=args.branch or None,
            timeout=args.timeout,
            include_files=not args.fast,
        )
    else:
        res = apply_upstream_update(
            root,
            repo=args.repo or None,
            branch=args.branch or None,
        )
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
