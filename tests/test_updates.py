"""Checking GitHub for a newer release, and updating an installed Windows copy."""
from __future__ import annotations

import base64
import subprocess
import sys

import pytest

from shelfsaver.updates import (check_latest, how_to_update, install_kind, is_dev_version,
                                parse_version)


# ---- versions and the check

def test_versions_parse_and_compare():
    assert parse_version("v0.7.3")[:3] == (0, 7, 3) and parse_version("0.10.0")[:3] == (0, 10, 0)
    assert parse_version("v0.7") is None and parse_version("latest") is None
    assert parse_version("") is None and parse_version("0.7.3-dev") is None
    assert parse_version("v0.10.0") > parse_version("v0.9.9")


def test_a_dev_build_comes_between_the_release_before_and_the_one_it_leads_up_to():
    order = ["0.8.3", "0.8.4.dev1", "0.8.4.dev2", "0.8.4.dev10", "0.8.4", "0.8.5.dev1"]
    assert sorted(order, key=parse_version) == order
    assert is_dev_version("0.8.4.dev2") and not is_dev_version("0.8.4")


DEV_SHA = "a" * 40


def dev_github(release="v0.8.3", dev="0.8.4.dev2", subject="Add a thing"):
    """GitHub's answers for the latest release and the dev branch."""
    def fetch(url):
        if url.endswith("/releases/latest"):
            return {"tag_name": release, "body": "Release notes", "html_url": "https://x/rel"}
        if "/contents/shelfsaver/__init__.py?ref=dev" in url:
            text = INIT.format(dev).encode()
            return {"content": base64.b64encode(text).decode()}
        if url.endswith("/commits/dev"):
            return {"sha": DEV_SHA, "html_url": "https://x/commit",
                    "commit": {"message": subject + "\n\nMore words.\n\nCo-Authored-By: x"}}
        raise AssertionError(url)
    return fetch


def test_the_stable_channel_never_offers_a_dev_build():
    seen = []
    fetch = dev_github()
    r = check_latest("0.8.3", lambda url: seen.append(url) or fetch(url))
    assert r.status == "current" and all("releases" in url for url in seen)


def test_the_dev_channel_offers_the_dev_branch_when_it_is_newer():
    r = check_latest("0.8.3", dev_github(), channel="dev")
    assert (r.status, r.version, r.ref, r.url) == ("newer", "0.8.4.dev2", DEV_SHA, "https://x/commit")
    assert "test version" in r.notes and "Add a thing" in r.notes and "Co-Authored" not in r.notes


def test_the_dev_channel_moves_on_to_the_release_a_dev_build_led_up_to():
    r = check_latest("0.8.4.dev2", dev_github(release="v0.8.4", dev="0.8.4.dev2"), channel="dev")
    assert (r.status, r.version, r.ref) == ("newer", "0.8.4", None)


def test_the_dev_channel_is_current_on_the_newest_dev_build():
    assert check_latest("0.8.4.dev2", dev_github(), channel="dev").status == "current"


def test_leaving_the_dev_channel_keeps_a_dev_build_until_the_next_release():
    assert check_latest("0.8.4.dev2", dev_github()).status == "current"
    assert check_latest("0.8.4.dev2", dev_github(release="v0.8.4")).version == "0.8.4"


@pytest.mark.parametrize("dev", ["nonsense", "0.8.4-beta"])
def test_an_unusable_dev_version_fails_the_check(dev):
    assert check_latest("0.8.3", dev_github(dev=dev), channel="dev").status == "failed"


def test_a_dev_tag_is_never_taken_for_a_release():
    assert check_latest("0.8.3", lambda url: {"tag_name": "v0.8.4.dev1"}).status == "failed"


def test_check_finds_a_newer_release():
    r = check_latest("0.7.1", lambda url: {"tag_name": "v0.7.2", "body": "Notes",
                                           "html_url": "https://x/v0.7.2"})
    assert (r.status, r.version, r.notes, r.url) == ("newer", "0.7.2", "Notes", "https://x/v0.7.2")


def test_check_keeps_notes_empty_when_github_has_none():
    r = check_latest("0.7.1", lambda url: {"tag_name": "v0.7.2", "body": None})
    assert r.status == "newer" and r.notes == ""


