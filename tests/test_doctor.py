from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_pyproject_registers_top_level_cli():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert 'stata-code = "stata_code.cli:run_main"' in pyproject


def test_doctor_reports_ok_when_runtime_surface_is_available(monkeypatch):
    from stata_code import doctor

    monkeypatch.setattr(doctor, "_module_available", lambda _name: True)
    monkeypatch.setattr(doctor, "_first_existing_pystata_candidate", lambda: None)
    monkeypatch.setattr(doctor.shutil, "which", lambda name, path=None: f"/bin/{name}")
    monkeypatch.setattr(
        doctor,
        "pool_stata_info",
        lambda **_kwargs: {
            "version": "18.0",
            "edition": "mp",
            "backend": "pystata",
        },
    )

    report = doctor.run_doctor(include_user_configs=False)

    assert report.ok is True
    checks = {check.id: check for check in report.checks}
    assert checks["mcp_extra"].status == "ok"
    assert checks["kernel_extra"].status == "ok"
    assert checks["pystata_discovery"].status == "ok"
    assert checks["console_scripts"].status == "ok"
    assert checks["stata_probe"].summary.startswith("Stata initialized successfully")


def test_doctor_surfaces_degraded_environment_without_crashing(monkeypatch):
    from stata_code import doctor

    monkeypatch.setattr(doctor, "_module_available", lambda _name: False)
    monkeypatch.setattr(doctor, "_first_existing_pystata_candidate", lambda: None)
    monkeypatch.setattr(doctor, "_candidate_pystata_paths", lambda: ["/missing"])
    monkeypatch.setattr(doctor.shutil, "which", lambda _name, path=None: None)

    def fail_probe(**_kwargs):
        raise RuntimeError("no Stata license")

    monkeypatch.setattr(doctor, "pool_stata_info", fail_probe)

    report = doctor.run_doctor(include_user_configs=False)
    checks = {check.id: check for check in report.checks}

    assert report.ok is False
    assert checks["mcp_extra"].status == "warn"
    assert checks["kernel_extra"].status == "warn"
    assert checks["pystata_discovery"].status == "warn"
    assert checks["console_scripts"].status == "warn"
    assert checks["client_config"].status == "ok"
    assert checks["stata_probe"].status == "fail"
    assert "no Stata license" in (checks["stata_probe"].detail or "")


def test_doctor_can_skip_live_stata_probe(monkeypatch):
    from stata_code import doctor

    monkeypatch.setattr(doctor, "_module_available", lambda name: name != "pystata")
    monkeypatch.setattr(
        doctor,
        "_first_existing_pystata_candidate",
        lambda: "/Applications/Stata/utilities",
    )
    monkeypatch.setattr(doctor.shutil, "which", lambda name, path=None: f"/bin/{name}")

    def should_not_probe(**_kwargs):
        raise AssertionError("pool_stata_info should not be called")

    monkeypatch.setattr(doctor, "pool_stata_info", should_not_probe)

    report = doctor.run_doctor(probe_stata=False, include_user_configs=False)
    checks = {check.id: check for check in report.checks}

    assert report.ok is True
    assert checks["pystata_discovery"].status == "ok"
    assert checks["stata_probe"].status == "skip"


def test_doctor_json_renderer_is_stable(monkeypatch):
    from stata_code import doctor

    monkeypatch.setattr(doctor, "_module_available", lambda _name: True)
    monkeypatch.setattr(doctor.shutil, "which", lambda name, path=None: f"/bin/{name}")
    report = doctor.run_doctor(probe_stata=False, include_user_configs=False)

    payload = json.loads(doctor.format_json(report))

    assert payload["ok"] is True
    assert payload["counts"]["skip"] == 1
    assert [check["id"] for check in payload["checks"]][-1] == "stata_probe"


