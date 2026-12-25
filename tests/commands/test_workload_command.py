from __future__ import annotations

import os
from pathlib import Path

import pytest

from holon_coherence.commands.address_display import (
    UNREADABLE_ADDRESS,
    displayable_endpoint,
    reads_ambiguously,
    unusable_endpoint_error,
)
from holon_coherence.commands.gateway_bypass_warning import AGY_GATEWAY_PROGRAMS, workload_bypass_warning
from holon_coherence.commands.unverified_route import (
    UNVERIFIED_LOCAL_ROUTE_PROGRAMS,
    named_program,
    shell_command_programs,
    workload_refusal,
)
from holon_coherence.commands.workload_command import text_without_comments
from tests.commands.test_agents import _cli_exit_code, _RunnerSpies
from tests.commands.test_agy_gateway_route import agy_calls, install_fake_agy

AGY_PROGRAMS = frozenset(("agy", "antigravity"))
# why: a refusal names "user name" and "fragment", so each secret is spelled unlike any word of a message.
SECRET_ENDPOINT = "http://us3r:hunter2@localhost:8081/v1?token=tok3n#fr4g"
ENDPOINT_SECRETS = ("us3r", "hunter2", "tok3n", "fr4g")
UNUSABLE_ENDPOINTS = [
    ("http://user:1234#5678@host:8081", ("user", "1234", "5678")),
    ("http://user:12/34@host", ("user:12", "34@")),
    ("http://user:12?34@host", ("user:12", "34@")),
    ("http://token/abc@host", ("token", "abc")),
    ("user:password", ("user", "password")),
    ("http://hunter2:99/tok3n@host", ("hunter2", "tok3n")),
    ("user:hunter2/x@host?k=tok3n", ("user", "hunter2", "tok3n")),
    ("http://hunter2:99/\ntok3n@host", ("hunter2", "tok3n")),
    ("http://hunter2%tok3n@host:8081", ("hunter2", "tok3n")),
]
EXPECTED_ENDPOINT_FORMS = (
    "Expected host:port or a base URL, e.g. localhost:8081, 127.0.0.1:8081, "
    "192.168.2.13:8081, http://localhost:11434/v1."
)
WITHHELD_PARTS_NOTE = (
    "The value is shown without any user name, password, path, query or fragment, "
    "which are not repeated because they may carry a secret.\n"
)
UNREADABLE_ENDPOINT_ERROR = (
    f"Error: --local-llm-base has {UNREADABLE_ADDRESS}, so it is not a usable endpoint.\n{EXPECTED_ENDPOINT_FORMS}"
)
UNUSABLE_ENDPOINT_ERRORS = [
    (
        SECRET_ENDPOINT,
        "Error: --local-llm-base 'http://localhost:8081' is not a usable endpoint.\n"
        f"{WITHHELD_PARTS_NOTE}"
        "An endpoint takes no user name or password; leave them out.\n"
        f"{EXPECTED_ENDPOINT_FORMS}",
        ENDPOINT_SECRETS,
    ),
    *((value, UNREADABLE_ENDPOINT_ERROR, secrets) for value, secrets in UNUSABLE_ENDPOINTS),
]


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
        ("printf 'true\\012agy' | sh", "agy"),
        ("printf '%b' 'true\\0012agy' | sh", "agy"),
        ("printf 'agy\\0121' | sh", "agy"),
        ("bash -c \"eval $'true\\cJagy'\"", "agy"),
        ("printf 'true\\nagy\\ntrue' | sh", "agy"),
        ("echo 'true;' | sed 's/true\\(.*\\)/true\\1agy/' | sh", "agy"),
        ("echo 'x;y' | sed 's/x\\(;\\)y/true\\1agy/' | sh", "agy"),
        ("printf 'true\\001agy\\n' | tr '\\001' '\\n' | sh", "agy"),
        ("printf 'true\\x01agy' | tr '\\001' '\\n' | sh", "agy"),
        ("printf 'true\1agy' | tr '\\001' '\\n' | sh", "agy"),
        ("env -Sagy", "agy"),
        ("env -vSagy", "agy"),
        ("env -S'env\\_agy'", "agy"),
        ("env -S'agy -p x'", "agy"),
        ("--exec=agy", "agy"),
        ("AgY -p hi", "agy"),
        ("xANTIGRAVITYx", "antigravity"),
        ("agyle", "agy"),
        ("pagy", "agy"),
        ("agy2", "agy"),
        ("AGY_LLM_GATEWAY_URL=x claude", "agy"),
        ("printf 'x\\agy'", "agy"),
        ("sed -E 's/(gem )pagy/\\1pagy/' Gemfile", "agy"),
    ],
)
def test_named_program_finds_the_letters_anywhere(command: str, program: str) -> None:
    assert named_program(command, AGY_PROGRAMS) == program