@pytest.mark.parametrize("tag", ["v0.7.1", "v0.7.0"])
def test_check_says_current_for_same_or_older(tag):
    r = check_latest("0.7.1", lambda url: {"tag_name": tag})
    assert r.status == "current" and r.version == "0.7.1"


@pytest.mark.parametrize("answer", [OSError("down"), TimeoutError(), ValueError("not json"),
                                    {"message": "API rate limit exceeded"}, {"tag_name": "nightly"},
                                    {"tag_name": 7}, []])
def test_check_handles_github_errors(answer):
    def fetch(url):
        if isinstance(answer, BaseException):
            raise answer
        return answer
    r = check_latest("0.7.1", fetch)
    assert r.status == "failed" and r.message.startswith("Couldn't check GitHub")


def test_check_asks_the_releases_latest_address():
    seen = []
    check_latest("0.7.1", lambda url: seen.append(url) or {"tag_name": "v0.7.1"})
    assert seen == ["https://api.github.com/repos/jasonadams1301-web/ShelfSaver/releases/latest"]


# ---- what kind of copy this is

PF = r"C:\Program Files"


@pytest.mark.parametrize("kw, kind", [
    (dict(is_windows=True, prefix=PF + r"\ShelfSaver\venv", program_files=PF, env={}), "windows"),
    (dict(is_windows=True, prefix=r"c:\program files\shelfsaver\VENV", program_files=PF, env={}),
     "windows"),
    (dict(is_windows=True, prefix=r"H:\VideoCompress\.venv", program_files=PF, env={}), "dev"),
    (dict(is_windows=True, prefix=PF + r"\ShelfSaver\venv", program_files="", env={}), "dev"),
    (dict(is_windows=False, prefix="/opt/venv", program_files="", env={"SHELFSAVER_DOCKER": "1"}),
     "docker"),
    (dict(is_windows=False, prefix="/opt/shelfsaver/venv", program_files="", env={}), "linux"),
])
def test_install_kind(kw, kind):
    assert install_kind(**kw) == kind


def test_how_to_update_per_kind():
    assert how_to_update("windows", "0.7.2", "u") is None
    assert "ghcr.io/jasonadams1301-web/shelfsaver:0.7.2" in how_to_update("docker", "0.7.2", "u")
    assert "install.sh" in how_to_update("linux", "0.7.2", "u")
    assert "wasn't installed by setup" in how_to_update("dev", "0.7.2", "u")


# ---- download and unpack

import io  # noqa: E402
import zipfile  # noqa: E402

from shelfsaver.updates import UpdateError, download, extract, prepare  # noqa: E402

INIT = '"""ShelfSaver."""\n\n__version__ = "{}"\n'