def test_doctor_reports_workspace_mcp_config(tmp_path, monkeypatch):
    from stata_code import doctor

    (tmp_path / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "stata-code": {
                        "command": "python",
                        "args": ["-m", "stata_code.mcp"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(doctor, "_module_available", lambda _name: True)
    monkeypatch.setattr(doctor.shutil, "which", lambda name, path=None: f"/bin/{name}")

    report = doctor.run_doctor(
        probe_stata=False,
        workspace=tmp_path,
        include_user_configs=False,
    )
    checks = {check.id: check for check in report.checks}

    assert checks["client_config"].status == "ok"
    assert "mention stata-code" in checks["client_config"].summary
    assert ".mcp.json=mentions-stata-code" in (checks["client_config"].detail or "")


def test_doctor_warns_on_invalid_workspace_mcp_config(tmp_path, monkeypatch):
    from stata_code import doctor

    cursor_dir = tmp_path / ".cursor"
    cursor_dir.mkdir()
    (cursor_dir / "mcp.json").write_text("{", encoding="utf-8")
    monkeypatch.setattr(doctor, "_module_available", lambda _name: True)
    monkeypatch.setattr(doctor.shutil, "which", lambda name, path=None: f"/bin/{name}")

    report = doctor.run_doctor(
        probe_stata=False,
        workspace=tmp_path,
        include_user_configs=False,
    )
    checks = {check.id: check for check in report.checks}

    assert report.ok is True
    assert checks["client_config"].status == "warn"
    assert "could not be read as JSON" in checks["client_config"].summary
    assert ".cursor/mcp.json=invalid-json" in (checks["client_config"].detail or "")


def test_cli_doctor_json_exit_code(monkeypatch, capsys):
    from stata_code import cli, doctor

    report = doctor.DoctorReport(
        ok=True,
        checks=[
            doctor.DiagnosticCheck(
                id="package",
                status="ok",
                summary="ok",
            )
        ],
    )
    monkeypatch.setattr(cli, "run_doctor", lambda **_kwargs: report)

    rc = cli.main(["doctor", "--json", "--no-stata-probe"])
    out = capsys.readouterr().out

    assert rc == 0
    assert json.loads(out)["ok"] is True


def test_cli_doctor_passes_workspace_and_config_scan_options(
    tmp_path,
    monkeypatch,
    capsys,
):
    from stata_code import cli, doctor

    captured: dict[str, object] = {}
    report = doctor.DoctorReport(
        ok=True,
        checks=[
            doctor.DiagnosticCheck(
                id="package",
                status="ok",
                summary="ok",
            )
        ],
    )

    def fake_run_doctor(**kwargs):
        captured.update(kwargs)
        return report

    monkeypatch.setattr(cli, "run_doctor", fake_run_doctor)

    rc = cli.main(
        [
            "doctor",
            "--workspace",
            str(tmp_path),
            "--no-user-config-scan",
            "--no-stata-probe",
        ]
    )
    capsys.readouterr()

    assert rc == 0
    assert captured["workspace"] == str(tmp_path)
    assert captured["include_user_configs"] is False
    assert captured["probe_stata"] is False


def test_cli_verify_alias_returns_failure(monkeypatch, capsys):
    from stata_code import cli, doctor

    report = doctor.DoctorReport(
        ok=False,
        checks=[
            doctor.DiagnosticCheck(
                id="stata_probe",
                status="fail",
                summary="failed",
            )
        ],
    )
    monkeypatch.setattr(cli, "run_doctor", lambda **_kwargs: report)

    rc = cli.main(["verify", "--no-stata-probe"])
    out = capsys.readouterr().out

    assert rc == 1
    assert "stata-code doctor" in out
    assert "[FAIL] stata_probe" in out


# ─────────────────────────────────────────────────────────────────────────────
# client configs whose command the client cannot start
# ─────────────────────────────────────────────────────────────────────────────

_HOMEBREW = "/opt/homebrew/bin"


def _client_config(monkeypatch, tmp_path, claude_json, *, on_path=True, platform="darwin"):
    """Run the client-config check against a fake home holding ~/.claude.json."""
    from stata_code import doctor

    home = tmp_path / "home"
    workspace = tmp_path / "work"
    home.mkdir()
    workspace.mkdir()
    (home / ".claude.json").write_text(json.dumps(claude_json(workspace)), encoding="utf-8")

    def which(name, path=None):
        dirs = path.split(":") if path else ([_HOMEBREW] if on_path else ["/usr/bin"])
        return f"{_HOMEBREW}/{name}" if _HOMEBREW in dirs else None

    monkeypatch.setattr(doctor.Path, "home", lambda: home)
    monkeypatch.setattr(doctor.shutil, "which", which)
    monkeypatch.setattr(doctor.sys, "platform", platform)
    monkeypatch.setattr(
        doctor, "resolve_server_command", lambda: [f"{_HOMEBREW}/stata-code-mcp"]
    )
    return doctor._client_config_check(workspace=workspace, include_user_configs=True)


posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX paths and quoting")


@posix_only
def test_doctor_reads_claude_json_and_gives_the_fix(tmp_path, monkeypatch):
    check = _client_config(
        monkeypatch,
        tmp_path,
        lambda _: {"mcpServers": {"stata-code": {"command": "stata-code-mcp", "args": []}}},
        on_path=False,
    )
    assert check.status == "warn"
    assert "not on PATH" in check.summary
    assert check.hint == (
        "Run: claude mcp remove stata-code --scope user && "
        "claude mcp add stata-code --scope user -- /opt/homebrew/bin/stata-code-mcp"
    )


@posix_only
def test_doctor_warns_when_only_the_shell_finds_the_command(tmp_path, monkeypatch):
    # The command works in the terminal that runs doctor, but a macOS app
    # started from the Dock has no Homebrew on its PATH.
    entry = {"mcpServers": {"stata-code": {"command": "stata-code-mcp"}}}
    check = _client_config(monkeypatch, tmp_path, lambda _: entry)
    assert check.status == "warn"
    assert "started from the Dock" in check.summary


@posix_only
def test_doctor_accepts_a_bare_command_on_path_elsewhere(tmp_path, monkeypatch):
    entry = {"mcpServers": {"stata-code": {"command": "stata-code-mcp"}}}
    check = _client_config(monkeypatch, tmp_path, lambda _: entry, platform="linux")
    assert check.status == "ok"


@posix_only
def test_doctor_keeps_uvx_arguments_in_the_fix(tmp_path, monkeypatch):
    args = ["--from", "stata-code[mcp]", "stata-code-mcp"]
    check = _client_config(
        monkeypatch,
        tmp_path,
        lambda ws: {
            "projects": {str(ws): {"mcpServers": {"stata": {"command": "uvx", "args": args}}}}
        },
    )
    assert check.status == "warn"
    assert (check.hint or "").endswith(
        "claude mcp add stata --scope local -- "
        "/opt/homebrew/bin/uvx --from 'stata-code[mcp]' stata-code-mcp"
    )


@posix_only
def test_doctor_does_not_suggest_a_command_that_drops_env(tmp_path, monkeypatch):
    # `claude mcp remove` + `add` would lose the entry's env block.
    entry = {"command": "stata-code-mcp", "env": {"STATA_CODE_STATA_CLI": "secret"}}
    check = _client_config(
        monkeypatch, tmp_path, lambda _: {"mcpServers": {"stata-code": entry}}
    )
    assert "claude mcp" not in (check.hint or "")
    assert "/opt/homebrew/bin/stata-code-mcp" in (check.hint or "")
    assert "secret" not in str(check)


@posix_only
def test_doctor_warns_when_the_configured_path_is_gone(tmp_path, monkeypatch):
    gone = str(tmp_path / "old-venv" / "bin" / "stata-code-mcp")
    check = _client_config(
        monkeypatch, tmp_path, lambda _: {"mcpServers": {"stata-code": {"command": gone}}}
    )
    assert check.status == "warn"
    assert "does not exist" in check.summary


@posix_only
def test_doctor_accepts_a_full_path_that_exists(tmp_path, monkeypatch):
    server = tmp_path / "stata-code-mcp"
    server.touch()
    check = _client_config(
        monkeypatch,
        tmp_path,
        lambda _: {"mcpServers": {"stata-code": {"command": str(server)}}},
        on_path=False,
    )
    assert check.status == "ok"


@posix_only
def test_doctor_ignores_a_project_path_that_only_mentions_stata_code(tmp_path, monkeypatch):
    # ~/.claude.json lists every project directory, including a stata-code clone.
    check = _client_config(
        monkeypatch, tmp_path, lambda _: {"projects": {"/src/stata-code": {"mcpServers": {}}}}
    )
    assert "none mention stata-code" in check.summary
