#!/usr/bin/env python3
"""Verify that every release version literal is aligned."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return ROOT.joinpath(rel).read_text(encoding="utf-8")


def _extract(rel: str, pattern: str) -> str:
    match = re.search(pattern, _read(rel), re.MULTILINE)
    if match is None:
        raise RuntimeError(f"could not find version in {rel}")
    return match.group(1)


def _tag_version(tag: str) -> str:
    for prefix in ("vscode-v", "v"):
        if tag.startswith(prefix):
            return tag[len(prefix):]
    raise RuntimeError(f"tag must start with v or vscode-v, got {tag!r}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check Python, MCP, VS Code, and plugin version literals."
    )
    parser.add_argument(
        "--tag",
        help="Optional Git tag to compare against, e.g. vX.Y.Z or vscode-vX.Y.Z.",
    )
    args = parser.parse_args()

    vscode_lock = json.loads(_read("vscode/package-lock.json"))
    plugin_manifest = json.loads(_read(".claude-plugin/plugin.json"))
    marketplace_manifest = json.loads(_read(".claude-plugin/marketplace.json"))

    versions = {
        "pyproject.toml": _extract(
            "pyproject.toml", r'(?m)^\s*version\s*=\s*"([^"]+)"'
        ),
        "stata_code/__init__.py": _extract(
            "stata_code/__init__.py", r'(?m)^__version__\s*=\s*"([^"]+)"'
        ),
        "stata_code/mcp/server.py": _extract(
            "stata_code/mcp/server.py", r'(?m)^__version__\s*=\s*"([^"]+)"'
        ),
        "vscode/package.json": json.loads(_read("vscode/package.json"))["version"],
        "vscode/package-lock.json": vscode_lock["version"],
        "vscode/package-lock.json packages['']": vscode_lock["packages"][""]["version"],
        ".claude-plugin/plugin.json": plugin_manifest["version"],
        ".claude-plugin/marketplace.json metadata": marketplace_manifest["metadata"][
            "version"
        ],
    }
    # MCP Registry manifest (published with `mcp-publisher publish`).
    if ROOT.joinpath("server.json").exists():
        server_manifest = json.loads(_read("server.json"))
        versions["server.json"] = server_manifest["version"]
        for idx, package in enumerate(server_manifest.get("packages", [])):
            versions[f"server.json packages[{idx}]"] = package["version"]
    for idx, plugin in enumerate(marketplace_manifest.get("plugins", [])):
        if isinstance(plugin, dict) and "version" in plugin:
            versions[f".claude-plugin/marketplace.json plugins[{idx}]"] = plugin[
                "version"
            ]

    # mcpClient.ts used to carry a literal version; we now resolve it at
    # build time via ``import { version } from "../package.json"``. If the
    # import is present, there is no separate sync site. If someone later
    # reverts to a literal, parse it back so the alignment check still
    # catches drift.
    #
    # KNOWN LIMITATION: when the import is present this script does NOT
    # also scan the file for a stray hardcoded literal alongside the
    # import (e.g. a merge-conflict artifact). The check is import-OR-
    # literal, not import-AND-no-stray-literal. The Python sync sites
    # don't have that escape hatch — they're always literal-checked.
    # If this asymmetry ever causes a bad release, tighten by failing
    # whenever BOTH the import and a literal handshake string co-exist.
    mcp_client_src = _read("vscode/src/mcpClient.ts")
    if 'from "../package.json"' not in mcp_client_src:
        match = re.search(
            r'\{\s*name:\s*"stata-code-vscode",\s*version:\s*"([^"]+)"\s*\}',
            mcp_client_src,
        )
        if match is None:
            raise RuntimeError(
                "vscode/src/mcpClient.ts no longer imports the version from "
                "../package.json AND does not declare a literal — restore "
                "either form."
            )
        versions["vscode/src/mcpClient.ts"] = match.group(1)

    unique = sorted(set(versions.values()))
    ok = len(unique) == 1
    expected = unique[0] if ok else None

    if args.tag:
        tag_version = _tag_version(args.tag)
        if expected != tag_version:
            ok = False
            versions[f"tag:{args.tag}"] = tag_version

    if ok:
        print(f"ok: all release versions are {expected}")
        return 0

    print("version mismatch:", file=sys.stderr)
    for source, version in versions.items():
        print(f"  {source}: {version}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