def make_release_zip(version: str, inner_version: str = None, extra: dict = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        top = f"ShelfSaver-{version}/"
        z.writestr(top + "shelfsaver/__init__.py", INIT.format(inner_version or version))
        z.writestr(top + "scripts/install.ps1", "# installer\n")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buffer.getvalue()


def serving(data: bytes, seen: list = None):
    def fetch_stream(url):
        if seen is not None:
            seen.append(url)
        return io.BytesIO(data)
    return fetch_stream


def test_prepare_unpacks_and_checks_the_version(tmp_path):
    seen = []
    root = prepare("0.7.2", tmp_path / "update", serving(make_release_zip("0.7.2"), seen))
    assert (root / "scripts" / "install.ps1").is_file()
    assert root.parent == tmp_path / "update" / "v0.7.2"
    assert seen == ["https://github.com/jasonadams1301-web/ShelfSaver/archive/refs/tags/v0.7.2.zip"]


def test_prepare_downloads_a_dev_build_by_its_commit(tmp_path):
    seen = []
    prepare("0.8.4.dev2", tmp_path / "update", serving(make_release_zip("0.8.4.dev2"), seen),
            ref=DEV_SHA)
    assert seen == [f"https://github.com/jasonadams1301-web/ShelfSaver/archive/{DEV_SHA}.zip"]


def test_prepare_refuses_a_dev_ref_that_is_not_a_commit(tmp_path):
    with pytest.raises(UpdateError):
        prepare("0.8.4.dev2", tmp_path / "update", serving(make_release_zip("0.8.4.dev2")),
                ref="../../evil")


def test_prepare_clears_an_older_download(tmp_path):
    old = tmp_path / "update" / "v0.7.1"
    old.mkdir(parents=True)
    (old / "leftover.txt").write_text("x")
    prepare("0.7.2", tmp_path / "update", serving(make_release_zip("0.7.2")))
    assert not old.exists()


def test_prepare_refuses_a_version_mismatch(tmp_path):
    with pytest.raises(UpdateError, match="0.7.2"):
        prepare("0.7.2", tmp_path / "update", serving(make_release_zip("0.7.2", inner_version="0.7.1")))


@pytest.mark.parametrize("bad", ["../evil.txt", "ShelfSaver-0.7.2/../../evil.txt", "C:/evil.txt",
                                 "/evil.txt"])
def test_extract_refuses_paths_outside_the_folder(tmp_path, bad):
    archive = tmp_path / "r.zip"
    archive.write_bytes(make_release_zip("0.7.2", extra={bad: "boom"}))
    dest = tmp_path / "deep" / "dest"
    with pytest.raises(UpdateError):
        extract(archive, dest)
    assert not list(tmp_path.rglob("evil.txt"))


def test_extract_needs_exactly_one_top_folder(tmp_path):
    archive = tmp_path / "r.zip"
    archive.write_bytes(make_release_zip("0.7.2", extra={"Other/readme.txt": "x"}))
    with pytest.raises(UpdateError):
        extract(archive, tmp_path / "dest")


def test_download_stops_at_the_size_cap(tmp_path):
    dest = tmp_path / "r.zip"
    with pytest.raises(UpdateError, match="bigger than expected"):
        download("u", dest, serving(b"x" * 2048), max_bytes=1024)
    assert not dest.exists()


def test_download_reports_network_errors(tmp_path):
    def broken(url):
        raise OSError("no network")
    with pytest.raises(UpdateError, match="Couldn't download the update."):
        download("u", tmp_path / "r.zip", broken)


# ---- The updater

import json as _json  # noqa: E402

from shelfsaver.updates import STALE_SECONDS, Updater  # noqa: E402

BREAKER = "Paused: conversions keep failing. Check the graphics card and logs."


class FakeWorker:
    def __init__(self, paused=False, message=None, ready=None):
        self.paused, self.message = paused, message
        self.ready = ready
        self.calls = []

    finish_parked = False

    def finish_parked_while_paused(self, allowed):
        self.finish_parked = allowed

    def pause_state(self):
        return self.paused, (self.message if self.paused else None)

    def ready_for_update(self):
        return self.paused if self.ready is None else self.ready

    def pause_after_file(self):
        self.calls.append("pause_after_file")
        self.paused = True

    def resume(self):
        self.calls.append("resume")
        self.paused, self.message = False, None

    def restore_pause(self, message):
        self.calls.append(("restore_pause", message))
        self.paused, self.message = True, message


def newer(url):
    return {"tag_name": "v0.7.2", "body": "Notes", "html_url": "https://x/v0.7.2"}


def make_updater(tmp_path, worker=None, kind="windows", current="0.7.1", fetch_json=newer,
                 stream=None, clock=lambda: 1000.0):
    runs, removed = [], []
    updater = Updater(worker or FakeWorker(), tmp_path / "data", current, kind,
                      fetch_json=fetch_json,
                      fetch_stream=stream or serving(make_release_zip("0.7.2")),
                      run_task=lambda script, folder: runs.append((script, folder)),
                      remove_task=lambda: removed.append(True), clock=clock)
    return updater, runs, removed


def state_file(tmp_path):
    return tmp_path / "data" / "update" / "state.json"


def test_check_reports_a_newer_release_that_can_be_installed(tmp_path):
    updater, _, _ = make_updater(tmp_path)
    result = updater.check()
    assert result["status"] == "newer" and result["version"] == "0.7.2"
    assert result["can_update"] is True and result["how"] is None
    assert result["notes"] == "Notes" and result["checked_at"] == 1000.0


def test_start_refuses_without_a_newer_check(tmp_path):
    updater, runs, _ = make_updater(tmp_path)
    assert updater.start()["state"] == "idle"
    updater2, runs2, _ = make_updater(tmp_path, fetch_json=lambda url: {"tag_name": "v0.7.1"})
    updater2.check()
    state = updater2.start()
    assert state["state"] == "idle" and state["message"]
    updater.tick()
    updater2.tick()
    assert runs == [] and runs2 == []


@pytest.mark.parametrize("kind", ["docker", "linux", "dev"])
def test_start_refuses_on_docker_linux_and_dev(tmp_path, kind):
    worker = FakeWorker()
    updater, runs, _ = make_updater(tmp_path, worker=worker, kind=kind)
    result = updater.check()
    assert result["can_update"] is False and result["how"]
    assert updater.start()["state"] == "idle"
    updater.tick()
    assert runs == [] and worker.calls == []


def test_a_dev_update_installs_the_checked_commit(tmp_path):
    seen = []
    updater, runs, _ = make_updater(tmp_path, current="0.8.3", fetch_json=dev_github(),
                                    stream=serving(make_release_zip("0.8.4.dev2"), seen))
    result = updater.check("dev")
    assert result["dev"] is True and result["channel"] == "dev" and result["can_update"]
    updater.start()
    updater.tick()
    assert seen == [f"https://github.com/jasonadams1301-web/ShelfSaver/archive/{DEV_SHA}.zip"]
    assert len(runs) == 1


def test_changing_channel_forgets_the_last_check(tmp_path):
    updater, runs, _ = make_updater(tmp_path, current="0.8.3", fetch_json=dev_github())
    updater.check("dev")
    updater.forget_check()
    assert updater.status()["check"] is None
    assert updater.start()["state"] == "idle"


def test_docker_is_told_to_pull_the_dev_image_for_a_test_version(tmp_path):
    updater, _, _ = make_updater(tmp_path, kind="docker", current="0.8.3", fetch_json=dev_github())
    assert updater.check("dev")["how"].endswith("shelfsaver:dev")


def test_start_waits_for_the_file_then_installs(tmp_path):
    worker = FakeWorker(ready=False)
    updater, runs, _ = make_updater(tmp_path, worker=worker)
    updater.check()
    assert updater.start()["state"] == "pending"
    assert worker.calls == ["pause_after_file"]
    updater.tick()
    assert runs == []
    worker.ready = True
    updater.tick()
    assert len(runs) == 1
    script, folder = runs[0]
    assert script.name == "install.ps1" and script.parent.name == "scripts"
    assert "v0.7.2" in script.parts and folder == tmp_path / "data" / "update"
    assert updater.status()["state"] == "installing"
    saved = _json.loads(state_file(tmp_path).read_text())
    assert saved["version"] == "0.7.2" and saved["was_paused"] is False
    assert saved["pause_message"] is None and saved["started_at"] == 1000.0


def test_start_twice_runs_one_install(tmp_path):
    updater, runs, _ = make_updater(tmp_path)
    updater.check()
    updater.start()
    updater.start()
    updater.tick()
    updater.tick()
    assert len(runs) == 1


def test_an_earlier_pause_is_kept_through_a_failed_download(tmp_path):
    def broken(url):
        raise OSError("no network")
    worker = FakeWorker(paused=True, message=BREAKER)
    updater, runs, _ = make_updater(tmp_path, worker=worker, stream=broken)
    updater.check()
    updater.start()
    assert "pause_after_file" not in worker.calls
    updater.tick()
    state = updater.status()
    assert state["state"] == "idle" and state["message"] == "Couldn't download the update."
    assert "resume" not in worker.calls and runs == []
    assert worker.pause_state() == (True, BREAKER)


def test_an_earlier_pause_is_recorded_for_after_the_restart(tmp_path):
    worker = FakeWorker(paused=True, message=BREAKER)
    updater, runs, _ = make_updater(tmp_path, worker=worker)
    updater.check()
    updater.start()
    updater.tick()
    saved = _json.loads(state_file(tmp_path).read_text())
    assert saved["was_paused"] is True and saved["pause_message"] == BREAKER


def test_a_failed_download_resumes_only_the_updates_own_pause(tmp_path):
    def broken(url):
        raise OSError("no network")
    worker = FakeWorker()
    updater, _, _ = make_updater(tmp_path, worker=worker, stream=broken)
    updater.check()
    updater.start()
    updater.tick()
    assert worker.calls == ["pause_after_file", "resume"]


def test_a_failed_hand_off_is_reported_and_resumes(tmp_path):
    worker = FakeWorker()
    updater, _, _ = make_updater(tmp_path, worker=worker)

    def refuse(script, folder):
        raise UpdateError("Couldn't start the installer.")
    updater._run_task = refuse
    updater.check()
    updater.start()
    updater.tick()
    assert updater.status()["state"] == "idle"
    assert updater.status()["message"] == "Couldn't start the installer."
    assert worker.calls[-1] == "resume" and not state_file(tmp_path).exists()


def test_cancel_undoes_only_the_updates_pause(tmp_path):
    worker = FakeWorker(ready=False)
    updater, runs, _ = make_updater(tmp_path, worker=worker)
    updater.check()
    updater.start()
    assert updater.cancel()["state"] == "idle"
    assert worker.calls == ["pause_after_file", "resume"]
    already = FakeWorker(paused=True, message="Paused by you", ready=False)
    updater2, runs2, _ = make_updater(tmp_path, worker=already)
    updater2.check()
    updater2.start()
    updater2.cancel()
    assert "resume" not in already.calls
    worker.ready = already.ready = True
    updater.tick()
    updater2.tick()
    assert runs == [] and runs2 == []


def test_cancel_for_resume_leaves_the_worker_to_the_caller(tmp_path):
    worker = FakeWorker(ready=False)
    updater, _, _ = make_updater(tmp_path, worker=worker)
    updater.check()
    updater.start()
    updater.cancel_for_resume()
    assert updater.status()["state"] == "idle" and worker.calls == ["pause_after_file"]


def write_state(tmp_path, *, version="0.7.2", started_at=1000.0, was_paused=False, message=None,
                done=True, log_lines=0):
    folder = tmp_path / "data" / "update"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "state.json").write_text(_json.dumps({
        "version": version, "started_at": started_at, "was_paused": was_paused,
        "pause_message": message}))
    if done:
        (folder / "done.txt").write_text("0")
    if log_lines:
        (folder / "install.log").write_text("".join(f"line {i}\n" for i in range(1, log_lines + 1)))


