from __future__ import annotations

import ast
import os
import stat
import subprocess
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from holon_coherence.cli import main
from holon_coherence.commands.start import ensure_proxy_running, wait_for_proxy_ready
from holon_coherence.container.lifecycle import (
    CA_CERT_FILENAME,
    CA_PEM_FILENAME,
    ProxyLifecycle,
    ProxyLifecycleConfig,
    get_container_name,
    is_in_container,
    is_start_passive,
)
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR
from holon_coherence.settings import CoherenceSettings

LIFECYCLE = "holon_coherence.container.lifecycle"


def _config(tmp_path: Path, **overrides: object) -> ProxyLifecycleConfig:
    dirs = {
        "ca_dir": str(tmp_path / "proxy-ca"),
        "cache_dir": str(tmp_path / "cache"),
        "logs_dir": str(tmp_path / "logs"),
    }
    return ProxyLifecycleConfig(**{**dirs, **overrides})  # type: ignore[arg-type]


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


class TestProxyLifecycleCA:
    def test_creates_private_directories(self, tmp_path: Path) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path))
        with patch(f"{LIFECYCLE}.generate_root_ca"):
            lifecycle.ensure_ca()
        for name in ("proxy-ca", "cache", "logs"):
            assert (tmp_path / name).is_dir()
            assert _mode(tmp_path / name) == 0o700

    def test_enforces_restrictive_permissions_even_when_world_accessible_requested(self, tmp_path: Path) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path, world_accessible_mounts=True))
        ca_dir = tmp_path / "proxy-ca"
        cache_dir = tmp_path / "cache"
        logs_dir = tmp_path / "logs"
        for directory in (ca_dir, cache_dir, logs_dir):
            directory.mkdir()
            os.chmod(directory, 0o777)
        (ca_dir / CA_CERT_FILENAME).write_text("cert")
        (ca_dir / CA_PEM_FILENAME).write_text("pem")
        (ca_dir / "holon-root-ca.key").write_text("key")
        os.chmod(ca_dir / CA_PEM_FILENAME, 0o666)
        os.chmod(ca_dir / "holon-root-ca.key", 0o666)
        lifecycle.ensure_ca()
        assert _mode(ca_dir) == 0o700
        assert _mode(cache_dir) == 0o700
        assert _mode(logs_dir) == 0o700
        assert _mode(ca_dir / CA_PEM_FILENAME) == 0o600
        assert _mode(ca_dir / "holon-root-ca.key") == 0o600

    def test_skips_generation_when_ca_files_exist(self, tmp_path: Path) -> None:
        ca_dir = tmp_path / "proxy-ca"
        ca_dir.mkdir()
        (ca_dir / CA_CERT_FILENAME).write_text("cert")
        (ca_dir / CA_PEM_FILENAME).write_text("pem")
        with patch(f"{LIFECYCLE}.generate_root_ca") as mock_gen:
            cert, pem = ProxyLifecycle(_config(tmp_path)).ensure_ca()
        mock_gen.assert_not_called()
        assert cert == str(ca_dir / CA_CERT_FILENAME)
        assert pem == str(ca_dir / CA_PEM_FILENAME)

    def test_generates_ca_when_files_missing(self, tmp_path: Path) -> None:
        ca_dir = tmp_path / "proxy-ca"
        ca_dir.mkdir()
        cert_only_without_pem_key = ca_dir / CA_CERT_FILENAME
        cert_only_without_pem_key.write_text("cert")
        with patch(f"{LIFECYCLE}.generate_root_ca") as mock_gen:
            ProxyLifecycle(_config(tmp_path)).ensure_ca()
        mock_gen.assert_called_once_with(output_dir=str(ca_dir))

    def test_ca_dir_override(self, tmp_path: Path) -> None:
        other = tmp_path / "other-ca"
        with patch(f"{LIFECYCLE}.generate_root_ca") as mock_gen:
            cert, _pem = ProxyLifecycle(_config(tmp_path, ca_dir=str(other))).ensure_ca()
        mock_gen.assert_called_once_with(output_dir=str(other))
        assert cert == str(other / CA_CERT_FILENAME)

    def test_generation_failure_is_not_fatal(self, tmp_path: Path) -> None:
        with patch(f"{LIFECYCLE}.generate_root_ca", side_effect=RuntimeError("no openssl")):
            cert, _pem = ProxyLifecycle(_config(tmp_path)).ensure_ca()
        assert cert.endswith(CA_CERT_FILENAME)