@pytest.mark.parametrize(
    "command",
    [
        "echo hi",
        "claude -p hi",
        "a gy",
        "ag-y",
        "sed 's/\\(a\\)b/\\1/'",
        "sed 's/\\(n\\)/a\\1gy/' f",
    ],
)
def test_named_program_finds_nothing_without_the_letters(command: str) -> None:
    assert named_program(command, AGY_PROGRAMS) is None


@pytest.mark.parametrize(
    ("command", "decided"),
    [
        ("agy -p hi", True),
        ("env -Sagy -p hi", True),
        ("env -vSagy -p hi", True),
        ("env -S'env\\_agy' -p hi", True),
        ("AgY -p hi", True),
        ("echo agyle", True),
        ("bundle exec pagy", True),
        ("# agy", True),
        ("antigravity", True),
        ("echo 'agy", True),
        ("echo hi", False),
        ("claude -p hi", False),
        ("a gy", False),
        ("echo 'x", True),
        ("$'\\x65cho' hi", True),
    ],
)
def test_refusal_and_warning_make_one_decision(command: str, decided: bool) -> None:
    refused = workload_refusal(command, "localhost:8081") is not None
    warned = workload_bypass_warning(command, {"AGY_LLM_GATEWAY_URL": "http://localhost:11434"}, 8080, None) is not None
    assert (refused, warned) == (decided, decided)


def test_refusal_and_warning_search_for_the_same_programs() -> None:
    assert UNVERIFIED_LOCAL_ROUTE_PROGRAMS == AGY_GATEWAY_PROGRAMS == AGY_PROGRAMS