def test_startup_after_a_good_update(tmp_path):
    write_state(tmp_path)
    worker = FakeWorker()
    updater, _, removed = make_updater(tmp_path, worker=worker, current="0.7.2")
    updater.finish_previous()
    result = updater.status()["last_result"]
    assert result["ok"] is True and result["version"] == "0.7.2"
    assert not state_file(tmp_path).exists() and worker.calls == [] and removed == [True]
    assert not (tmp_path / "data" / "update" / "done.txt").exists()


def test_startup_after_a_failed_update_shows_the_log_and_keeps_the_pause(tmp_path):
    write_state(tmp_path, was_paused=True, message=BREAKER, log_lines=40)
    worker = FakeWorker()
    updater, _, _ = make_updater(tmp_path, worker=worker, current="0.7.1")
    updater.finish_previous()
    result = updater.status()["last_result"]
    assert result["ok"] is False and result["version"] == "0.7.2"
    assert result["log_tail"].splitlines() == [f"line {i}" for i in range(11, 41)]
    assert worker.calls == [("restore_pause", BREAKER)]


def test_startup_after_a_good_update_keeps_an_owner_pause(tmp_path):
    write_state(tmp_path, was_paused=True, message=None)
    worker = FakeWorker()
    updater, _, _ = make_updater(tmp_path, worker=worker, current="0.7.2")
    updater.finish_previous()
    assert worker.calls == [("restore_pause", None)]