class TestProxyLifecycleWaitUntilReady:
    def test_immediate_200(self) -> None:
        with (
            patch(f"{LIFECYCLE}.is_container_running", return_value=True),
            patch(f"{LIFECYCLE}._urlopen_no_proxy", return_value=MagicMock(status=200)) as mock_open,
            patch("time.sleep") as mock_sleep,
        ):
            assert ProxyLifecycle(ProxyLifecycleConfig(port=9191)).wait_until_ready() is True
        assert mock_open.call_args[0][0].full_url == "http://127.0.0.1:9191/holon/api/metrics"
        mock_sleep.assert_not_called()

    def test_fails_fast_when_container_stops(self) -> None:
        with (
            patch(f"{LIFECYCLE}.is_container_running", side_effect=[True, False]) as mock_running,
            patch(f"{LIFECYCLE}._urlopen_no_proxy", side_effect=urllib.error.URLError(ConnectionRefusedError())),
            patch("time.sleep"),
        ):
            assert ProxyLifecycle(ProxyLifecycleConfig(container_name="box")).wait_until_ready() is False
        assert mock_running.call_args_list[0][0][0] == "box"

    def test_retries_transient_errors_until_deadline(self) -> None:
        clock = [0.0]
        fake_time = MagicMock()
        fake_time.monotonic.side_effect = lambda: clock[0]
        fake_time.sleep.side_effect = lambda s: clock.__setitem__(0, clock[0] + s)
        with (
            patch(f"{LIFECYCLE}.is_container_running", return_value=True),
            patch(
                f"{LIFECYCLE}._urlopen_no_proxy", side_effect=urllib.error.URLError(ConnectionRefusedError())
            ) as mock_open,
            patch(f"{LIFECYCLE}.time", fake_time),
        ):
            assert ProxyLifecycle().wait_until_ready(timeout_seconds=1.0, poll_interval=0.25) is False
        assert mock_open.call_count == 4
        assert fake_time.sleep.call_count == 4

    def test_retry_then_success(self) -> None:
        responses = [urllib.error.URLError(ConnectionRefusedError()), MagicMock(status=200)]
        with (
            patch(f"{LIFECYCLE}.is_container_running", return_value=True),
            patch(f"{LIFECYCLE}._urlopen_no_proxy", side_effect=responses),
            patch("time.sleep") as mock_sleep,
        ):
            assert ProxyLifecycle().wait_until_ready() is True
        assert mock_sleep.call_count == 1