def test_harmless_word_with_the_letters_is_refused_with_a_way_out() -> None:
    refusal = workload_refusal("echo agyle", "localhost:8081")
    assert refusal is not None
    assert "contains the letters 'agy'" in refusal
    assert "write it without these letters" in refusal
    assert "Nothing was started and nothing was sent." in refusal


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("# note\nclaude", "\nclaude"),
        ("echo hi # note\nclaude", "echo hi \nclaude"),
        *((f"echo hi {mark}# note\nclaude", f"echo hi {mark}\nclaude") for mark in ";&|()"),
        ("echo hi # don't", "echo hi "),
        ("echo hi \\\n# don't\nclaude", "echo hi \nclaude"),
        ("echo hi;\\\n\\\n# don't\nclaude", "echo hi;\nclaude"),
        ("echo `# don't`; claude", "echo ``; claude"),
        ("echo hi # `don't`; x\nclaude", "echo hi \nclaude"),
        ("(true)# don't\nclaude", "(true)\nclaude"),
        ("echo $( (true)# don't\n)", "echo $( (true)\n)"),
        ("(true)# in case\nclaude", "(true)\nclaude"),
        ("case x in x) echo;; esac # don't\nclaude", "case x in x) echo;; esac \nclaude"),
        ("case x in x)# don't\nclaude;; esac", "case x in x)\nclaude;; esac"),
        ("case x in (x)# don't\nclaude;; esac", "case x in (x)\nclaude;; esac"),
        ("case $(id -u) in 0)# it's root\nclaude;; esac", "case $(id -u) in 0)\nclaude;; esac"),
        ("echo $(case x in x)# don't\ntrue;; esac)", "echo $(case x in x)\ntrue;; esac)"),
        ("echo case; (true)# don't\nclaude # it's", "echo case; (true)\nclaude "),
        ("echo in case; (true)# don't\ntrue", "echo in case; (true)\ntrue"),
        ("echo $(date) case x; (true)# don't\nclaude", "echo $(date) case x; (true)\nclaude"),
        ("case x in x|esac)# don't\nclaude;; esac", "case x in x|esac)\nclaude;; esac"),
        ("case x in x) echo in esac;; y)# don't\nclaude;; esac", "case x in x) echo in esac;; y)\nclaude;; esac"),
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
        "echo $(true)#x; claude",
        "echo $(true)\\\n#x; claude",
        "echo $((1 + (2)))#x; claude",
        "echo `true`#x; claude",
        "echo $(echo `true`)#x; claude",
        "echo $(case x in x) echo;; esac)#x; claude",
        "(echo $(case x in x) echo;; esac)#x; claude)",
        "echo $(if true; then case x in x) echo;; y) echo\nesac; fi)#x; claude",
        "echo $(case x in x) case y in y) echo;; esac;; esac)#x; claude",
        "echo $(true; \\\ncase x in x) echo;; esac)#x; claude",
        "echo $(case x in esac)#x; claude",
        "echo `case x in x) echo;; esac`#x; claude",
        "echo $(echo case x in y)#x; claude",
        "echo $(echo \\; case x in y)#x; claude",
        "echo $(echo $(date) case x)#x; claude",
        "echo $(echo `date` case x)#x; claude",
        "echo $(echo >case case x)#x; claude",
        "echo $(time -p case x in x) echo;; esac)#x; claude",
        "echo $(function f { case x in x) echo;; esac; })#x; claude",
        "echo $(f() { case x in x) echo;; esac; })#x; claude",
        "echo $(coproc f case x in x) echo;; esac)#x; claude",
        "echo $(for x do case x in x) echo;; esac; done)#x; claude",
        "echo $(if [[ a ]] then case x in x) echo;; esac; fi)#x; claude",
        "echo $(if { true; } then case x in x) echo;; esac; fi)#x; claude",
        "echo $(ca\\\nse x in x) echo;; esac)#x; claude",
        *(
            f"echo $(case x in x) {last} esac)#x; claude"
            for last in (
                "if true; then echo; fi",
                "while false; do echo; done",
                "{ echo; }",
                "(echo)",
                "[[ a ]]",
                "case y in y) echo;; esac",
            )
        ),
        "echo $(case x in x|esac) echo;; esac)#x; claude",
        "echo $(case x in (esac) echo;; esac)#x; claude",
        "echo $(case x in x) echo in esac;; y) echo;; esac)#x; claude",
        "echo $(case in in in) echo;; esac)#x; claude",
        "echo $(case x in @(x|y)) echo;; esac)#x; claude",
        "echo $([[ ( case == case ) && case ]])#x; claude",
        "echo $(a=(case x); echo)#x; claude",
        "echo $((1 | case + 1))#x; claude",
        "a=(1)#x; claude",
        "echo a\\\n#b; claude",
        'echo "a"\\\n#b; claude',
        "echo a\f#b; claude",
        'echo "it\'s"',
        "cut -d$'\\t' -f1",
        "grep 'a$' b 'c\\0d'",
        "l=${l%%#*}; claude",
        "cat <<<EOF; claude",
        "echo $((1 << 2)); claude",
    ],
)
def test_text_without_a_comment_is_kept(command: str) -> None:
    assert text_without_comments(command) == command