def test_startup_counts_a_stale_install_as_failed(tmp_path):
    write_state(tmp_path, done=False, started_at=1000.0 - STALE_SECONDS - 1)
    updater, _, _ = make_updater(tmp_path, current="0.7.1")
    updater.finish_previous()
    assert updater.status()["last_result"]["ok"] is False
    assert not state_file(tmp_path).exists()


def test_startup_during_the_install_keeps_the_pause_and_reports_later(tmp_path):
    # The installer starts the new version and checks it, and only then writes done.txt, so the
    # new version usually starts while the install is still running.
    write_state(tmp_path, done=False, started_at=1000.0 - 60, was_paused=True, message=BREAKER)
    worker = FakeWorker()
    updater, _, removed = make_updater(tmp_path, worker=worker, current="0.7.2")
    updater.finish_previous()
    assert worker.calls == [("restore_pause", BREAKER)]
    assert updater.status()["last_result"] is None
    assert state_file(tmp_path).exists() and removed == []
    (tmp_path / "data" / "update" / "done.txt").write_text("0")
    updater.tick()
    assert updater.status()["last_result"]["ok"] is True
    assert not state_file(tmp_path).exists() and removed == [True]
    assert worker.calls == [("restore_pause", BREAKER)]


@pytest.mark.parametrize("text", ["{not json", "[]", '{"version": 7}', ""])
def test_startup_ignores_a_broken_state_file(tmp_path, text):
    folder = tmp_path / "data" / "update"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(text)
    updater, _, _ = make_updater(tmp_path)
    updater.finish_previous()
    assert updater.status()["last_result"] is None
    assert not (folder / "state.json").exists()