class TestProxyLifecycleStart:
    def test_docker_unavailable_exits(self, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(False, "Error: Docker daemon is not running.")),
            pytest.raises(SystemExit) as exc_info,
        ):
            ProxyLifecycle().start()
        assert exc_info.value.code == 1
        assert "Docker daemon is not running" in capsys.readouterr().err

    def test_launches_fresh_container(self, tmp_path: Path) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path, port=9292, container_name="box", host_local_spec="localhost:8081"))
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=False),
            patch(f"{LIFECYCLE}.is_container_running", return_value=False),
            patch(f"{LIFECYCLE}.generate_root_ca"),
            patch("holon_coherence.container.lifecycle.ensure_docker_image") as mock_image,
            patch("subprocess.run", return_value=MagicMock(returncode=0)) as mock_run,
            patch.object(ProxyLifecycle, "wait_until_ready", return_value=True),
        ):
            assert lifecycle.start() is True
        mock_image.assert_called_once_with("holon-coherence:latest", rebuild=False)
        assert mock_run.call_args_list[0][0][0] == ["docker", "rm", "-f", "box"]
        docker_cmd = mock_run.call_args_list[1][0][0]
        assert docker_cmd[:4] == ["docker", "run", "-d", "--init"]
        assert "127.0.0.1:9292:8080" in docker_cmd
        assert f"{tmp_path / 'proxy-ca'}:/home/mitmproxy/.mitmproxy" in docker_cmd
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:8081" in docker_cmd
        assert "HOLON_PROXY_PORT=9292" in docker_cmd
        assert docker_cmd[-4:] == ["holon-coherence:latest", "start", "--port", "8080"]

    def test_docker_run_passes_host_uid_gid_on_linux(self, tmp_path: Path) -> None:
        from holon_coherence.container.lifecycle import _build_docker_run_args

        config = _config(tmp_path)
        with (
            patch(f"{LIFECYCLE}.sys.platform", "linux"),
            patch(f"{LIFECYCLE}.os.getuid", return_value=1001, create=True),
            patch(f"{LIFECYCLE}.os.getgid", return_value=127, create=True),
        ):
            cmd = _build_docker_run_args(config, 8080, None)
        user_idx = cmd.index("--user")
        assert cmd[user_idx + 1] == "1001:127"
        assert "HOME=/home/mitmproxy" in cmd

    def test_docker_run_omits_user_flag_on_non_linux(self, tmp_path: Path) -> None:
        from holon_coherence.container.lifecycle import _build_docker_run_args

        config = _config(tmp_path)
        with patch(f"{LIFECYCLE}.sys.platform", "darwin"):
            cmd = _build_docker_run_args(config, 8080, None)
        assert "--user" not in cmd
        assert "HOME=/home/mitmproxy" not in cmd

    def test_reuses_healthy_bound_container(self) -> None:
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=True),
            patch(f"{LIFECYCLE}.is_container_running", return_value=True),
            patch(f"{LIFECYCLE}.is_container_bound_to_port", return_value=True),
            patch("subprocess.run") as mock_run,
        ):
            assert ProxyLifecycle().start() is False
        mock_run.assert_not_called()

    def test_port_held_by_foreign_process_exits(self, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=True),
            patch(f"{LIFECYCLE}.is_container_running", return_value=False),
            pytest.raises(SystemExit) as exc_info,
        ):
            ProxyLifecycle(ProxyLifecycleConfig(port=9393)).start()
        assert exc_info.value.code == 1
        assert "Port 9393 is already in use by another process" in capsys.readouterr().err

    def test_named_container_on_other_port_names_it(self, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=False),
            patch(f"{LIFECYCLE}.is_container_running", return_value=True),
            patch(f"{LIFECYCLE}.is_container_bound_to_port", return_value=False),
            pytest.raises(SystemExit),
        ):
            ProxyLifecycle(ProxyLifecycleConfig(port=9494, container_name="box")).start()
        assert "proxy container 'box' is already running on a different port" in capsys.readouterr().err

    def test_recreates_container_missing_host_local_target(self, tmp_path: Path) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081"))
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", side_effect=[True, False, False]),
            patch(f"{LIFECYCLE}.is_container_running", return_value=True),
            patch(f"{LIFECYCLE}.is_container_bound_to_port", return_value=True),
            patch(f"{LIFECYCLE}.container_host_local_spec", return_value="localhost:11434"),
            patch(f"{LIFECYCLE}.generate_root_ca"),
            patch("holon_coherence.container.lifecycle.ensure_docker_image"),
            patch.object(ProxyLifecycle, "stop") as mock_stop,
            patch("subprocess.run", return_value=MagicMock(returncode=0)) as mock_run,
            patch.object(ProxyLifecycle, "wait_until_ready", return_value=True),
        ):
            assert lifecycle.start() is False
        mock_stop.assert_called_once_with("holon-coherence-proxy")
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:11434,localhost:8081" in mock_run.call_args_list[-1][0][0]
        assert lifecycle.config.host_local_spec == "localhost:11434,localhost:8081"

    def test_mismatch_reused_when_recreation_disabled(self) -> None:
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=True),
            patch(f"{LIFECYCLE}.is_container_running", return_value=True),
            patch(f"{LIFECYCLE}.is_container_bound_to_port", return_value=True),
            patch(f"{LIFECYCLE}.container_host_local_spec", return_value="localhost:11434"),
            patch.object(ProxyLifecycle, "stop") as mock_stop,
        ):
            lifecycle = ProxyLifecycle(ProxyLifecycleConfig(host_local_spec="localhost:8081"))
            assert lifecycle.start(recreate_if_mismatch=False) is False
        mock_stop.assert_not_called()

    def test_docker_run_failure_exits_with_its_code(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=False),
            patch(f"{LIFECYCLE}.is_container_running", return_value=False),
            patch(f"{LIFECYCLE}.generate_root_ca"),
            patch("holon_coherence.container.lifecycle.ensure_docker_image"),
            patch("subprocess.run", side_effect=[MagicMock(returncode=0), MagicMock(returncode=125, stderr="boom\n")]),
            pytest.raises(SystemExit) as exc_info,
        ):
            ProxyLifecycle(_config(tmp_path)).start()
        assert exc_info.value.code == 125
        assert "Error starting proxy container: boom" in capsys.readouterr().err

    def test_unready_container_dumps_logs_and_is_removed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        logs = MagicMock(returncode=0, stdout="addon loaded\n", stderr="Traceback: bind failed\n")
        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=False),
            patch(f"{LIFECYCLE}.is_container_running", return_value=False),
            patch(f"{LIFECYCLE}.generate_root_ca"),
            patch("holon_coherence.container.lifecycle.ensure_docker_image"),
            patch("subprocess.run", side_effect=[MagicMock(returncode=0), MagicMock(returncode=0), logs]),
            patch.object(ProxyLifecycle, "wait_until_ready", return_value=False),
            patch.object(ProxyLifecycle, "stop") as mock_stop,
            pytest.raises(SystemExit) as exc_info,
        ):
            ProxyLifecycle(_config(tmp_path, container_name="box")).start()
        assert exc_info.value.code == 1
        mock_stop.assert_called_once_with("box")
        err = capsys.readouterr().err
        assert "did not become ready" in err
        assert "addon loaded" in err
        assert "Traceback: bind failed" in err

    def test_start_passes_web_password_via_private_env_file(self, tmp_path: Path) -> None:
        lifecycle = ProxyLifecycle(
            _config(tmp_path, port=9292, web_port=8091, web_password="start-secret-tok", container_name="box")
        )
        observed: dict[str, object] = {}

        def fake_run(cmd: list[str], *args: object, **kwargs: object) -> MagicMock:
            if cmd[:2] == ["docker", "run"]:
                observed["cmd"] = list(cmd)
                env_file = Path(cmd[cmd.index("--env-file") + 1])
                observed["env_file"] = env_file
                observed["mode"] = _mode(env_file)
                observed["content"] = env_file.read_text(encoding="utf-8")
            return MagicMock(returncode=0)

        with (
            patch(f"{LIFECYCLE}.check_docker_daemon", return_value=(True, "")),
            patch(f"{LIFECYCLE}.is_port_in_use", return_value=False),
            patch(f"{LIFECYCLE}.is_container_running", return_value=False),
            patch(f"{LIFECYCLE}.generate_root_ca"),
            patch("holon_coherence.container.lifecycle.ensure_docker_image"),
            patch("subprocess.run", side_effect=fake_run),
            patch.object(ProxyLifecycle, "wait_until_ready", return_value=True),
        ):
            assert lifecycle.start() is True

        docker_cmd = observed["cmd"]
        assert isinstance(docker_cmd, list)
        assert "--env-file" in docker_cmd
        assert "HOLON_COHERENCE_WEB_PASSWORD=start-secret-tok" not in docker_cmd
        assert not any("start-secret-tok" in arg for arg in docker_cmd)
        assert observed["mode"] == 0o600
        assert observed["content"] == "HOLON_COHERENCE_WEB_PASSWORD=start-secret-tok\n"
        env_file = observed["env_file"]
        assert isinstance(env_file, Path)
        assert not env_file.exists()