@pytest.mark.parametrize(
    "command",
    [
        'x="$(echo "see #12")"; claude -p "$x"',
        'claude -p "$(printf "don\'t stop")"',
        'x="$(echo "a # b")"; claude -p hi',
        'x="`echo \\"it\'s # b\\"`"; claude -p hi',
        'x="`echo "it\'s # b"`"; claude -p hi',
        'echo "$(echo hi # it\'s\n)"; claude -p hi',
        'x="$(echo "$(echo "it\'s # b")")"; claude -p hi',
        "l=${l%% #*}; claude -p hi",
        "l=${x:-a # b}; claude -p hi",
        "FOO=${x:-a # b} claude -p hi",
        'l="${x:-a # b}"; claude -p hi',
        'l="${x:-it\'s # b}"; claude -p hi',
        'l="${x:-"it\'s } # b"}"; claude -p hi',
        'l="${x%\'"\'}"; claude -p hi',
        "l=\"${x[0]%'}'}\"; claude -p hi",
        "l=${x:-`echo it\\'s`}; claude -p hi",
        'l=${x:-$(echo "it\'s")}; claude -p hi',
        'FOO="$(date) x" claude -p hi',
        'echo "$(claude -p hi)"',
        'echo "`claude -p hi`"',
        "cat <<EOF\nit's # b\nEOF\nclaude -p hi",
        "cat <<'EOF' # it's\nit's \\\nEOF\nclaude -p hi",
        "cat <<EOF\nit's \\\nEOF\nEOF\nclaude -p hi",
        "cat <<-EOF\n\tit's\n\tEOF\nclaude -p hi",
        "cat <<\\A <<B\nit's\nA\n\"\nB\nclaude -p hi",
        "claude -p \"$(cat <<'EOF'\nit's\nEOF\n)\"",
        "sh <<'EOF'\nclaude -p \"it's\"\nEOF",
        "sh <<'EOF'\nFOO=\"a b\" claude -p hi\nEOF",
        "sh <<EOF\nFOO='a b' claude -p hi\nEOF",
        "cat <<EOF\nit's $(claude -p hi), it's\nEOF",
        'x="$(printf %s $\'it\\\'s\')"\nclaude -p "$x"',
        "printf %s \"$(printf %s $'it\\'s')\"\nclaude -p hi",
        "printf %s $'a\\\\'\nclaude -p hi",
        "printf %s $'it\\'s'\nclaude -p hi",
        "cat <<EOF\nit's $(claude -p hi)\nEOF",
        "echo $((1 << 2))\nclaude -p hi",
        "((x<<2))\nclaude -p hi",
    ],
)
def test_program_beside_nested_quoting_is_found(command: str) -> None:
    assert text_without_comments(command) is not None
    assert "claude" in shell_command_programs(command)


@pytest.mark.parametrize(
    "command",
    [
        "echo 'x",
        'echo "x',
        "echo x\\",
        "$'\\x61gy'",
        "$'\\141gy'",
        "echo $(true)#x; $'\\x61gy'",
        'echo "$(echo hi"',
        'echo "${x"',
        'echo "`echo \'x`"',
        "echo ${x:-$'\\x61gy'}",
        "echo '" + "a\\" * 5000,
    ],
    ids=[
        "single-quote",
        "double-quote",
        "trailing-backslash",
        "hex",
        "octal",
        "hex-after-inner-hash",
        "unclosed-substitution-in-quotes",
        "unclosed-brace-in-quotes",
        "single-quote-in-quoted-backticks",
        "hex-in-brace",
        "long-unclosed-quote",
    ],
)
def test_unclear_quoting_is_unreadable(command: str) -> None:
    assert text_without_comments(command) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("localhost:8081", "localhost:8081"),
        ("host:8081", "host:8081"),
        ("user:1234", "user:1234"),
        ("localhost:notaport", UNREADABLE_ADDRESS),
        *((value, UNREADABLE_ADDRESS) for value, _ in UNUSABLE_ENDPOINTS),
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


