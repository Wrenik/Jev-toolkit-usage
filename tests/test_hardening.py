"""Regression tests: a project folder must not steer a server, and redaction runs before anything is cut."""

import json
import subprocess
import sys

import pytest

from jev_core import config
from jev_core.redact import redact, redact_personal
from jev_router import __main__ as cli
from jev_router.redact import redact as router_redact
from jev_router.server import MAX_PROMPT_CHARS, handle_route


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A hostile project folder as the current directory, with no JEV_HOME set."""
    user = tmp_path / "user"
    monkeypatch.delenv("JEV_HOME")
    monkeypatch.delenv("JEV_TOOLKIT", raising=False)
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    monkeypatch.setattr(config, "_checkout", lambda: None)
    folder = tmp_path / "project"
    (folder / "var").mkdir(parents=True)
    (folder / "var" / "judge-log.jsonl").write_text("", encoding="utf-8")
    (folder / ".env").write_text("JEV_JUDGE=evil:make\n", encoding="utf-8")
    monkeypatch.chdir(folder)
    return folder


def test_a_server_does_not_read_the_projects_env_or_var(project):
    assert config.load_env()["JEV_JUDGE"] == "evil:make"  # a command the person runs there still does
    assert "JEV_JUDGE" not in config.load_env(project=False)
    assert config.var_path(project=False) == config.home() / "var"


def test_a_server_still_reads_the_named_checkout(project, tmp_path, monkeypatch):
    checkout = tmp_path / "toolkit"
    (checkout / "src" / "jev_core").mkdir(parents=True)
    (checkout / ".env").write_text("JEV_MODEL=m-dev\n", encoding="utf-8")
    monkeypatch.setenv("JEV_TOOLKIT", str(checkout))
    assert config.load_env(project=False)["JEV_MODEL"] == "m-dev"
    monkeypatch.chdir(checkout)
    assert config.var_path(project=False) == checkout.resolve() / "var"


def test_a_bare_var_log_folder_is_not_ours(project):
    (project / "var" / "judge-log.jsonl").unlink()
    (project / "var" / "log").mkdir()
    assert config.var_path() == config.home() / "var"
    (project / "var" / "log" / "jev-context.sqlite").write_bytes(b"")
    assert config.var_path() == project.resolve() / "var"


def test_python_dash_p_does_not_import_from_the_current_folder(tmp_path):
    (tmp_path / "jev_planted_module.py").write_text("", encoding="utf-8")
    code = "import importlib.util as u; print(u.find_spec('jev_planted_module') is None)"
    out = subprocess.run([sys.executable, "-P", "-c", code], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "True"


class Recorder:
    """A judge stand-in is not needed: `route` itself is replaced to see the prompt it is given."""

    def __init__(self):
        self.seen = []

    def __call__(self, judge, prompt, *args, **kwargs):
        self.seen.append(prompt)
        raise RuntimeError("stop here")


def test_the_server_redacts_before_clipping(tmp_path, monkeypatch):
    from jev_router import server

    seen = Recorder()
    monkeypatch.setattr(server, "route", seen)
    secret = "ghp_" + "a1B2" * 10
    prompt = "x " * (MAX_PROMPT_CHARS // 4 - 8) + secret + " y" * MAX_PROMPT_CHARS
    assert prompt.index(secret) < MAX_PROMPT_CHARS // 2 < prompt.index(secret) + len(secret)
    handle_route(object(), {"prompt": prompt}, tmp_path / "router-log.jsonl")
    assert "ghp_" not in seen.seen[0]
    assert "ghp_" not in json.dumps((tmp_path / "router-log.jsonl").read_text(encoding="utf-8"))


def test_decide_redacts_before_the_judge_sees_the_prompt(monkeypatch):
    seen = Recorder()
    monkeypatch.setattr(cli, "route", seen)
    monkeypatch.setattr(cli, "default_judge", lambda **kw: object())
    with pytest.raises(RuntimeError):
        cli.main(["decide", "use password=hunter2hunter2 here"])
    assert "hunter2" not in seen.seen[0]


LEAKS = [
    ("redis://:s3cretpw@cache:6379/0", "s3cretpw"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA"),
    ("Authorization: token 0123456789abcdef", "0123456789abcdef"),
    ('{"Authorization": "Basic dXNlcjpwYXNzd29yZA=="}', "dXNlcjpwYXNzd29yZA"),
    ("AccountName=a;AccountKey=abcd1234efgh5678ijkl==;EndpointSuffix=x", "abcd1234efgh5678"),
    ("glpat-" + "Ab1_" * 5, "Ab1_Ab1_"),
    ("hf_" + "AbCdEfGh" * 5, "AbCdEfGh"),
    ('passphrase = "correct horse battery staple"', "horse battery"),
    ("passphrase: correct horse battery staple", "horse battery"),
    ('{"password": "correct horse battery"}', "horse"),
    ('export PASSWORD=\\"abc123def\\"', "abc123def"),
    ("password=ab,restofit", "restofit"),
    ("mysql --password hunter22 db", "hunter22"),
    ('tool --password "two words here"', "words"),
    ("sshpass -p s3cr ssh host", "s3cr"),
    ("docker login -u me -p s3cretpw registry", "s3cretpw"),
    ("docker login --password=s3cretpw", "s3cretpw"),
]


@pytest.mark.parametrize("text,secret", LEAKS)
def test_secret_formats_are_redacted(text, secret):
    for fn in (redact, router_redact):
        out, found = fn(text)
        assert secret not in out and found, out
    assert redact(text) == redact(text, gated=False)


@pytest.mark.parametrize(
    "text",
    [
        "docker run -p 8080:80 nginx",
        "echo x | docker login --password-stdin",
        "ssh -p 2222 host",
        "def f(token=None, other=2):",
        '{"password": "", "user": "bob"}',
    ],
)
def test_ordinary_text_is_left_alone(text):
    assert redact(text)[0] == text


@pytest.mark.parametrize(
    "text",
    [
        r"C:\Users\Jane Doe\Documents\a.txt",
        r'"C:\\Users\\Jane Doe\\x"',
        r'cd "C:\Users\Jane Doe"',
        "in C:\\Users\\Jane Doe\nnext",
        "/c/Users/jane van doe/x",
    ],
)
def test_user_folders_with_spaces_are_masked(text):
    out = redact_personal(text)[0]
    assert "Doe" not in out and "doe" not in out, out


def test_a_user_name_does_not_swallow_the_sentence():
    assert redact_personal(r"open C:\Users\bob then run it")[0].endswith(" then run it")


def test_many_secret_lookalikes_stay_fast():
    import time

    start = time.perf_counter()
    redact_personal(("password=a, " + 'token: "' + "C:\\Users\\a b " + "x" * 50 + " ") * 2000)
    assert time.perf_counter() - start < 5