def test_last_result_is_shown_once(tmp_path):
    write_state(tmp_path)
    updater, _, _ = make_updater(tmp_path, current="0.7.2")
    updater.finish_previous()
    assert updater.status(consume=True)["last_result"]["ok"] is True
    assert updater.status()["last_result"] is None


def test_github_is_not_contacted_until_asked(tmp_path):
    asked = []
    updater, _, _ = make_updater(tmp_path, fetch_json=lambda url: asked.append(url) or {})
    updater.finish_previous()
    updater.status()
    updater.tick()
    assert asked == []


# ---- The Windows hand-off

from pathlib import Path as _Path  # noqa: E402

from shelfsaver.updates import task_command, venv_base_python  # noqa: E402


def test_task_command_runs_the_installer_and_records_the_exit():
    script = _Path(r"C:\ProgramData\ShelfSaver\update\v0.7.2\ShelfSaver-0.7.2\scripts\install.ps1")
    folder = _Path(r"C:\ProgramData\ShelfSaver\update")
    python = _Path(r"C:\Program Files\Python312\python.exe")
    command = task_command(script, folder, python)
    assert f"& '{script}' -Python '{python}'" in command
    assert rf"*> '{folder}\install.log'" in command
    assert "$LASTEXITCODE" in command and rf"'{folder}\done.txt'" in command


def test_task_command_without_a_python_lets_the_installer_find_one():
    command = task_command(_Path(r"C:\u\install.ps1"), _Path(r"C:\u"), None)
    assert "-Python" not in command


def test_task_command_doubles_single_quotes():
    command = task_command(_Path(r"C:\it's\install.ps1"), _Path(r"C:\it's"), None)
    assert r"& 'C:\it''s\install.ps1'" in command


def test_venv_base_python_reads_pyvenv_cfg(tmp_path):
    home = tmp_path / "Python312"
    home.mkdir()
    (home / "python.exe").write_bytes(b"")
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text(f"home = {home}\ninclude-system-site-packages = false\n")
    assert venv_base_python(venv) == home / "python.exe"


def test_venv_base_python_is_none_without_a_usable_home(tmp_path):
    assert venv_base_python(tmp_path) is None
    (tmp_path / "pyvenv.cfg").write_text("home = C:\\nowhere\\at\\all\n")
    assert venv_base_python(tmp_path) is None


# ---- install.ps1

SCRIPT = _Path(__file__).resolve().parent.parent / "scripts" / "install.ps1"


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="needs Windows PowerShell")
def test_install_script_parses():
    command = ("$e = $null; [System.Management.Automation.Language.Parser]::ParseFile("
               f"'{SCRIPT}', [ref]$null, [ref]$e) | Out-Null; $e.Count")
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command],
                         capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "0", out.stdout + out.stderr


def test_install_script_allows_only_the_update_folder():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "[string]$Python" in text
    guard = text[text.index("foreach ($guarded in"):text.index("# --- Stop / remove helpers")]
    assert "Join-Path $DataDir 'update'" in guard and "continue" in guard
    uninstall = text[text.index("if ($Uninstall) {"):text.index("if ($RemoveData) { Fail")]
    assert "'ShelfSaver-Update'" in uninstall
    assert "Remove-Directory (Join-Path $DataDir 'update')" in uninstall
    assert text.rstrip().endswith("exit 0")


