"""Key shapes are masked, ordinary text is left alone, and it stays quick (ADR-0073)."""

from __future__ import annotations

import json
import random
import string
import time

import pytest
from spa_core.storage.redact import (
    MARK,
    cut,
    first_line,
    scrub,
    scrub_value,
    short_arguments,
    size_and_hash,
)


def _made(n: int, seed: int = 7) -> str:
    """A made-up key body, the same on every run."""
    letters = string.ascii_letters + string.digits
    return "".join(random.Random(seed).choices(letters, k=n))  # noqa: S311


_ARMOR = "RSA PRIVATE" + " KEY"  # joined here, so secret scanners don't take this for a real key
PEM = (
    f"-----BEGIN {_ARMOR}-----\n"
    + "\n".join(_made(64, i) for i in range(4))
    + f"\n-----END {_ARMOR}-----"
)

KEYS = {
    "openai": "sk-" + _made(48),
    "anthropic": "sk-ant-api03-" + _made(95),
    "openrouter": "sk-or-v1-" + _made(64),
    "github": "ghp_" + _made(36),
    "github_fine": "github_pat_" + _made(22) + "_" + _made(59),
    "gitlab": "glpat-" + _made(20),
    "aws_id": "AKIA" + _made(16).upper(),
    "google": "AIza" + _made(35),
    "google_oauth": "ya29." + _made(40),
    "slack": "xoxb-" + _made(11) + "-" + _made(24),
    "hugging_face": "hf_" + "".join(c for c in _made(60) if c.isalpha())[:34],
    "npm": "npm_" + _made(36),
    "stripe": "sk_live_" + _made(24),
    "jwt": f"eyJ{_made(20)}.eyJ{_made(40)}.{_made(43)}",
}


@pytest.mark.parametrize("key", KEYS.values(), ids=KEYS.keys())
def test_a_token_with_a_known_shape_is_masked_wherever_it_stands(key: str) -> None:
    for text in (key, f"use {key} now", f'{{"x": "{key}"}}', f"X={key}\n", f"({key})"):
        out = scrub(text)
        assert key not in out
        assert MARK in out


ASSIGNED = [
    ".env|API_KEY={v}",
    ".env|export SECRET_KEY='{v}'",
    '.env|DB_PASSWORD="{v}"',
    ".env|AWS_SECRET_ACCESS_KEY={v}/K7MDENG/bPxRfiCY",
    '.env|$env:GITHUB_TOKEN = "{v}"',
    'json|{{"password": "{v}"}}',
    'json|{{"client_secret":"{v}"}}',
    'json|{{"apiKey": "{v}", "other": 1}}',
    "yaml|password: {v}",
    "yaml|  api_key: {v}  # the live one",
    "yaml|- access_token: {v}",
    "ini|password = {v}",
    "ini|secret={v}",
    "query|https://example.org/x?access_token={v}&page=2",
    "conn|Server=db;Uid=alex;Pwd={v};",
    "header|Authorization: Bearer {v}",
    'header|"Authorization": "Basic {v}"',
    'header|curl -H "Authorization: token {v}" https://example.org',
    "header|authorization={v}",
    ".env|DB_PASS={v}",
    ".env|SMTP_PASS='{v}'",
    "yaml|Passwort: {v}",
    "markdown|**Password:** {v}",
]


@pytest.mark.parametrize("case", ASSIGNED)
def test_a_value_assigned_to_a_secret_name_is_masked(case: str) -> None:
    value = "s3cret" + _made(14)
    text = case.split("|", 1)[1].format(v=value)
    out = scrub(text)
    assert value not in out
    assert MARK in out


@pytest.mark.parametrize(
    "value",
    ["swordfish", "monkey", "compass", "correct horse battery", "my secret phrase", "12345678"],
)
def test_a_plain_password_in_an_env_or_json_file_is_masked(value: str) -> None:
    for text in (f'PASSWORD="{value}"', json.dumps({"password": value})):
        assert value not in scrub(text)
    if " " not in value:
        assert value not in scrub(f"PASSWORD={value}")