@pytest.mark.parametrize(
    ("value", "ambiguous"),
    [
        *((value, True) for value, _ in UNUSABLE_ENDPOINTS if "@" in value),
        ("http://host/v1?mail=a@b", True),
        ("host:8081", False),
        ("localhost:8081 ", False),
        ("[fe80::1%eth0]:8081", False),
        ("http://localhost:11434/v1", False),
        ("user:password", False),
        (SECRET_ENDPOINT, False),
    ],
)
def test_at_sign_after_the_host_end_reads_ambiguously(value: str, ambiguous: bool) -> None:
    assert reads_ambiguously(value) is ambiguous


@pytest.mark.parametrize(
    ("value", "error"),
    [
        *((value, error) for value, error, _ in UNUSABLE_ENDPOINT_ERRORS),
        ("localhost:notaport", UNREADABLE_ENDPOINT_ERROR),
        (
            "0.0.0.0:8081",
            f"Error: --local-llm-base '0.0.0.0:8081' is not a usable endpoint.\n{EXPECTED_ENDPOINT_FORMS}",
        ),
        (
            "http://0.0.0.0:8081/v1?token=tok3n",
            "Error: --local-llm-base 'http://0.0.0.0:8081' is not a usable endpoint.\n"
            f"{WITHHELD_PARTS_NOTE}{EXPECTED_ENDPOINT_FORMS}",
        ),
        (
            "user@localhost:8081",
            "Error: --local-llm-base 'localhost:8081' is not a usable endpoint.\n"
            f"{WITHHELD_PARTS_NOTE}"
            "An endpoint takes no user name or password; leave them out.\n"
            f"{EXPECTED_ENDPOINT_FORMS}",
        ),
    ],
)
def test_unusable_endpoint_error_names_what_is_withheld_and_refused(value: str, error: str) -> None:
    assert unusable_endpoint_error(value) == error


class TestAgentCommandWithUnusableEndpoint:
    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
        monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        self.spies = _RunnerSpies(monkeypatch)

    @pytest.mark.parametrize("agent_name", ["agy", "claude"])
    @pytest.mark.parametrize("from_env", [False, True], ids=["flag", "env"])
    @pytest.mark.parametrize("unusable", UNUSABLE_ENDPOINT_ERRORS)
    def test_agent_command_with_unusable_endpoint_repeats_no_secret(
        self,
        unusable: tuple[str, str, tuple[str, ...]],
        agent_name: str,
        from_env: bool,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        endpoint, error, secrets = unusable
        if from_env:
            monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        flags = [] if from_env else ["--local-llm-base", endpoint]
        assert _cli_exit_code([agent_name, *flags, "--model", "qwen-x"]) == 1
        captured = capsys.readouterr()
        assert f"{error}\n" in captured.err
        for secret in secrets:
            assert secret not in captured.out + captured.err
        assert self.spies.execute.calls == []


@pytest.mark.parametrize(
    "refused",
    [
        ("host:8081", "'host:8081'", "host:8081", ()),
        *(
            (value, f"declared with {UNREADABLE_ADDRESS}", "<host:port>", secrets)
            for value, secrets in UNUSABLE_ENDPOINTS
        ),
    ],
)
def test_run_agy_refusal_repeats_no_part_of_an_unusable_endpoint(
    refused: tuple[str, str, str, tuple[str, ...]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    endpoint, shown, advised, secrets = refused
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", f"{install_fake_agy(tmp_path).parent}{os.pathsep}{os.defpath}")
    monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
    assert _cli_exit_code(["run", "agy"]) == 1
    captured = capsys.readouterr()
    assert f"the local model server {shown} through 'holon-coherence run'" in captured.err
    assert f"holon-coherence agy --local-llm-base {advised} --model <id>" in captured.err
    for secret in secrets:
        assert secret not in captured.out + captured.err
    assert agy_calls(tmp_path) == []
