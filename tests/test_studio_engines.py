"""Restart policy for native services. These tests never start a real engine."""
from unittest.mock import Mock
import os
from control_plane.services import LocalServiceManager


def manager(tmp_path,monkeypatch):
    monkeypatch.setenv("TANK_LOCAL_SERVICE_RUNTIME_ROOT",str(tmp_path/"services"))
    monkeypatch.setenv("TANK_LOCAL_SERVICE_LOG_ROOT",str(tmp_path/"logs"))
    return LocalServiceManager(tmp_path,Mock())


def test_resume_is_opt_in_per_service(tmp_path, monkeypatch):
    mgr=manager(tmp_path,monkeypatch)
    mgr.database.local_services.return_value=[
        dict(slug="local-edge-tts", installed=True, desired_state="running"),
        dict(slug="local-whisper", installed=True, desired_state="stopped"),
        dict(slug="local-whisper", installed=False, desired_state="running"),
        dict(slug="other", installed=True, desired_state="running")]
    mgr.start=Mock()
    mgr.restore_running()
    mgr.start.assert_called_once_with("local-edge-tts")


def test_resume_isolated_errors(tmp_path,monkeypatch):
    mgr=manager(tmp_path,monkeypatch)
    mgr.database.local_services.return_value=[
        dict(slug=slug,installed=True,desired_state="running")
        for slug in ("local-edge-tts","local-whisper")]
    mgr.start=Mock(side_effect=[RuntimeError("failed"),None])
    mgr.restore_running()
    assert mgr.start.call_count==2
    assert mgr.database.update_local_service.call_args.kwargs["last_status"]=="start_failed"


def test_stale_pid_is_not_ours(tmp_path,monkeypatch):
    mgr=manager(tmp_path,monkeypatch)
    assert mgr._managed_process(dict(slug="local-whisper",kind="whisper",pid=os.getpid())) is None


def test_resume_does_not_spawn_twice(tmp_path,monkeypatch):
    mgr=manager(tmp_path,monkeypatch)
    row=dict(slug="local-whisper",kind="whisper",installed=True,desired_state="running",pid=1)
    mgr.database.local_services.return_value=[row]
    mgr.database.local_service.return_value=row
    mgr._managed_process=Mock(return_value=object())
    spawn=Mock()
    monkeypatch.setattr("control_plane.services.subprocess.Popen",spawn)
    mgr.restore_running()
    spawn.assert_not_called()