class TestProxyLifecycleLaunchAndServe:
    def test_launch_attached_with_inspector(self, tmp_path: Path) -> None:
        config = _config(tmp_path, port=8080, web_port=8090, web_password="tok", detach=False, passive=True)
        observed: dict[str, object] = {}

        def fake_run(cmd: list[str], *args: object, **kwargs: object) -> MagicMock:
            observed["cmd"] = list(cmd)
            env_file = Path(cmd[cmd.index("--env-file") + 1])
            observed["env_file"] = env_file
            observed["mode"] = _mode(env_file)
            observed["content"] = env_file.read_text(encoding="utf-8")
            return MagicMock(returncode=0)

        with patch("subprocess.run", side_effect=fake_run):
            ProxyLifecycle(config).launch()
        docker_cmd = observed["cmd"]
        assert isinstance(docker_cmd, list)
        assert docker_cmd[:3] == ["docker", "run", "--rm"]
        assert "127.0.0.1:8090:8081" in docker_cmd
        assert "--env-file" in docker_cmd
        assert "HOLON_COHERENCE_WEB_PASSWORD=tok" not in docker_cmd
        assert not any("tok" in arg for arg in docker_cmd)
        assert observed["mode"] == 0o600
        assert observed["content"] == "HOLON_COHERENCE_WEB_PASSWORD=tok\n"
        env_file = observed["env_file"]
        assert isinstance(env_file, Path)
        assert not env_file.exists()
        assert "COHERENCE_TOKEN_REDUCTION=0" in docker_cmd
        assert "HOLON_PASSIVE_MONITORING=1" in docker_cmd
        assert docker_cmd[-3:] == ["--web", "--web-port", "8081"]

    def test_launch_detached_failure_reports_ports(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        error = subprocess.CalledProcessError(125, ["docker", "run"])
        with patch("subprocess.run", side_effect=error), pytest.raises(SystemExit) as exc_info:
            ProxyLifecycle(_config(tmp_path, port=8085)).launch()
        assert exc_info.value.code == 1
        assert "(proxy=8085, web=N/A)" in capsys.readouterr().err

    def test_launch_attached_interrupt_stops_container(self, tmp_path: Path) -> None:
        with patch("subprocess.run", side_effect=[KeyboardInterrupt(), MagicMock(returncode=0)]) as mock_run:
            ProxyLifecycle(_config(tmp_path, detach=False, container_name="box")).launch()
        assert mock_run.call_args_list[1][0][0] == ["docker", "stop", "box"]

    @pytest.mark.parametrize(("web_port", "tool"), [(None, "mitmdump"), (8081, "mitmweb")])
    def test_serve_in_container_selects_tool(
        self,
        web_port: int | None,
        tool: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        config = ProxyLifecycleConfig(port=8080, web_port=web_port, web_password="tok", host_local_spec="localhost:1")
        config_path = tmp_path / ".mitmproxy" / "config.yaml"
        observed: dict[str, object] = {}

        def fake_run(cmd: list[str], *args: object, **kwargs: object) -> MagicMock:
            observed["cmd"] = list(cmd)
            if config_path.exists():
                observed["dir_mode"] = _mode(config_path.parent)
                observed["file_mode"] = _mode(config_path)
                observed["content"] = config_path.read_text(encoding="utf-8")
            return MagicMock(returncode=0)

        with patch("subprocess.run", side_effect=fake_run):
            ProxyLifecycle(config).serve_in_container(banner="inspector banner" if web_port else None)
        cmd = observed["cmd"]
        assert isinstance(cmd, list)
        assert cmd[0].endswith(tool)
        assert cmd[cmd.index("-s") + 1].endswith("mitm_addon.py")
        assert os.environ[HOST_LOCAL_ENV_VAR] == "localhost:1"
        assert "web_password=tok" not in cmd
        assert not any("tok" in arg for arg in cmd)
        if web_port is not None:
            assert observed["dir_mode"] == 0o700
            assert observed["file_mode"] == 0o600
            assert observed["content"] == 'web_password: "tok"\n'
        else:
            assert "content" not in observed
        assert not config_path.exists()
        out = capsys.readouterr().out
        assert f"via {tool} on port 8080" in out
        assert "tok" not in out


class TestProxyLifecycleStop:
    def test_clean_removal(self, capsys: pytest.CaptureFixture[str]) -> None:
        with patch("subprocess.run", return_value=MagicMock(returncode=0)) as mock_run:
            assert ProxyLifecycle(ProxyLifecycleConfig(container_name="box")).stop() is True
        mock_run.assert_called_once_with(["docker", "rm", "-f", "box"], capture_output=True, text=True)
        assert "box container stopped and removed" in capsys.readouterr().out

    def test_missing_container_is_success(self, capsys: pytest.CaptureFixture[str]) -> None:
        res = MagicMock(returncode=1, stderr="Error: No such container: holon-coherence-proxy")
        with patch("subprocess.run", return_value=res):
            assert ProxyLifecycle().stop() is True
        assert "No active holon-coherence container found" in capsys.readouterr().out

    def test_docker_error_is_reported(self, capsys: pytest.CaptureFixture[str]) -> None:
        with patch("subprocess.run", return_value=MagicMock(returncode=1, stderr="permission denied\n")):
            assert ProxyLifecycle().stop("other") is False
        assert "Failed to remove container: permission denied" in capsys.readouterr().out

    def test_missing_docker_binary(self) -> None:
        with patch("subprocess.run", side_effect=OSError("docker not found")):
            assert ProxyLifecycle().stop() is False


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
        elif isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
    return modules


def test_commands_and_container_do_not_import_proxy_engine() -> None:
    src = Path(__file__).resolve().parents[1] / "src" / "holon_coherence"
    files = [*sorted((src / "commands").glob("*.py")), *sorted((src / "container").glob("*.py")), src / "cli.py"]
    offenders = {
        f"{path.relative_to(src)}: {module}"
        for path in files
        for module in _imported_modules(path)
        if module == "holon_coherence.proxy" or module.startswith("holon_coherence.proxy.")
    }
    assert not offenders, sorted(offenders)


class TestProxyLifecycleDelegation:
    def test_ensure_proxy_running_delegates_to_lifecycle_start(self) -> None:
        captured: list[ProxyLifecycleConfig] = []

        def fake_start(self: ProxyLifecycle, recreate_if_mismatch: bool = True) -> bool:
            captured.append(self.config)
            return True

        with patch.object(ProxyLifecycle, "start", fake_start):
            assert ensure_proxy_running(port=9100, host_local_spec="localhost:8081", container_name="box") is True
        (config,) = captured
        assert (config.port, config.host_local_spec, config.container_name) == (9100, "localhost:8081", "box")
        assert config.image == "holon-coherence:latest"
        assert config.detach is True
        assert config.world_accessible_mounts is False
        assert config.web_port is None

    def test_wait_for_proxy_ready_delegates_to_lifecycle(self) -> None:
        seen: list[tuple[int, str, float]] = []

        def fake_wait(self: ProxyLifecycle, timeout_seconds: float = 15.0, poll_interval: float = 0.2) -> bool:
            seen.append((self.config.port, self.container_name, timeout_seconds))
            return True

        with patch.object(ProxyLifecycle, "wait_until_ready", fake_wait):
            assert wait_for_proxy_ready(9101, timeout=3.0, container_name="box") is True
        assert seen == [(9101, "box", 3.0)]

    def test_host_start_prepares_then_launches_with_resolved_ports(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        calls: list[tuple[str, ProxyLifecycleConfig]] = []

        def fake_prepare(self: ProxyLifecycle) -> None:
            calls.append(("prepare", self.config))

        def fake_launch(self: ProxyLifecycle) -> None:
            calls.append(("launch", self.config))

        with (
            patch("holon_coherence.commands.start.is_in_container", return_value=False),
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.commands.start.is_port_in_use", return_value=False),
            patch("holon_coherence.commands.start.resolve_web_password", return_value="tok"),
            patch.object(ProxyLifecycle, "prepare", fake_prepare),
            patch.object(ProxyLifecycle, "launch", fake_launch),
        ):
            main(["start", "--web", "--name", "box", "--passive", "--build"])

        assert [name for name, _ in calls] == ["prepare", "launch"]
        prepared, launched = calls[0][1], calls[1][1]
        assert prepared.web_port is None
        assert (launched.port, launched.web_port, launched.web_password) == (8080, 8081, "tok")
        assert (launched.container_name, launched.detach, launched.passive, launched.rebuild) == (
            "box",
            False,
            True,
            True,
        )

    def test_start_rejects_unusable_local_llm_base(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["start", "--local-llm-base", "localhost:notaport"])
        assert exc_info.value.code == 1
        assert "is not a usable endpoint" in capsys.readouterr().err


class TestLifecycleEnvSettings:
    def test_is_in_container_delegates_to_shared_check(self) -> None:
        with patch(f"{LIFECYCLE}.in_container", return_value=True) as mock_check:
            assert is_in_container() is True
        mock_check.assert_called_once_with()

    def test_is_in_container_follows_marker_and_env_flag(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("holon_coherence.settings.DOCKERENV_PATH", str(tmp_path / ".dockerenv"))
        monkeypatch.setenv("HOLON_IN_CONTAINER", "1")
        assert is_in_container() is True
        monkeypatch.delenv("HOLON_IN_CONTAINER")
        assert is_in_container() is False

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (None, "holon-coherence-proxy"),
            ("box", "box"),
            ("  box  ", "box"),
            ("", "holon-coherence-proxy"),
            ("  ", "holon-coherence-proxy"),
        ],
    )
    def test_get_container_name_reads_settings(
        self, raw: str | None, expected: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if raw is None:
            monkeypatch.delenv("HOLON_CONTAINER_NAME", raising=False)
        else:
            monkeypatch.setenv("HOLON_CONTAINER_NAME", raw)
        assert get_container_name() == expected
        assert get_container_name("explicit") == "explicit"

    @pytest.mark.parametrize(
        ("environ", "expected"),
        [
            ({}, False),
            ({"HOLON_PASSIVE_MONITORING": " Yes "}, True),
            ({"HOLON_PASSIVE_MONITORING": "maybe"}, False),
            ({"COHERENCE_TOKEN_REDUCTION": "OFF"}, True),
            ({"COHERENCE_TOKEN_REDUCTION": "maybe"}, False),
            ({"COHERENCE_TOKEN_REDUCTION": "1", "HOLON_PASSIVE_MONITORING": "0"}, False),
        ],
    )
    def test_is_start_passive_reads_settings(
        self, environ: dict[str, str], expected: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HOLON_PASSIVE_MONITORING", raising=False)
        monkeypatch.delenv("COHERENCE_TOKEN_REDUCTION", raising=False)
        for key, value in environ.items():
            monkeypatch.setenv(key, value)
        assert is_start_passive() is expected
        assert is_start_passive(True) is True

    def test_helpers_use_explicit_settings_instance(self) -> None:
        explicit = CoherenceSettings(container_name="explicit-box", passive_monitoring=True)
        with patch(f"{LIFECYCLE}.CoherenceSettings.from_env", return_value=explicit):
            assert get_container_name() == "explicit-box"
            assert is_start_passive() is True


class TestDockerfileUserTraversal:
    def test_dockerfile_makes_home_traversable_for_host_uid_mapping(self) -> None:
        dockerfile = Path(__file__).resolve().parents[1] / "Dockerfile"
        content = dockerfile.read_text(encoding="utf-8")
        assert "chmod 0755 /home/mitmproxy" in content
        assert "chmod 1777 /home/mitmproxy/.holon /tmp/wire_logs" in content