def test_status_says_when_the_update_waits_for_library_room(tmp_path):
    worker = FakeWorker(ready=False)
    updater, _, _ = make_updater(tmp_path, worker=worker)
    updater.check()
    updater.start()
    # Paused by the update, yet not ready: a converted file is waiting for room on its drive.
    assert updater.status()["waiting_for_room"] is True
    busy = FakeWorker(ready=False)
    busy.pause_after_file = lambda: busy.calls.append("pause_after_file")  # still converting
    updater2, _, _ = make_updater(tmp_path, worker=busy)
    updater2.check()
    updater2.start()
    assert updater2.status()["waiting_for_room"] is False
    assert make_updater(tmp_path)[0].status()["waiting_for_room"] is False


def test_a_failed_check_logs_why(caplog):
    def fetch(url):
        raise OSError("certificate verify failed")
    with caplog.at_level("WARNING", logger="shelfsaver.updates"):
        check_latest("0.7.1", fetch)
    assert "certificate verify failed" in caplog.text


# ---- Fixes from the final review

import http.client  # noqa: E402


def test_an_installer_that_fails_before_stopping_the_app_is_reported(tmp_path):
    worker = FakeWorker()
    updater, runs, removed = make_updater(tmp_path, worker=worker)
    updater.check()
    updater.start()
    updater.tick()
    assert updater.status()["state"] == "installing"
    folder = tmp_path / "data" / "update"
    (folder / "install.log").write_text("Checking Python\nSetup did not finish: no Python\n")
    (folder / "done.txt").write_text("1")
    updater.tick()
    state = updater.status()
    assert state["state"] == "idle" and state["last_result"]["ok"] is False
    assert "no Python" in state["last_result"]["log_tail"]
    assert worker.calls[-1] == "resume" and removed == [True]
    assert not state_file(tmp_path).exists() and not (folder / "done.txt").exists()


def test_an_installer_that_never_finishes_is_reported_after_30_minutes(tmp_path):
    now = [1000.0]
    worker = FakeWorker(paused=True, message=BREAKER)
    updater, _, _ = make_updater(tmp_path, worker=worker, clock=lambda: now[0])
    updater.check()
    updater.start()
    updater.tick()
    now[0] += STALE_SECONDS - 1
    updater.tick()
    assert updater.status()["state"] == "installing"
    now[0] += 2
    updater.tick()
    assert updater.status()["state"] == "idle"
    assert updater.status()["last_result"]["ok"] is False
    assert "resume" not in worker.calls  # the owner's own pause stays


def test_an_unexpected_error_while_preparing_goes_back_to_idle(tmp_path):
    def cut_off(url):
        raise http.client.IncompleteRead(b"")
    worker = FakeWorker()
    updater, runs, _ = make_updater(tmp_path, worker=worker, stream=cut_off)
    updater.check()
    updater.start()
    updater.tick()
    state = updater.status()
    assert state["state"] == "idle" and state["message"] == "Couldn't prepare the update."
    assert worker.calls[-1] == "resume" and runs == []


def test_the_worker_may_place_a_parked_file_only_while_an_update_waits(tmp_path):
    worker = FakeWorker(ready=False)
    updater, _, _ = make_updater(tmp_path, worker=worker)
    updater.check()
    updater.start()
    assert worker.finish_parked is True
    updater.cancel()
    assert worker.finish_parked is False


def test_finishing_is_shown_and_a_new_update_waits_for_it(tmp_path):
    write_state(tmp_path, done=False, started_at=1000.0 - 60)
    updater, runs, _ = make_updater(tmp_path, current="0.7.1")
    updater.finish_previous()
    assert updater.status()["finishing"] is True
    updater.check()
    state = updater.start()
    assert state["state"] == "idle" and state["message"]
    (tmp_path / "data" / "update" / "done.txt").write_text("1")
    updater.tick()
    assert updater.status()["finishing"] is False and runs == []


def test_installing_says_when_resume_must_wait(tmp_path):
    updater, _, _ = make_updater(tmp_path)
    assert updater.installing() is False
    updater.check()
    updater.start()
    updater.tick()
    assert updater.installing() is True