def test_a_bare_value_is_masked_to_its_end_however_long_or_odd_it_is() -> None:
    assert scrub("API_TOKEN=" + "a1" * 600) == f"API_TOKEN={MARK}"
    assert scrub("x password=" + "A1b2" * 2000 + " tail") == f"x password={MARK} tail"
    assert scrub("PASSWORD=p@ss(word)1x") == f"PASSWORD={MARK}"


def test_the_password_in_a_url_is_masked_and_the_rest_stays() -> None:
    out = scrub("postgres://admin:p4ss!word@db.example.org:5432/shop")
    assert out == f"postgres://admin:{MARK}@db.example.org:5432/shop"


def test_a_whole_private_key_block_is_masked_even_when_it_is_cut() -> None:
    body = PEM.splitlines()[1:-1]
    for text in (
        f"before\n{PEM}\nafter",
        f"before\n{PEM[: len(PEM) // 2]}",  # the file was cut: no END line
        f"{PEM[len(PEM) // 2 :]}\nafter",  # read from the middle: no BEGIN line
        PEM.replace("RSA ", "OPENSSH "),
        PEM.replace("\n", "\\n"),
    ):
        out = scrub(text)
        for line in body:
            assert line not in out
        assert MARK in out
    assert scrub(f"before\n{PEM}\nafter").startswith("before\n")
    assert scrub(f"before\n{PEM}\nafter").endswith("\nafter")


ORDINARY = [
    "Please reset your password before Friday.",
    "The password is on the note in the drawer.",
    "Password: required.",
    "The password: is never stored by the app.",
    "Secret: nothing here, ask Alex for it.",
    "Token: a small round piece used in board games.",
    "Forgot your password?",
    '{"forgot_password": "Forgot your password?", "password": "Password"}',
    '<input type="password" name="password">',
    "Bearer tokens expire after an hour.",
    "Basic authentication is turned on.",
    "Authorization: required for this step",
    "The api key is kept in Settings.",
    "max_tokens: 4096",
    "tokens_before=1200, tokens_after=800",
    '{"completion_token": 12, "token_type": "bearer"}',
    "next_token = None",
    "token = get_token()",
    'password = request.form["password"]',
    "password = getpass.getpass()",
    'api_key: str = ""',
    "api_key: Optional[str] = None",
    "def login(user: str, password: str) -> None:",
    "self.token = token",
    "if token == expected:",
    "if password != confirm:",
    "const apiKey = process.env.API_KEY",
    "const token = await fetchToken();",
    "connect(host=host, password=pw)",
    "    token = result",
    "SECRET_KEY = os.environ['SECRET_KEY']",
    "password: ${DB_PASSWORD}",
    "API_KEY=<your-key-here>",
    "PWD=/home/alex/projects",
    "OLDPWD=C:\\Users\\Alex\\Documents",
    "TOKEN_URL=https://example.org/oauth/token",
    "PASSWORD_FILE=/run/secrets/db",
    "C:\\Users\\Alex\\Documents\\password.txt",
    "/home/alex/.config/token/cache.json",
    "D:\\Work\\sk-2024-quarterly-report-final.docx",
    "risk-assessment-of-the-new-release-plan-2026.md",
    "Read sk-learn-tutorial-for-beginners.ipynb first.",
    "2026-12-22T10:15:00+00:00",
    "v1:3f9ab2c4d5e6f708192a3b4c5d6e7f80",
    "token: v1:3f9ab2c4d5e6f708192a3b4c5d6e7f80",
    "sha256: 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    "commit f31cfbd4a0b1c2d3e4f5061728394a5b6c7d8e9f",
    "https://example.org:8443/a@b?q=1",
    "git@github.com:org/repo.git",
    "mailto:alex@example.org",
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHd alex@example.org",
    "-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkqhkiG9w0BAQ\n-----END PUBLIC KEY-----",
    "AKIA is how AWS access key ids start.",
    "from huggingface_hub import hf_hub_download",
    "ghp_ is the prefix of a classic GitHub token.",
    "first_pass = compute()",
    "compass: north",
    "pass: 2",
    "passwordless sign-in: enabled",
    "secrets: inherit",
    "tokenizer = AutoTokenizer.from_pretrained(name)",
    "password_min_length: 12",
    "access_key_id: ${{ secrets.AWS_ACCESS_KEY_ID }}",
    "The secret = 42 in the story.",
    "",
]


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_text_paths_code_dates_and_hashes_stay_unchanged(text: str) -> None:
    assert scrub(text) == text


