from __future__ import annotations

import pytest

from holon_coherence.commands.address_display import UNREADABLE_ADDRESS, displayable_endpoint
from holon_coherence.commands.workload_command import named_program, text_without_comments

AGY_PROGRAMS = frozenset(("agy", "antigravity"))


@pytest.mark.parametrize(
    ("command", "program"),
    [
        ("true\n# step 2\nagy", "agy"),
        ("echo a#b && agy", "agy"),
        ("curl http://x/#frag; agy", "agy"),
        ('"agy"', "agy"),
        ("a'g'y", "agy"),
        ("a\\gy", "agy"),
        ("a$'g'y", "agy"),
        ('a$"g"y', "agy"),
        ("a\\\ngy", "agy"),
        ("# x\\\nagy", "agy"),
        ("/opt/bin/agy -p x", "agy"),
        ("AGY", "agy"),
        ("antigravity", "antigravity"),
        ("env agy", "agy"),
        ("sh -c 'agy'", "agy"),
        ("nohup agy", "agy"),
        ("nice agy", "agy"),
        ("timeout 5 agy", "agy"),
        ("$(agy)", "agy"),
        ("`agy`", "agy"),
        ("# agy", "agy"),
        ("printf 'true\\nagy' | sh", "agy"),
    ],
)
def test_named_program_finds_the_name_anywhere(command: str, program: str) -> None:
    assert named_program(command, AGY_PROGRAMS) == program


@pytest.mark.parametrize("command", ["agyle", "pagy", "agy2", "AGY_LLM_GATEWAY_URL=x claude", "echo hi"])
def test_named_program_ignores_longer_words(command: str) -> None:
    assert named_program(command, AGY_PROGRAMS) is None


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("# note\nclaude", "\nclaude"),
        ("echo hi # note\nclaude", "echo hi \nclaude"),
        *((f"echo hi {mark}# note\nclaude", f"echo hi {mark}\nclaude") for mark in ";&|()"),
        ("echo hi # don't", "echo hi "),
    ],
)
def test_comment_is_removed_and_the_next_line_kept(command: str, expected: str) -> None:
    assert text_without_comments(command) == expected


@pytest.mark.parametrize(
    "command",
    [
        "echo a#b",
        "curl http://x/#frag",
        "echo ${#PATH}",
        "echo $#",
        'echo "a"#b',
        "echo \\# b",
        "echo '# b'",
        'echo "it\'s"',
        "cut -d$'\\t' -f1",
        "grep 'a$' b 'c\\0d'",
    ],
)
def test_text_without_a_comment_is_kept(command: str) -> None:
    assert text_without_comments(command) == command


@pytest.mark.parametrize(
    "command",
    ["echo 'x", 'echo "x', "echo x\\", "$'\\x61gy'", "$'\\141gy'", "echo '" + "a\\" * 5000],
    ids=["single-quote", "double-quote", "trailing-backslash", "hex", "octal", "long-unclosed-quote"],
)
def test_unclear_quoting_is_unreadable(command: str) -> None:
    assert text_without_comments(command) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("localhost:8081", "localhost:8081"),
        ("localhost:notaport", "localhost:notaport"),
        ("http://localhost:8081/v1", "http://localhost:8081"),
        ("[::1]:8081", "[::1]:8081"),
        ("http://[::1]:8081", "http://[::1]:8081"),
        ("http://user:hunter2@localhost:8081/v1?token=tok3n#frag", "http://localhost:8081"),
        ("user:hunter2@localhost:8081/v1?token=tok3n#frag", "localhost:8081"),
        ("http://", UNREADABLE_ADDRESS),
        ("user:hunter2@localhost:notaport", UNREADABLE_ADDRESS),
    ],
)
def test_displayable_endpoint_keeps_the_spelling_without_secrets(value: str, expected: str) -> None:
    assert displayable_endpoint(value) == expected