def test_scrubbing_twice_changes_nothing_more() -> None:
    text = "\n".join(
        [PEM, *KEYS.values(), *(c.split("|", 1)[1].format(v="s3cret99zz") for c in ASSIGNED)]
    )
    once = scrub(text)
    assert scrub(once) == once
    for key in KEYS.values():
        assert key not in once


@pytest.mark.parametrize(
    "unit",
    [
        "a", "A", "-", "_", ".", "=", ":", "@", " ", "\n", '"', "\\",
        "a=", "a:", "a ", "password", "password=", "password: ", 'password="', "token_",
        "sk-", "eyJ", "eyJa.", "ghp_", "AKIA", "://", "://a:", "Bearer ", "authorization: ",
        "-----BEGIN ", "-----BEGIN PRIVATE KEY-----", "-----END PRIVATE KEY-----", "api key ",
    ],
)  # fmt: skip
def test_long_repeated_input_stays_quick(unit: str) -> None:
    text = unit * (1_000_000 // len(unit))
    started = time.perf_counter()
    scrub(text)
    assert time.perf_counter() - started < 3.0


def test_values_are_walked_and_secret_names_mask_their_value() -> None:
    value = {
        "path": "C:\\notes\\a.txt",
        "password": "plain words",
        "nested": [{"api_key": "abc", "note": f"key {KEYS['github']}"}],
        "max_tokens": 512,
        "key": "Enter",
        "task_id": "t1",
        "pair": ("a", "b"),
    }
    out = scrub_value(value)
    assert out["path"] == "C:\\notes\\a.txt"
    assert out["password"] == MARK
    assert out["nested"][0]["api_key"] == MARK
    assert KEYS["github"] not in out["nested"][0]["note"]
    assert (out["max_tokens"], out["key"], out["task_id"]) == (512, "Enter", "t1")
    assert out["pair"] == ["a", "b"]
    assert value["password"] == "plain words"  # noqa: S105  # the caller's value stays


def test_a_cut_never_splits_a_secret() -> None:
    text = "x" * 20 + " " + KEYS["github"] + " end"
    at = cut(text, 30)
    assert at == 21  # before the key, not in the middle of it
    assert cut(text, 10) == 10
    assert cut("short", 100) == 5


def test_the_size_and_hash_stand_in_for_a_text() -> None:
    out = size_and_hash("hello")
    assert out == {"chars": 5, "hash": "2cf24dba5fb0"}


def test_only_the_first_line_of_an_error_is_kept_and_it_is_scrubbed() -> None:
    error = f"Error: nothing for {KEYS['github']} here\nsecond line with more"
    out = first_line(error)
    assert out == f"Error: nothing for {MARK} here"
    assert len(first_line("y" * 900)) == 200


def test_long_and_multi_line_arguments_become_a_size_and_a_hash() -> None:
    long = "w" * 201
    args = {
        "path": "C:\\ok\\a.txt",
        "content": long,
        "note": "two\nlines",
        "count": 3,
        "flag": True,
        "rows": [["short", long]],
    }
    out = short_arguments("write_file", args)
    assert out["path"] == "C:\\ok\\a.txt" and out["count"] == 3 and out["flag"] is True
    assert out["content"] == size_and_hash(long)
    assert out["note"] == size_and_hash("two\nlines")
    assert out["rows"] == [["short", size_and_hash(long)]]
    assert short_arguments("write_file", {"content": "w" * 200}) == {"content": "w" * 200}
    assert short_arguments("write_file", None) is None


def test_a_command_stays_readable_up_to_five_hundred_characters() -> None:
    command = "Get-ChildItem\nGet-Date " + "x" * 600
    out = short_arguments("run_command", {"command": command, "folder": "C:\\ok"})
    assert out["command"].startswith("Get-ChildItem\nGet-Date ")
    assert len(out["command"]) == 501 and out["command"].endswith("…")
    keyed = short_arguments("run_command", {"command": f"echo {KEYS['github']}"})
    assert keyed == {"command": f"echo {MARK}"}
    # Only a command: the same text in another tool is a long argument.
    assert short_arguments("write_file", {"command": command})["command"] == size_and_hash(command)
