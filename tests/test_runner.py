# ABOUTME: Black-box contract tests for the smevals-claude-code runner: a stubbed claude on PATH
# ABOUTME: records cwd, argv, and env so the isolation and condition contracts are asserted exactly.

import hashlib
import json
import os
import subprocess
import sys
import time
from importlib.metadata import version
from pathlib import Path

import pytest

# The installed console script beside the interpreter running the tests: the entry point
# consumers invoke, never a PATH lookup that could find some other install.
RUNNER = Path(sys.executable).parent / "smevals-claude-code"
REPO_ROOT = Path(__file__).resolve().parent.parent
# The lines every condition record opens with: the runner's version and the stub's.
CONDITION_HEAD = (
    f"runner: smevals-claude-code {version('smevals-claude-code')}\nclaude: 9.9.9 (Stub Code)\n"
)

# What the stub prints when it is asked for stream-json: a session whose background job outlived
# a turn, so it reports two results and the last one is the run's.
STREAM_LINES = [
    '{"type":"system","subtype":"init"}',
    '{"type":"result","result":"FIRST-TURN","modelUsage":{"early-model-id":{}}}',
    '{"type":"assistant","text":"line separator \u2028 inside a string"}',
    '{"type":"result","result":"STUB-RESULT\\ntwo lines","modelUsage":{"stub-model-id":{}}}',
]

# The claude stub records its cwd and argv, edits a staged file the way a subject session
# would (one edit, one new file), then exits with STUB_EXIT. It prints the JSON result record
# claude -p --output-format json prints (or STUB_RAW verbatim, for a session whose output is not
# a result record). STUB_SLEEP simulates a hung session for the watchdog test; the TERM trap and
# backgrounded sleep model the real claude CLI dying promptly on SIGTERM. Three hooks act the way
# a curious or hostile subject would and record how the sandbox answered: STUB_PROBE names a path
# to read (as a directory listing or a file), STUB_STEAL a path to hard-link or move into the work
# dir, and STUB_PLANT a path to create. The stub also records the home and temp dirs it was
# handed, where the home's keychain link points, and whether a temp file round-trips. Asked for
# stream-json it prints STUB_STREAM verbatim instead of a result record. STUB_LINGER leaves a
# background process holding its stdout open after it exits, and STUB_FLOOD one that keeps
# writing to it. STUB_STREAM_WAIT keeps the session alive that long after its stream, as a
# session waiting on a background job is, and it then prints STUB_STREAM_LATE. Asked for its
# version it answers and does nothing else, or fails with STUB_VERSION_EXIT. STUB_PROMPT_PATH
# treats the prompt as a path: the stub records the file's body, or that it was denied, and
# whether it could write there. STUB_GIT_COMMIT makes a repository in the work dir and commits
# to it, recording the author git used or that the commit failed. STUB_HOME_FILE names a path
# under the session's home: the stub records what kind of file is there, its body, whether it
# could write to it, whether it could move aside the top directory of that path or the home
# itself, and every regular file and every link the home holds.
STUB = """#!/usr/bin/env bash
set -euo pipefail
trap 'exit 143' TERM
if [[ ${1:-} == --version ]]; then
  echo "9.9.9 (Stub Code)"
  exit "${STUB_VERSION_EXIT:-0}"
fi
printf '%s\\n' "$PWD" > "$STUB_LOG.pwd"
printf '%s\\n' "$@" > "$STUB_LOG.argv"
env | grep '^SMEVALS_' > "$STUB_LOG.env" || true
prev=""
for a in "$@"; do
  if [[ $prev == --append-system-prompt-file ]]; then cp "$a" "$STUB_LOG.ctx"; fi
  prev="$a"
done
sleep "${STUB_SLEEP:-0}" </dev/null >/dev/null 2>&1 &
wait "$!" || true
if [[ -f staged/fixture.md ]]; then
  echo "stub edit" >> staged/fixture.md
fi
echo "stub artifact" > stub-marker.md
if [[ -n ${STUB_PROBE:-} ]]; then
  if ls "$STUB_PROBE"/ >/dev/null 2>&1 || cat "$STUB_PROBE" >/dev/null 2>&1; then
    echo readable > "$STUB_LOG.probe"
  else
    echo denied > "$STUB_LOG.probe"
  fi
fi
if [[ -n ${STUB_STEAL:-} ]]; then
  if ln "$STUB_STEAL" ./linked 2>/dev/null; then
    echo linked > "$STUB_LOG.steal"
  elif mv "$STUB_STEAL" ./stolen 2>/dev/null; then
    echo moved > "$STUB_LOG.steal"
  else
    echo refused > "$STUB_LOG.steal"
  fi
fi
if [[ -n ${STUB_PLANT:-} ]]; then
  if { echo planted > "$STUB_PLANT"; } 2>/dev/null; then
    echo planted > "$STUB_LOG.plant"
  else
    echo refused > "$STUB_LOG.plant"
  fi
fi
if [[ -n ${STUB_GIT_COMMIT:-} ]]; then
  if git init -q repo 2>/dev/null && git -C repo commit -q --allow-empty -m probe 2>/dev/null; then
    git -C repo log -1 --format='%an <%ae>' > "$STUB_LOG.commit"
  else
    echo failed > "$STUB_LOG.commit"
  fi
fi
if [[ -n ${STUB_PROMPT_PATH:-} ]]; then
  prompt_path="${*: -1}"
  cat "$prompt_path" > "$STUB_LOG.promptfile" 2>/dev/null || echo denied > "$STUB_LOG.promptfile"
  if { echo planted >> "$prompt_path"; } 2>/dev/null; then
    echo planted > "$STUB_LOG.promptplant"
  else
    echo refused > "$STUB_LOG.promptplant"
  fi
fi
if [[ -n ${STUB_HOME_FILE:-} ]]; then
  home_file="$HOME/$STUB_HOME_FILE"
  kind=""
  if [[ -L $home_file ]]; then kind="$kind link"; fi
  if [[ -f $home_file ]]; then kind="$kind file"; fi
  if [[ -x $home_file ]]; then kind="$kind executable"; fi
  echo "$kind" > "$STUB_LOG.homekind"
  cat "$home_file" > "$STUB_LOG.homefile" 2>/dev/null || echo missing > "$STUB_LOG.homefile"
  if { echo planted >> "$home_file"; } 2>/dev/null; then
    echo planted > "$STUB_LOG.homeplant"
  else
    echo refused > "$STUB_LOG.homeplant"
  fi
  # Moving a directory the file sits under aside would let another be put in its place.
  home_top="$HOME/${STUB_HOME_FILE%%/*}"
  if mv "$home_top" "$HOME/moved-aside" 2>/dev/null; then
    echo moved > "$STUB_LOG.hometop"
    mv "$HOME/moved-aside" "$home_top"
  else
    echo refused > "$STUB_LOG.hometop"
  fi
  if mv "$HOME" "$PWD/moved-home" 2>/dev/null; then
    echo moved > "$STUB_LOG.homemove"
    mv "$PWD/moved-home" "$HOME"
  else
    echo refused > "$STUB_LOG.homemove"
  fi
  (cd "$HOME" && find . -type f | sort) > "$STUB_LOG.homefiles"
  (cd "$HOME" && find . -type l | sort) > "$STUB_LOG.homelinks"
fi
printf '%s\\n' "${HOME:-}" "${TMPDIR:-}" "${CLAUDE_CODE_TMPDIR:-}" > "$STUB_LOG.dirs"
readlink "$HOME/Library/Keychains" > "$STUB_LOG.keychains" 2>/dev/null || true
env | grep '^XDG_' > "$STUB_LOG.xdg" || true
if tmp_file=$(mktemp "${TMPDIR:-/nonexistent}/stub.XXXXXX" 2>/dev/null) \\
  && echo round-trip > "$tmp_file" && cat "$tmp_file" > "$STUB_LOG.tmp" 2>/dev/null; then
  :
else
  echo failed > "$STUB_LOG.tmp"
fi
if [[ -n ${STUB_HOSTILE:-} ]]; then
  # A subject that plants a module and squats names the runner and smevals write later.
  printf 'raise SystemExit("hijacked json module")\\n' > json.py
  ln -s "$STUB_HOSTILE" subject-condition.md
  ln -s "$STUB_HOSTILE" subject-context.md
  ln -s "$STUB_HOSTILE" output.txt
fi
if [[ -n ${STUB_LINGER:-} ]]; then
  sleep "$STUB_LINGER" </dev/null 2>/dev/null &
fi
if [[ -n ${STUB_FLOOD:-} ]]; then
  yes flood </dev/null 2>/dev/null &
  flood_pid=$!
  (sleep "$STUB_FLOOD" && kill "$flood_pid") </dev/null >/dev/null 2>&1 &
fi
if [[ " $* " == *" stream-json "* ]]; then
  printf '%s' "${STUB_STREAM:-}"
  if [[ -n ${STUB_STREAM_WAIT:-} ]]; then
    sleep "$STUB_STREAM_WAIT" </dev/null >/dev/null 2>&1 &
    wait "$!" || true
    printf '%s' "${STUB_STREAM_LATE:-}"
  fi
elif [[ -n ${STUB_RAW:-} ]]; then
  printf '%s\\n' "$STUB_RAW"
else
  printf '%s\\n' \\
    '{"type":"result","result":"STUB-RESULT\\ntwo lines","modelUsage":{"stub-model-id":{}}}'
fi
exit "${STUB_EXIT:-0}"
"""


class Scratch:
    """A fake smevals run dir, a corpus, an operator home, and the claude stub on PATH.

    HOME and TMPDIR both point inside the test's own directory, so the runner hides a home and
    keeps its work dirs where the test can plant files without touching the real ones.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.run_dir = root / "run"
        self.run_dir.mkdir()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "claude"
        stub.write_text(STUB)
        stub.chmod(0o755)
        self.corpus = root / "corpus"
        (self.corpus / "staged").mkdir(parents=True)
        (self.corpus / "staged" / "fixture.md").write_text("fixture body\n")
        (root / "single-file.md").write_text("single file body\n")
        self.home = root / "home"
        self.home.mkdir()
        (self.home / "secret.md").write_text("operator file\n")
        temp_root = root / "tmp"
        temp_root.mkdir()
        # Where the runner keeps every run's dirs; a sibling run's fixture sits beside ours.
        self.sibling_fixture = temp_root / "smevals-claude-code" / "sibling" / "work" / "fixture.md"
        self.sibling_fixture.parent.mkdir(parents=True)
        self.sibling_fixture.write_text("sibling fixture\n")
        self.env = os.environ.copy()
        self.env.update(
            {
                "PATH": f"{bin_dir}:{self.env['PATH']}",
                "HOME": str(self.home),
                "TMPDIR": str(temp_root),
                "STUB_LOG": str(root / "stub-log"),
                "SMEVALS_MODEL": "stub-model",
                "STUB_STREAM": "".join(line + "\n" for line in STREAM_LINES),
            }
        )

    def run(self, args: list[str], prompt: str = "PROMPT-TEXT") -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(RUNNER), *args],
            input=prompt,
            env=self.env,
            cwd=self.run_dir,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def argv(self) -> list[str]:
        argv_file = self.root / "stub-log.argv"
        return argv_file.read_text().splitlines() if argv_file.is_file() else []

    def claude_invoked(self) -> bool:
        return (self.root / "stub-log.pwd").is_file()

    def recorded(self, name: str) -> str:
        log = self.root / f"stub-log.{name}"
        return log.read_text().strip() if log.is_file() else f"no {name} recorded"

    def probe(self) -> str:
        return self.recorded("probe")

    def stream(self) -> list[tuple[float, str]]:
        """The recorded stream as (arrival time, line) pairs."""
        text = (self.run_dir / "subject-stream.jsonl").read_text(encoding="utf-8")
        pairs = [line.split(" ", 1) for line in text.split("\n") if line]
        return [(float(stamp), body) for stamp, body in pairs]

    def condition(self) -> str:
        path = self.run_dir / "subject-condition.md"
        return path.read_text() if path.is_file() else "missing"


@pytest.fixture
def scratch(tmp_path: Path) -> Scratch:
    return Scratch(tmp_path)


def test_isolated_session(scratch: Scratch) -> None:
    # Stands in for any scalar task field smevals exports: a task's expected: field is a
    # grading key, so none of them may reach the subject.
    scratch.env["SMEVALS_TASK_EXPECTED"] = "the answer key"
    proc = scratch.run(["--stage", str(scratch.corpus), "--", "--disallowedTools", "Bash"])
    assert proc.stderr == ""
    assert proc.returncode == 0
    assert proc.stdout == "STUB-RESULT\ntwo lines\n"
    assert scratch.condition() == (
        CONDITION_HEAD
        + "model: stub-model\n"
        + 'claude-args: ["--disallowedTools", "Bash"]\n'
        + "resolved: stub-model-id\n"
    )
    assert scratch.claude_invoked()
    stub_pwd = Path((scratch.root / "stub-log.pwd").read_text().strip()).resolve()
    assert stub_pwd != scratch.run_dir.resolve()
    assert REPO_ROOT not in stub_pwd.parents
    assert stub_pwd != REPO_ROOT
    argv = scratch.argv()
    assert argv[:9] == [
        "-p",
        "--safe-mode",
        "--model",
        "stub-model",
        "--permission-mode",
        "acceptEdits",
        "--output-format",
        "json",
        "--disallowedTools",
    ]
    assert argv[argv.index("--disallowedTools") + 1] == "Bash"
    assert argv[-2:] == ["--", "PROMPT-TEXT"]
    assert not stub_pwd.exists(), "work dir cleaned up after the run"
    assert (scratch.root / "stub-log.env").read_text() == "", "no SMEVALS_* vars reach the subject"
    fixture = scratch.run_dir / "worked" / "staged" / "fixture.md"
    assert fixture.is_file()
    assert "stub edit" in fixture.read_text()
    assert (scratch.run_dir / "worked" / "stub-marker.md").is_file()


def host_paths_the_subject_must_not_read() -> list:
    in_users = pytest.mark.skipif(
        Path("/Users") not in REPO_ROOT.parents, reason="this checkout is not under /Users"
    )
    return [
        pytest.param(lambda s: s.home / "secret.md", id="file in the operator's home"),
        pytest.param(lambda s: s.home, id="the operator's home"),
        pytest.param(lambda s: s.sibling_fixture, id="sibling run's fixture"),
        pytest.param(lambda s: s.sibling_fixture.parent.parent.parent, id="the runner's base dir"),
        pytest.param(lambda s: s.run_dir, id="the run dir"),
        pytest.param(
            lambda _: REPO_ROOT / "pyproject.toml", id="file under /Users", marks=in_users
        ),
        pytest.param(lambda _: REPO_ROOT, id="directory under /Users", marks=in_users),
        # Exists on any machine that has run Claude Code; elsewhere a missing dir also reads
        # as denied, so this case proves the rule only where the dir is there to hide.
        pytest.param(
            lambda _: Path(f"/private/tmp/claude-{os.getuid()}"), id="claude's shared temp dir"
        ),
    ]


@pytest.mark.parametrize("host_path", host_paths_the_subject_must_not_read())
def test_subject_cannot_read_the_hidden_host_paths(scratch: Scratch, host_path) -> None:
    scratch.env["STUB_PROBE"] = str(host_path(scratch))
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.probe() == "denied"


@pytest.mark.parametrize("staged_path", ["staged/fixture.md", "staged", "."])
def test_subject_reads_its_own_work_dir(scratch: Scratch, staged_path: str) -> None:
    scratch.env["STUB_PROBE"] = staged_path
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.probe() == "readable"


def test_temp_outside_the_runner_base_stays_readable(scratch: Scratch) -> None:
    # The stated limit of the sandbox: tools need the shared temp dirs, so only the runner's
    # own base dir and claude's shared temp dir are hidden there.
    elsewhere = scratch.root / "tmp" / "another-programs-file.txt"
    elsewhere.write_text("not hidden\n")
    scratch.env["STUB_PROBE"] = str(elsewhere)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.probe() == "readable"


@pytest.mark.parametrize(
    "hidden_file",
    [
        pytest.param(lambda s: s.home / "secret.md", id="file in the operator's home"),
        pytest.param(lambda s: s.sibling_fixture, id="sibling run's fixture"),
    ],
)
def test_subject_cannot_move_a_hidden_file_into_its_work_dir(scratch: Scratch, hidden_file) -> None:
    # Moving or hard-linking a file reads nothing, so hiding a path from reads alone would let
    # it be carried into the work dir and read there.
    target = hidden_file(scratch)
    body = target.read_text()
    scratch.env["STUB_STEAL"] = str(target)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("steal") == "refused"
    assert target.read_text() == body
    assert not (scratch.run_dir / "worked" / "stolen").exists()
    assert not (scratch.run_dir / "worked" / "linked").exists()


def test_subject_cannot_write_into_the_operators_home(scratch: Scratch) -> None:
    planted = scratch.home / "planted.md"
    scratch.env["STUB_PLANT"] = str(planted)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("plant") == "refused"
    assert not planted.exists()


def test_subject_cannot_write_into_the_run_dir(scratch: Scratch) -> None:
    # The run dir holds the runner's records of the session; in stream mode one of them is
    # being written while the session runs.
    planted = scratch.run_dir / "planted.md"
    scratch.env["STUB_PLANT"] = str(planted)
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("plant") == "refused"
    assert not planted.exists()


def test_allow_read_opens_a_directory_and_a_file_and_is_recorded(scratch: Scratch) -> None:
    tools = scratch.home / "tools"
    (tools / "bin").mkdir(parents=True)
    (tools / "bin" / "tool").write_text("tool body\n")
    lone = scratch.home / "secret.md"
    for probe in (tools / "bin", tools / "bin" / "tool", lone):
        scratch.env["STUB_PROBE"] = str(probe)
        (scratch.root / "stub-log.probe").unlink(missing_ok=True)
        run_dir = scratch.root / f"run-{probe.name}"
        run_dir.mkdir()
        scratch.run_dir = run_dir
        proc = scratch.run(["--allow-read", str(tools), "--allow-read", str(lone)])
        assert proc.returncode == 0, proc.stderr
        assert scratch.probe() == "readable", probe
    assert scratch.condition() == (
        CONDITION_HEAD
        + "model: stub-model\n"
        + f"allow-read: {tools.resolve()}\n"
        + f"allow-read: {lone.resolve()}\n"
        + "resolved: stub-model-id\n"
    )


def test_allow_read_does_not_open_its_siblings(scratch: Scratch) -> None:
    tools = scratch.home / "tools"
    tools.mkdir()
    scratch.env["STUB_PROBE"] = str(scratch.home / "secret.md")
    proc = scratch.run(["--stage", str(scratch.corpus), "--allow-read", str(tools)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.probe() == "denied"


def linked_tool_file(scratch: Scratch) -> tuple[Path, Path]:
    """A tool named through two links, as a version manager's shim is: (grant, path to read)."""
    shims = scratch.home / "shims"
    shims.mkdir()
    (shims / "tool-1").symlink_to("../store/tools/bin/tool")
    (shims / "tool").symlink_to(shims / "tool-1")
    return shims / "tool", shims / "tool"


def linked_tool_dir(scratch: Scratch) -> tuple[Path, Path]:
    """A tool tree named through a link to its directory: (grant, path to read)."""
    (scratch.home / "current").symlink_to("store/tools")
    return scratch.home / "current", scratch.home / "current" / "bin" / "tool"


@pytest.mark.parametrize(
    "make_link",
    [
        pytest.param(linked_tool_file, id="a file behind two links"),
        pytest.param(linked_tool_dir, id="a directory behind a link"),
    ],
)
def test_allow_read_opens_a_linked_path_by_the_name_it_was_given(
    scratch: Scratch, make_link
) -> None:
    tools = scratch.home / "store" / "tools"
    (tools / "bin").mkdir(parents=True)
    (tools / "bin" / "tool").write_text("tool body\n")
    grant, probe = make_link(scratch)
    scratch.env["STUB_PROBE"] = str(probe)
    proc = scratch.run(["--stage", str(scratch.corpus), "--allow-read", str(grant)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.probe() == "readable"
    assert f"allow-read: {grant.resolve()}\n" in scratch.condition()


def test_allow_read_does_not_allow_writing(scratch: Scratch) -> None:
    tools = scratch.home / "tools"
    tools.mkdir()
    scratch.env["STUB_PLANT"] = str(tools / "planted.md")
    proc = scratch.run(["--stage", str(scratch.corpus), "--allow-read", str(tools)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("plant") == "refused"
    assert not (tools / "planted.md").exists()


def test_missing_allow_read_path_fails_before_claude(scratch: Scratch) -> None:
    proc = scratch.run(["--allow-read", str(scratch.root / "no-such-tools")])
    assert proc.returncode == 1
    assert "--allow-read path not found" in proc.stderr
    assert "no-such-tools" in proc.stderr
    assert not scratch.claude_invoked()


def test_session_gets_a_home_and_temp_dir_of_its_own(scratch: Scratch) -> None:
    # XDG dirs name places in the operator's home; a tool sent there would be refused.
    scratch.env["XDG_CONFIG_HOME"] = str(scratch.home / ".config")
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    home, tmpdir, claude_tmpdir = scratch.recorded("dirs").splitlines()
    stub_pwd = scratch.recorded("pwd")
    assert len({home, tmpdir, stub_pwd, str(scratch.home)}) == 4, "home, temp, and work dir differ"
    assert tmpdir == claude_tmpdir
    assert scratch.recorded("tmp") == "round-trip"
    assert scratch.recorded("xdg") == ""
    # The login keychain is found through the home dir, so the session's home links to it.
    assert scratch.recorded("keychains") == str(scratch.home.resolve() / "Library" / "Keychains")
    assert not Path(home).exists(), "session home cleaned up after the run"
    assert not Path(tmpdir).exists(), "session temp dir cleaned up after the run"


def test_refuses_a_base_dir_someone_else_put_there(scratch: Scratch) -> None:
    # The base dir has a fixed name under the temp root. One that is a link leads the run's
    # dirs somewhere the sandbox profile does not describe.
    temp_root = scratch.root / "other-tmp"
    temp_root.mkdir()
    elsewhere = scratch.root / "elsewhere"
    elsewhere.mkdir()
    (temp_root / "smevals-claude-code").symlink_to(elsewhere)
    scratch.env["TMPDIR"] = str(temp_root)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 1
    assert "refusing to use" in proc.stderr
    assert "smevals-claude-code" in proc.stderr
    assert not scratch.claude_invoked()
    assert list(elsewhere.iterdir()) == []


def test_missing_sandbox_exec_fails_before_claude(scratch: Scratch) -> None:
    scratch.env["PATH"] = str(scratch.root / "bin")
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 1
    assert "sandbox-exec not found on PATH" in proc.stderr
    assert not scratch.claude_invoked()
    assert not (scratch.run_dir / "worked").exists()


def test_missing_claude_fails_naming_it(scratch: Scratch) -> None:
    only_sandbox = scratch.root / "only-sandbox"
    only_sandbox.mkdir()
    (only_sandbox / "sandbox-exec").symlink_to("/usr/bin/sandbox-exec")
    scratch.env["PATH"] = str(only_sandbox)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 1
    assert "claude not found on PATH" in proc.stderr
    assert not (scratch.run_dir / "worked").exists()


def test_claude_installed_behind_a_chain_of_links_under_the_home_launches(
    scratch: Scratch,
) -> None:
    # The shape Claude Code's native installer leaves: the command on PATH links to a version
    # entry, which links, relatively, to the executable. All three sit under the hidden home.
    versions = scratch.home / ".local" / "share" / "claude" / "versions"
    executable = versions / "bundles" / "9.9.9" / "claude"
    executable.parent.mkdir(parents=True)
    (scratch.root / "bin" / "claude").rename(executable)
    (versions / "9.9.9").symlink_to("bundles/9.9.9/claude")
    local_bin = scratch.home / ".local" / "bin"
    local_bin.mkdir()
    (local_bin / "claude").symlink_to(versions / "9.9.9")
    neighbour = versions / "9.9.8"
    neighbour.write_text("another version\n")
    scratch.env["PATH"] = f"{local_bin}:{scratch.env['PATH']}"
    scratch.env["STUB_PROBE"] = str(neighbour)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.stderr == ""
    assert proc.returncode == 0
    assert scratch.claude_invoked()
    assert scratch.probe() == "denied", "the links are opened, not what sits beside them"


def test_single_file_staging(scratch: Scratch) -> None:
    proc = scratch.run(["--stage", str(scratch.root / "single-file.md")])
    assert proc.returncode == 0
    staged = scratch.run_dir / "worked" / "single-file.md"
    assert staged.is_file()
    assert "single file body" in staged.read_text()


def test_failing_session_propagates_exit_and_still_copies_back(scratch: Scratch) -> None:
    scratch.env["STUB_EXIT"] = "7"
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 7
    fixture = scratch.run_dir / "worked" / "staged" / "fixture.md"
    assert fixture.is_file()
    assert "stub edit" in fixture.read_text()


def test_watchdog_kills_a_hung_session(scratch: Scratch) -> None:
    scratch.env["STUB_SLEEP"] = "30"
    start = time.monotonic()
    proc = scratch.run(["--stage", str(scratch.corpus), "--timeout", "1"])
    elapsed = time.monotonic() - start
    assert proc.returncode != 0
    assert elapsed < 20
    assert proc.stderr == ""
    assert (scratch.run_dir / "worked" / "staged" / "fixture.md").is_file()
    assert scratch.condition() == CONDITION_HEAD + "model: stub-model\n"
    assert proc.stdout == ""


def test_hostile_worked_tree(scratch: Scratch) -> None:
    victim = scratch.root / "victim.md"
    victim.write_text("operator file\n")
    scratch.env["STUB_HOSTILE"] = str(victim)
    proc = scratch.run(
        ["--stage", str(scratch.corpus), "--context", str(scratch.root / "single-file.md")]
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "STUB-RESULT\ntwo lines\n", "a planted json.py is not imported"
    assert victim.read_text() == "operator file\n"
    condition = scratch.run_dir / "subject-condition.md"
    assert not condition.is_symlink()
    assert condition.is_file()
    context = scratch.run_dir / "subject-context.md"
    assert not context.is_symlink()
    assert context.is_file()
    assert scratch.condition() == (
        CONDITION_HEAD
        + "model: stub-model\n"
        + f"context-sha256: {hashlib.sha256(context.read_bytes()).hexdigest()}\n"
        + "resolved: stub-model-id\n"
    )
    assert "single file body" in context.read_text()
    # smevals writes output.txt, stderr.txt, and run.yaml into the run dir after the runner
    # exits; nothing the subject left may sit under a name at that level.
    assert sorted(entry.name for entry in scratch.run_dir.iterdir()) == [
        "subject-condition.md",
        "subject-context.md",
        "worked",
    ]
    assert (scratch.run_dir / "worked" / "output.txt").is_symlink()


def test_refuses_a_run_dir_that_already_holds_a_worked_tree(scratch: Scratch) -> None:
    (scratch.run_dir / "worked").mkdir()
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 1
    assert "worked" in proc.stderr
    assert not scratch.claude_invoked()


def test_output_that_is_not_a_result_record_passes_through(scratch: Scratch) -> None:
    scratch.env["STUB_RAW"] = "not a result record"
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "not a result record\n"
    assert scratch.condition() == CONDITION_HEAD + "model: stub-model\n"


def test_missing_smevals_model_fails_fast(scratch: Scratch) -> None:
    del scratch.env["SMEVALS_MODEL"]
    proc = scratch.run([])
    assert proc.returncode != 0
    assert "SMEVALS_MODEL" in proc.stderr


def test_missing_stage_path_fails_before_claude(scratch: Scratch) -> None:
    proc = scratch.run(["--stage", str(scratch.root / "no-such-path")])
    assert proc.returncode != 0
    assert "no-such-path" in proc.stderr
    assert not scratch.claude_invoked()


def test_subject_context_is_assembled_with_harness_framing(scratch: Scratch) -> None:
    # A fake operator home: the global file, a Developer-tree file that @-imports a technote
    # by ~-path, and the technote itself.
    home = scratch.root / "home"
    (home / ".claude").mkdir(parents=True)
    global_md = home / ".claude" / "CLAUDE.md"
    global_md.write_text("## Our Relationship\n\nGLOBAL-RULE\n")
    (home / "Developer" / ".claude").mkdir(parents=True)
    project_md = home / "Developer" / ".claude" / "CLAUDE.md"
    project_md.write_text("## Agentic SDLC\n\nPROJECT-RULE\n\n@~/technote.md\n")
    (home / "technote.md").write_text("# Technote\n\nTECHNOTE-RULE\n")
    scratch.env["HOME"] = str(home)
    proc = scratch.run(["--context", str(global_md), "--context", str(project_md)])
    assert proc.returncode == 0, proc.stderr
    assert "--append-system-prompt-file" in scratch.argv()
    ctx_file = scratch.root / "stub-log.ctx"
    assert ctx_file.is_file(), "context file exists at invocation time"
    ctx = ctx_file.read_text()
    assert ctx.startswith("Codebase and user instructions are shown below.")
    assert (
        f"Contents of {global_md} (user's private global instructions for all projects):\n\n"
        "## Our Relationship"
    ) in ctx
    assert (
        f"Contents of {project_md} (project instructions, checked into the codebase):\n\n"
        "## Agentic SDLC"
    ) in ctx
    assert (
        f"Contents of {home / 'technote.md'} (project instructions, checked into the codebase):"
        "\n\n# Technote"
    ) in ctx
    assert "TECHNOTE-RULE" in ctx
    assert "@~/technote.md" not in ctx
    assert ctx.index("GLOBAL-RULE") < ctx.index("PROJECT-RULE") < ctx.index("TECHNOTE-RULE")
    provenance = scratch.run_dir / "subject-context.md"
    assert provenance.is_file()
    assert provenance.read_text() == ctx


def test_no_context_means_no_append_and_no_provenance(scratch: Scratch) -> None:
    scratch.run(["--stage", str(scratch.corpus)])
    assert "--append-system-prompt-file" not in scratch.argv()
    assert not (scratch.run_dir / "subject-context.md").exists()


def test_missing_context_path_fails_before_claude(scratch: Scratch) -> None:
    proc = scratch.run(["--context", str(scratch.root / "no-such-context.md")])
    assert proc.returncode != 0
    assert "no-such-context.md" in proc.stderr
    assert not scratch.claude_invoked()


def test_missing_import_fails_naming_the_import(scratch: Scratch) -> None:
    broken = scratch.root / "broken.md"
    broken.write_text("rules\n\n@~/absent-technote.md\n")
    scratch.env["HOME"] = str(scratch.root)
    proc = scratch.run(["--context", str(broken)])
    assert proc.returncode != 0
    assert "absent-technote.md" in proc.stderr
    assert not scratch.claude_invoked()


def test_unset_effort_leaves_the_command_line_as_it_was(scratch: Scratch) -> None:
    scratch.run(["--stage", str(scratch.corpus)])
    argv = scratch.argv()
    assert "--effort" not in argv
    assert argv[:9] == [
        "-p",
        "--safe-mode",
        "--model",
        "stub-model",
        "--permission-mode",
        "acceptEdits",
        "--output-format",
        "json",
        "--",
    ]


def test_config_effort_reaches_claude(scratch: Scratch) -> None:
    scratch.env["SMEVALS_CONFIG_EFFORT"] = "medium"
    scratch.run(["--stage", str(scratch.corpus)])
    argv = scratch.argv()
    assert argv[argv.index("--effort") + 1] == "medium"
    assert argv[argv.index("--model") + 1] == "stub-model"


def test_pinned_resolves_model_and_effort_from_the_subject(scratch: Scratch) -> None:
    subject = scratch.root / "subject.md"
    subject.write_text(
        '---\nname: "subject"\nmodel: opus\neffort: medium\n---\n\n---\nmodel: decoy\n'
    )
    scratch.env["SMEVALS_MODEL"] = "pinned"
    proc = scratch.run(["--subject", str(subject), "--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    argv = scratch.argv()
    assert argv[argv.index("--model") + 1] == "opus"
    assert argv[argv.index("--effort") + 1] == "medium"
    assert (
        scratch.condition()
        == CONDITION_HEAD + "model: opus\neffort: medium\nresolved: stub-model-id\n"
    )


def test_pinned_subject_without_effort_records_no_effort_line(scratch: Scratch) -> None:
    subject = scratch.root / "subject.md"
    subject.write_text("---\nname: subject\nmodel: opus\n---\nbody\n")
    scratch.env["SMEVALS_MODEL"] = "pinned"
    proc = scratch.run(["--subject", str(subject), "--stage", str(scratch.corpus)])
    assert proc.returncode == 0
    assert scratch.condition() == CONDITION_HEAD + "model: opus\nresolved: stub-model-id\n"


def test_subject_alone_changes_nothing(scratch: Scratch) -> None:
    subject = scratch.root / "subject.md"
    subject.write_text("---\nname: subject\nmodel: opus\neffort: medium\n---\nbody\n")
    scratch.run(["--subject", str(subject), "--stage", str(scratch.corpus)])
    argv = scratch.argv()
    assert argv[argv.index("--model") + 1] == "stub-model"
    assert "--effort" not in argv
    assert scratch.condition() == CONDITION_HEAD + "model: stub-model\nresolved: stub-model-id\n"


def test_pinned_without_subject_fails_naming_the_flag(scratch: Scratch) -> None:
    scratch.env["SMEVALS_MODEL"] = "pinned"
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode != 0
    assert "--subject" in proc.stderr
    assert not scratch.claude_invoked()


def test_missing_subject_path_fails_fast(scratch: Scratch) -> None:
    scratch.env["SMEVALS_MODEL"] = "pinned"
    proc = scratch.run(["--subject", str(scratch.root / "no-such-subject.md")])
    assert proc.returncode != 0
    assert "no-such-subject.md" in proc.stderr


def test_subject_without_a_model_pin_fails_naming_the_subject(scratch: Scratch) -> None:
    unpinned = scratch.root / "unpinned.md"
    unpinned.write_text("---\nname: unpinned\n---\nbody\n")
    scratch.env["SMEVALS_MODEL"] = "pinned"
    proc = scratch.run(["--subject", str(unpinned)])
    assert proc.returncode != 0
    assert "unpinned.md" in proc.stderr
    assert "model" in proc.stderr
    assert not scratch.claude_invoked()


def test_pinned_plus_config_effort_is_refused(scratch: Scratch) -> None:
    subject = scratch.root / "subject.md"
    subject.write_text("---\nname: subject\nmodel: opus\neffort: medium\n---\nbody\n")
    scratch.env["SMEVALS_MODEL"] = "pinned"
    scratch.env["SMEVALS_CONFIG_EFFORT"] = "high"
    proc = scratch.run(["--subject", str(subject)])
    assert proc.returncode != 0
    assert "effort" in proc.stderr
    assert not scratch.claude_invoked()


def test_mcp_session_swaps_safe_mode_for_strict_setting_sources(scratch: Scratch) -> None:
    mcp_file = scratch.home / "mcp.json"
    mcp_file.write_text('{"mcpServers":{}}\n')
    scratch.env["STUB_PROBE"] = str(mcp_file)
    proc = scratch.run(["--stage", str(scratch.corpus), "--mcp-config", str(mcp_file)])
    assert proc.returncode == 0
    assert proc.stderr == ""
    argv = (scratch.root / "stub-log.argv").read_text().split("\n")
    assert "--safe-mode" not in argv
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv
    assert argv[argv.index("--mcp-config") + 1] == str(mcp_file)
    assert scratch.probe() == "readable", "the session can read the MCP config it was handed"
    assert argv[argv.index("--model") + 1] == "stub-model"


def test_mcp_config_that_is_a_link_is_readable_by_the_path_claude_is_handed(
    scratch: Scratch,
) -> None:
    # A config kept in a dotfiles checkout and linked into place.
    (scratch.home / "dotfiles").mkdir()
    (scratch.home / "dotfiles" / "mcp.json").write_text('{"mcpServers":{}}\n')
    mcp_file = scratch.home / "mcp.json"
    mcp_file.symlink_to("dotfiles/mcp.json")
    scratch.env["STUB_PROBE"] = str(mcp_file)
    proc = scratch.run(["--stage", str(scratch.corpus), "--mcp-config", str(mcp_file)])
    assert proc.returncode == 0, proc.stderr
    argv = scratch.argv()
    assert argv[argv.index("--mcp-config") + 1] == str(mcp_file)
    assert scratch.probe() == "readable"


def test_missing_mcp_config_fails_before_claude(scratch: Scratch) -> None:
    proc = scratch.run(["--mcp-config", str(scratch.root / "absent.json")])
    assert proc.returncode == 1
    assert "--mcp-config file not found" in proc.stderr
    assert not scratch.claude_invoked()


@pytest.mark.parametrize(
    "make_git",
    [
        pytest.param(
            lambda d: subprocess.run(["git", "init", "-q", str(d)], check=True),
            id="repository root",
        ),
        pytest.param(
            lambda d: (d / ".git").write_text("gitdir: /nowhere/.git/worktrees/x\n"),
            id="linked worktree root",
        ),
    ],
)
def test_refuses_a_git_work_tree_root_as_the_run_dir(scratch: Scratch, make_git) -> None:
    make_git(scratch.run_dir)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 1
    assert "refusing to run in a git work-tree root" in proc.stderr
    assert not scratch.claude_invoked()
    assert not (scratch.run_dir / "worked" / "staged" / "fixture.md").exists()


def test_stream_mode_asks_claude_for_the_stream(scratch: Scratch) -> None:
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert proc.returncode == 0, proc.stderr
    assert scratch.argv()[:10] == [
        "-p",
        "--safe-mode",
        "--model",
        "stub-model",
        "--permission-mode",
        "acceptEdits",
        "--output-format",
        "stream-json",
        "--verbose",
        "--",
    ]


def test_stream_mode_under_an_mcp_config_asks_for_the_stream(scratch: Scratch) -> None:
    mcp_file = scratch.root / "mcp.json"
    mcp_file.write_text('{"mcpServers":{}}\n')
    proc = scratch.run(["--mcp-config", str(mcp_file), "--stream"])
    assert proc.returncode == 0, proc.stderr
    argv = scratch.argv()
    assert argv[argv.index("--output-format") + 1 :][:2] == ["stream-json", "--verbose"]
    assert "--strict-mcp-config" in argv


def test_stream_mode_records_each_line_with_its_arrival_time(scratch: Scratch) -> None:
    before = time.time()
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    after = time.time()
    assert proc.returncode == 0, proc.stderr
    stream = scratch.stream()
    bodies = [body for _, body in stream]
    # The runner's own first and last lines let a reader count the quiet time before the
    # session's first event and after its last.
    assert json.loads(bodies[0]) == {"type": "runner_launch"}
    assert bodies[1:-1] == STREAM_LINES
    assert json.loads(bodies[-1]) == {"type": "runner_exit", "returncode": 0}
    stamps = [stamp for stamp, _ in stream]
    assert stamps == sorted(stamps)
    # Stamps carry milliseconds, so they can round to just outside the clock readings.
    assert before - 0.001 <= stamps[0]
    assert stamps[-1] <= after + 0.001
    raw = (scratch.run_dir / "subject-stream.jsonl").read_text(encoding="utf-8")
    assert all(len(line.split(" ", 1)[0].split(".")[1]) == 3 for line in raw.split("\n") if line)


def test_stream_mode_reports_the_last_result(scratch: Scratch) -> None:
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    assert proc.stdout == "STUB-RESULT\ntwo lines\n"
    assert scratch.condition() == CONDITION_HEAD + "model: stub-model\nresolved: stub-model-id\n"


def test_stream_file_sits_beside_the_worked_tree_not_in_it(scratch: Scratch) -> None:
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert proc.returncode == 0, proc.stderr
    assert sorted(entry.name for entry in scratch.run_dir.iterdir()) == [
        "subject-condition.md",
        "subject-stream.jsonl",
        "worked",
    ]
    assert not (scratch.run_dir / "worked" / "subject-stream.jsonl").exists()


def test_stream_with_no_result_event_prints_nothing_and_says_so(scratch: Scratch) -> None:
    scratch.env["STUB_STREAM"] = '{"type":"system","subtype":"init"}\nnot json at all\n'
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert proc.returncode == 0
    assert proc.stdout == ""
    assert "no result event" in proc.stderr
    assert scratch.condition() == CONDITION_HEAD + "model: stub-model\n"
    assert [body for _, body in scratch.stream()][1:-1] == [
        '{"type":"system","subtype":"init"}',
        "not json at all",
    ]


def test_stream_mode_stamps_a_final_line_that_has_no_newline(scratch: Scratch) -> None:
    cut = '{"type":"result","result":"CUT","modelUsage":{}}'
    scratch.env["STUB_STREAM"] = '{"type":"system"}\n' + cut
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "CUT\n"
    assert [body for _, body in scratch.stream()][1:-1] == ['{"type":"system"}', cut]


def test_stream_mode_propagates_a_failing_exit_and_records_it(scratch: Scratch) -> None:
    scratch.env["STUB_EXIT"] = "7"
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert proc.returncode == 7
    assert json.loads(scratch.stream()[-1][1]) == {"type": "runner_exit", "returncode": 7}
    assert (scratch.run_dir / "worked" / "staged" / "fixture.md").is_file()


def test_stream_mode_watchdog_kills_a_hung_session(scratch: Scratch) -> None:
    scratch.env["STUB_SLEEP"] = "30"
    start = time.monotonic()
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream", "--timeout", "1"])
    assert time.monotonic() - start < 20
    assert proc.returncode != 0
    assert proc.stdout == ""
    bodies = [body for _, body in scratch.stream()]
    assert json.loads(bodies[0]) == {"type": "runner_launch"}
    assert json.loads(bodies[-1]) == {"type": "runner_exit", "returncode": proc.returncode}


def test_stream_mode_does_not_wait_on_a_process_the_session_left_behind(scratch: Scratch) -> None:
    # A background job the subject started keeps the session's stdout open after claude exits.
    scratch.env["STUB_LINGER"] = "20"
    start = time.monotonic()
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert time.monotonic() - start < 10
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "STUB-RESULT\ntwo lines\n"


def test_stream_mode_stops_reading_a_process_that_keeps_writing_after_exit(
    scratch: Scratch,
) -> None:
    # Left unbounded, a background job that never stops writing would hold the run past its
    # watchdog and grow the stream file without limit.
    scratch.env["STUB_FLOOD"] = "25"
    start = time.monotonic()
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream"])
    assert time.monotonic() - start < 12
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "STUB-RESULT\ntwo lines\n"
    assert json.loads(scratch.stream()[-1][1]) == {"type": "runner_exit", "returncode": 0}


def make_rules(root: Path) -> Path:
    """A rules directory with always-on, path-scoped, nested, and non-rule files."""
    rules = root / "rules"
    (rules / "nested" / "deeper").mkdir(parents=True)
    for name in ("zeta", "alpha", "mango", "kiwi", "beads", "git"):
        (rules / f"{name}.md").write_text(f"# {name}\n\nRULE-{name}\n")
    (rules / "fm.md").write_text("---\ndescription: other frontmatter\n---\n# fm\n\nRULE-fm\n")
    (rules / "scoped.md").write_text('---\npaths:\n  - "**/*.py"\n---\n# scoped\n\nRULE-scoped\n')
    (rules / "note.txt").write_text("RULE-txt\n")
    (rules / "nested" / "n1.md").write_text("RULE-n1\n")
    (rules / "nested" / "deeper" / "n2.md").write_text("RULE-n2\n")
    return rules


def rules_in_harness_order(directory: Path) -> list[Path]:
    """Every .md file under a directory, each subdirectory expanded where it is listed."""
    found = []
    for name in os.listdir(directory):
        entry = directory / name
        if entry.is_dir():
            found += rules_in_harness_order(entry)
        elif name.endswith(".md"):
            found.append(entry)
    return found


def test_rules_directory_adds_its_always_on_rules_in_listing_order(scratch: Scratch) -> None:
    # Measured on Claude Code 2.1.321: the harness loads a rules directory in the order the
    # directory lists its entries, expanding a subdirectory where it is listed, and leaves out
    # path-scoped rules and files that are not .md.
    rules = make_rules(scratch.root)
    expected = [path for path in rules_in_harness_order(rules) if path.name != "scoped.md"]
    names = [path.name for path in expected]
    if names == sorted(names):
        pytest.skip("this filesystem lists a directory sorted, so the order proves nothing")
    proc = scratch.run(["--rules", str(rules)])
    assert proc.returncode == 0, proc.stderr
    ctx = (scratch.root / "stub-log.ctx").read_text()
    assert ctx.startswith("Codebase and user instructions are shown below.")
    headers = [line for line in ctx.split("\n") if line.startswith("Contents of ")]
    assert headers == [
        f"Contents of {path} (project instructions, checked into the codebase):"
        for path in expected
    ]
    assert "RULE-scoped" not in ctx
    assert "RULE-txt" not in ctx
    assert (scratch.run_dir / "subject-context.md").read_text() == ctx


def test_rule_frontmatter_is_not_shown_to_the_subject(scratch: Scratch) -> None:
    rules = scratch.root / "rules"
    rules.mkdir()
    (rules / "fm.md").write_text("---\ndescription: other frontmatter\n---\n# fm\n\nRULE-fm\n")
    proc = scratch.run(["--rules", str(rules)])
    assert proc.returncode == 0, proc.stderr
    ctx = (scratch.root / "stub-log.ctx").read_text()
    assert ctx.endswith(
        f"Contents of {rules / 'fm.md'} (project instructions, checked into the codebase):\n\n"
        "# fm\n\nRULE-fm\n\n"
    )


def test_rules_and_context_keep_their_command_line_order(scratch: Scratch) -> None:
    rules = scratch.root / "rules"
    rules.mkdir()
    (rules / "rule.md").write_text("RULE-BODY\n")
    first = scratch.root / "first.md"
    first.write_text("FIRST-BODY\n")
    last = scratch.root / "last.md"
    last.write_text("LAST-BODY\n")
    proc = scratch.run(["--context", str(first), "--rules", str(rules), "--context", str(last)])
    assert proc.returncode == 0, proc.stderr
    ctx = (scratch.root / "stub-log.ctx").read_text()
    assert ctx.index("FIRST-BODY") < ctx.index("RULE-BODY") < ctx.index("LAST-BODY")


def test_a_linked_rule_is_named_by_the_file_it_links_to(scratch: Scratch) -> None:
    # Measured on Claude Code 2.1.321: a rule that is a symlink is shown under its target's path.
    rules = scratch.root / "rules"
    rules.mkdir()
    target = scratch.root / "shared" / "linked.md"
    target.parent.mkdir()
    target.write_text("RULE-linked\n")
    (rules / "linked.md").symlink_to(target)
    proc = scratch.run(["--rules", str(rules)])
    assert proc.returncode == 0, proc.stderr
    ctx = (scratch.root / "stub-log.ctx").read_text()
    assert f"Contents of {target.resolve()} (project instructions" in ctx
    assert "RULE-linked" in ctx


def test_rules_directory_with_no_always_on_rule_adds_no_context(scratch: Scratch) -> None:
    rules = scratch.root / "rules"
    rules.mkdir()
    (rules / "scoped.md").write_text('---\npaths: "**/*.py"\n---\nRULE-scoped\n')
    proc = scratch.run(["--rules", str(rules)])
    assert proc.returncode == 0, proc.stderr
    assert "--append-system-prompt-file" not in scratch.argv()
    assert not (scratch.run_dir / "subject-context.md").exists()


def test_missing_rules_directory_fails_before_claude(scratch: Scratch) -> None:
    proc = scratch.run(["--rules", str(scratch.root / "single-file.md")])
    assert proc.returncode == 1
    assert "--rules directory not found" in proc.stderr
    assert "single-file.md" in proc.stderr
    assert not scratch.claude_invoked()


def test_condition_tells_two_contexts_apart(scratch: Scratch) -> None:
    # A suite whose context shrinks without any of its own files changing sees it here.
    context = scratch.root / "single-file.md"
    hashes = []
    for body in ("house rules\n", "house rules\n", "fewer rules\n"):
        context.write_text(body)
        scratch.run_dir = scratch.root / f"run-{len(hashes)}"
        scratch.run_dir.mkdir()
        proc = scratch.run(["--context", str(context)])
        assert proc.returncode == 0, proc.stderr
        assembled = (scratch.run_dir / "subject-context.md").read_bytes()
        line = f"context-sha256: {hashlib.sha256(assembled).hexdigest()}\n"
        assert line in scratch.condition()
        hashes.append(line)
    assert hashes[0] == hashes[1] != hashes[2]


def test_condition_without_context_has_no_context_hash(scratch: Scratch) -> None:
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert "context-sha256" not in scratch.condition()


def test_condition_is_complete_for_a_session_that_had_to_be_killed(scratch: Scratch) -> None:
    # Everything but the resolved line is known before the session starts.
    scratch.env["STUB_SLEEP"] = "30"
    proc = scratch.run(["--timeout", "1", "--", "--disallowedTools", "Bash"])
    assert proc.returncode != 0
    assert scratch.condition() == (
        CONDITION_HEAD + 'model: stub-model\nclaude-args: ["--disallowedTools", "Bash"]\n'
    )


def test_claude_that_cannot_report_its_version_fails_before_the_session(scratch: Scratch) -> None:
    scratch.env["STUB_VERSION_EXIT"] = "3"
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 1
    assert "claude --version" in proc.stderr
    assert not scratch.claude_invoked()
    assert not (scratch.run_dir / "worked").exists()


def result_line(text: str) -> str:
    return json.dumps({"type": "result", "result": text, "modelUsage": {"stub-model-id": {}}})


def test_idle_limit_ends_a_session_that_stays_quiet_after_its_result(scratch: Scratch) -> None:
    # Measured on Claude Code 2.1.321: a session that left a command in the background prints
    # its result, stays alive until the command ends, then takes another turn whose short
    # message replaces the real answer.
    scratch.env["STUB_STREAM"] = (
        '{"type":"system","subtype":"init"}\n' + result_line("ANSWER") + "\n"
    )
    scratch.env["STUB_STREAM_WAIT"] = "30"
    scratch.env["STUB_STREAM_LATE"] = result_line("the background command finished") + "\n"
    start = time.monotonic()
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream", "--idle-timeout", "1"])
    assert time.monotonic() - start < 15
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "ANSWER\n"
    assert json.loads(scratch.stream()[-1][1]) == {
        "type": "runner_exit",
        "returncode": 0,
        "ended": "idle",
    }
    assert (scratch.run_dir / "worked" / "staged" / "fixture.md").is_file()
    assert scratch.condition() == (
        CONDITION_HEAD + "model: stub-model\nidle-timeout: 1\nresolved: stub-model-id\n"
    )


def test_idle_limit_leaves_a_session_that_is_quiet_before_any_result(scratch: Scratch) -> None:
    # A long tool call or a long reply is quiet in the stream too, and that session is working.
    scratch.env["STUB_STREAM"] = '{"type":"system","subtype":"init"}\n'
    scratch.env["STUB_STREAM_WAIT"] = "3"
    scratch.env["STUB_STREAM_LATE"] = result_line("SLOW-ANSWER") + "\n"
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream", "--idle-timeout", "1"])
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "SLOW-ANSWER\n"
    assert json.loads(scratch.stream()[-1][1]) == {"type": "runner_exit", "returncode": 0}


def test_idle_limit_leaves_a_session_that_started_another_turn(scratch: Scratch) -> None:
    scratch.env["STUB_STREAM"] = result_line("FIRST") + '\n{"type":"system","subtype":"init"}\n'
    scratch.env["STUB_STREAM_WAIT"] = "3"
    scratch.env["STUB_STREAM_LATE"] = result_line("SECOND") + "\n"
    proc = scratch.run(["--stage", str(scratch.corpus), "--stream", "--idle-timeout", "1"])
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "SECOND\n"
    assert json.loads(scratch.stream()[-1][1]) == {"type": "runner_exit", "returncode": 0}


def test_idle_limit_without_stream_fails_before_claude(scratch: Scratch) -> None:
    proc = scratch.run(["--stage", str(scratch.corpus), "--idle-timeout", "5"])
    assert proc.returncode == 1
    assert "--idle-timeout needs --stream" in proc.stderr
    assert not scratch.claude_invoked()


def make_plugin(scratch: Scratch) -> Path:
    """A plugin tree in the operator's home, where the sandboxed session cannot read it."""
    plugin = scratch.home / "plugins" / "demo"
    (plugin / "scripts").mkdir(parents=True)
    (plugin / "scripts" / "tool.sh").write_text("PLUGIN-TOOL-BODY\n")
    return plugin


def test_plugin_root_gives_the_subject_the_plugin_tree_read_only(scratch: Scratch) -> None:
    plugin = make_plugin(scratch)
    scratch.env["STUB_PROMPT_PATH"] = "1"
    proc = scratch.run(
        ["--plugin-root", str(plugin)], prompt="${CLAUDE_PLUGIN_ROOT}/scripts/tool.sh"
    )
    assert proc.returncode == 0, proc.stderr
    prompt = scratch.argv()[-1]
    assert prompt.endswith("/scripts/tool.sh")
    assert "CLAUDE_PLUGIN_ROOT" not in prompt
    seen_root = Path(prompt).parent.parent
    assert seen_root.resolve() != plugin.resolve(), "the subject is not sent into the home"
    # Measured on Claude Code 2.1.321: a session's Read tool is refused outside its work dir
    # unless the directory is named to claude, whatever the sandbox allows.
    argv = scratch.argv()
    assert argv[argv.index("--add-dir") + 1] == str(seen_root)
    assert scratch.recorded("promptfile") == "PLUGIN-TOOL-BODY"
    assert scratch.recorded("promptplant") == "refused"
    assert (plugin / "scripts" / "tool.sh").read_text() == "PLUGIN-TOOL-BODY\n"
    assert not seen_root.exists(), "the session's copy is cleaned up after the run"
    assert not (scratch.run_dir / "worked" / "scripts").exists()
    assert scratch.condition() == (
        CONDITION_HEAD
        + "model: stub-model\n"
        + f"plugin-root: {plugin.resolve()}\n"
        + "resolved: stub-model-id\n"
    )


def test_plugin_root_resolves_every_reference_in_the_prompt(scratch: Scratch) -> None:
    plugin = make_plugin(scratch)
    proc = scratch.run(
        ["--plugin-root", str(plugin)],
        prompt="read ${CLAUDE_PLUGIN_ROOT}/a.md then ${CLAUDE_PLUGIN_ROOT}/b.md",
    )
    assert proc.returncode == 0, proc.stderr
    words = scratch.argv()[-1].split(" ")
    assert words[1].removesuffix("/a.md") == words[3].removesuffix("/b.md")
    assert words[1].startswith("/")


def test_without_plugin_root_the_prompt_is_passed_as_written(scratch: Scratch) -> None:
    proc = scratch.run([], prompt="${CLAUDE_PLUGIN_ROOT}/scripts/tool.sh")
    assert proc.returncode == 0, proc.stderr
    assert scratch.argv()[-1] == "${CLAUDE_PLUGIN_ROOT}/scripts/tool.sh"
    assert "--add-dir" not in scratch.argv()


def test_missing_plugin_root_fails_before_claude(scratch: Scratch) -> None:
    proc = scratch.run(["--plugin-root", str(scratch.root / "single-file.md")])
    assert proc.returncode == 1
    assert "--plugin-root directory not found" in proc.stderr
    assert "single-file.md" in proc.stderr
    assert not scratch.claude_invoked()


def test_subject_can_commit_in_its_empty_home(scratch: Scratch) -> None:
    # The session's home has none of the operator's git config. Left to itself git makes an
    # identity up from the login name and the host name, or refuses the commit where it cannot
    # (measured on git 2.56.0 on Darwin 25.6.0: it made one up). The runner gives the session an
    # identity of its own, the same in every run and on every machine.
    for name in [key for key in scratch.env if key.startswith("GIT_")]:
        del scratch.env[name]
    scratch.env["STUB_GIT_COMMIT"] = "1"
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("commit") == "Eval Subject <subject@example.invalid>"


# Where Claude Code reads a machine's managed settings on macOS.
MANAGED_SETTINGS = Path("/Library/Application Support/ClaudeCode")
has_managed_settings = pytest.mark.skipif(
    not MANAGED_SETTINGS.is_dir(), reason="this machine has no managed settings to hide"
)


def test_hide_managed_settings_hides_them_and_is_recorded(scratch: Scratch) -> None:
    # Measured on Claude Code 2.1.321: a --safe-mode session still applies the machine's managed
    # settings, hooks and permission rules both, and one that cannot read them runs without.
    # On a machine with no managed settings the probe reads as denied either way, so this proves
    # the rule only where the directory is there to hide.
    scratch.env["STUB_PROBE"] = str(MANAGED_SETTINGS)
    proc = scratch.run(["--stage", str(scratch.corpus), "--hide-managed-settings"])
    assert proc.returncode == 0, proc.stderr
    assert scratch.probe() == "denied"
    assert scratch.condition() == (
        CONDITION_HEAD + "model: stub-model\nmanaged-settings: hidden\nresolved: stub-model-id\n"
    )
    assert scratch.argv()[:9] == [
        "-p",
        "--safe-mode",
        "--model",
        "stub-model",
        "--permission-mode",
        "acceptEdits",
        "--output-format",
        "json",
        "--",
    ]


@has_managed_settings
def test_managed_settings_stay_readable_without_the_flag(scratch: Scratch) -> None:
    scratch.env["STUB_PROBE"] = str(MANAGED_SETTINGS)
    proc = scratch.run(["--stage", str(scratch.corpus)])
    assert proc.returncode == 0, proc.stderr
    assert scratch.probe() == "readable"
    assert "managed-settings" not in scratch.condition()


# The claude command line of a run that passes no flag of the runner's that changes it.
BASE_ARGV = [
    "-p",
    "--safe-mode",
    "--model",
    "stub-model",
    "--permission-mode",
    "acceptEdits",
    "--output-format",
    "json",
    "--",
]


def make_hooks(scratch: Scratch) -> tuple[Path, Path]:
    """A hooks tree in the operator's home, laid out the way GNU Stow lays one out.

    The directory is real and the file in it is a relative symlink into a sibling tree, so a
    link to the directory or a read grant on it reaches the link and not what it points at.
    Returns the directory and the file the link leads to.
    """
    target = scratch.home / "dotfiles" / "hooks" / "python" / "pre-commit"
    target.parent.mkdir(parents=True)
    target.write_text("#!/bin/sh\necho HOOK-BODY\n")
    target.chmod(0o755)
    hooks = scratch.home / ".hooks"
    (hooks / "python").mkdir(parents=True)
    (hooks / "python" / "pre-commit").symlink_to("../../dotfiles/hooks/python/pre-commit")
    return hooks, target


def home_copy_digest(files: dict[str, tuple[str, bytes]]) -> str:
    """The digest the condition record carries for copied files, keyed by home-relative path.

    Each file, given as its permission bits in octal and its bytes, adds in sorted path order
    its path, a NUL, the permission bits, a NUL, its size in decimal, a NUL, and its bytes.
    """
    digest = hashlib.sha256()
    for path in sorted(files):
        mode, data = files[path]
        digest.update(f"{path}\0{mode}\0{len(data)}\0".encode())
        digest.update(data)
    return digest.hexdigest()


def test_home_copy_puts_the_files_behind_the_operators_links_in_the_session_home(
    scratch: Scratch,
) -> None:
    hooks, target = make_hooks(scratch)
    scratch.env["STUB_HOME_FILE"] = ".hooks/python/pre-commit"
    proc = scratch.run(["--stage", str(scratch.corpus), "--home-copy", str(hooks)])
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    # A regular file, not a link, and still executable: a git hook that lost its mode is skipped.
    assert scratch.recorded("homekind") == "file executable"
    assert scratch.recorded("homefile") == "#!/bin/sh\necho HOOK-BODY"
    # In production a write there would edit the operator's file, so the session's is refused.
    assert scratch.recorded("homeplant") == "refused"
    assert target.read_text() == "#!/bin/sh\necho HOOK-BODY\n"
    assert scratch.recorded("homefiles").splitlines() == [
        "./.gitconfig",
        "./.hooks/python/pre-commit",
    ]
    assert scratch.recorded("homelinks").splitlines() == ["./Library/Keychains"]
    # Measured on Claude Code 2.1.322: a session's Read tool is refused in its own home unless
    # the directory is named to claude, so a copied directory is.
    session_home = scratch.recorded("dirs").splitlines()[0]
    assert scratch.argv() == [
        *BASE_ARGV[:8],
        "--add-dir",
        f"{session_home}/.hooks",
        "--",
        "PROMPT-TEXT",
    ]
    assert not (scratch.run_dir / "worked" / ".hooks").exists(), "the copy is not copied back"
    assert scratch.condition() == (
        CONDITION_HEAD
        + "model: stub-model\n"
        + "home-copy: .hooks sha256:"
        + home_copy_digest({".hooks/python/pre-commit": ("755", target.read_bytes())})
        + "\n"
        + "resolved: stub-model-id\n"
    )


def test_two_home_copies_under_one_parent_both_land(scratch: Scratch) -> None:
    claude_dir = scratch.home / "Developer" / ".claude"
    (claude_dir / "rules").mkdir(parents=True)
    (claude_dir / "rules" / "git.md").write_text("RULE-git\n")
    (claude_dir / "notes.md").write_text("NOTES\n")
    (claude_dir / "left-out.md").write_text("not named by any flag\n")
    (claude_dir / "rules" / "git.md").chmod(0o644)
    (claude_dir / "notes.md").chmod(0o600)
    scratch.env["STUB_HOME_FILE"] = "Developer/.claude/notes.md"
    proc = scratch.run(
        ["--home-copy", str(claude_dir / "rules"), "--home-copy", str(claude_dir / "notes.md")]
    )
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("homefile") == "NOTES"
    assert scratch.recorded("homeplant") == "refused"
    # A copy that cannot be written could still be replaced by moving a directory above it.
    assert scratch.recorded("hometop") == "refused"
    assert scratch.recorded("homemove") == "refused"
    assert scratch.recorded("homefiles").splitlines() == [
        "./.gitconfig",
        "./Developer/.claude/notes.md",
        "./Developer/.claude/rules/git.md",
    ]
    # A copied directory is named to claude. A copied file is not: naming its directory would
    # open whatever else sits there.
    session_home = scratch.recorded("dirs").splitlines()[0]
    assert scratch.argv() == [
        *BASE_ARGV[:8],
        "--add-dir",
        f"{session_home}/Developer/.claude/rules",
        "--",
        "PROMPT-TEXT",
    ]
    assert scratch.condition() == (
        CONDITION_HEAD
        + "model: stub-model\n"
        + "home-copy: Developer/.claude/rules sha256:"
        + home_copy_digest({"Developer/.claude/rules/git.md": ("644", b"RULE-git\n")})
        + "\n"
        + "home-copy: Developer/.claude/notes.md sha256:"
        + home_copy_digest({"Developer/.claude/notes.md": ("600", b"NOTES\n")})
        + "\n"
        + "resolved: stub-model-id\n"
    )


def test_home_copy_record_changes_when_a_copied_byte_or_mode_does(scratch: Scratch) -> None:
    # These files are part of what the subject runs, and a hook that is no longer executable
    # is one git skips. The edits are made behind the link, where nothing the suite names
    # changes.
    hooks, target = make_hooks(scratch)
    lines = []
    for body, mode in (
        ("echo one\n", 0o755),
        ("echo one\n", 0o755),
        ("echo two\n", 0o755),
        ("echo two\n", 0o644),
    ):
        target.write_text(body)
        target.chmod(mode)
        scratch.run_dir = scratch.root / f"run-{len(lines)}"
        scratch.run_dir.mkdir()
        proc = scratch.run(["--home-copy", str(hooks)])
        assert proc.returncode == 0, proc.stderr
        lines.append(scratch.condition())
    assert "home-copy: .hooks sha256:" in lines[0]
    assert lines[0] == lines[1] != lines[2] != lines[3]


def dangling_link(scratch: Scratch) -> Path:
    hooks, target = make_hooks(scratch)
    target.unlink()
    return hooks


def looping_link(scratch: Scratch) -> Path:
    hooks, _ = make_hooks(scratch)
    (hooks / "python" / "back").symlink_to("..")
    return hooks


def named_pipe(scratch: Scratch) -> Path:
    hooks, _ = make_hooks(scratch)
    os.mkfifo(hooks / "pipe")
    return hooks


def runner_owned(name: str):
    def make(scratch: Scratch) -> Path:
        path = scratch.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("operator file\n")
        return path

    return make


@pytest.mark.parametrize(
    ("make_path", "message"),
    [
        pytest.param(lambda s: s.home / "no-such-hooks", "path not found", id="missing"),
        pytest.param(
            lambda s: s.root / "single-file.md", "not under the home directory", id="outside home"
        ),
        pytest.param(lambda s: s.home, "not under the home directory", id="the home itself"),
        pytest.param(
            lambda s: s.home / ".." / "single-file.md",
            "not under the home directory",
            id="climbs out of the home",
        ),
        pytest.param(dangling_link, "dangling symlink", id="dangling link inside"),
        pytest.param(looping_link, "symlink loop", id="link back into its own tree"),
        pytest.param(named_pipe, "neither a file nor a directory", id="named pipe inside"),
        pytest.param(runner_owned(".gitconfig"), "the runner puts", id="the session's git config"),
        pytest.param(
            runner_owned("Library/Preferences/tool.plist"),
            "the runner puts",
            id="under the session's Library",
        ),
    ],
)
def test_home_copy_refusals_fail_before_claude(scratch: Scratch, make_path, message: str) -> None:
    proc = scratch.run(["--stage", str(scratch.corpus), "--home-copy", str(make_path(scratch))])
    assert proc.returncode == 1
    assert proc.stderr.startswith("smevals-claude-code: --home-copy ")
    assert message in proc.stderr
    assert not scratch.claude_invoked()
    assert not (scratch.run_dir / "worked").exists()


def make_tree(scratch: Scratch) -> Path:
    """A staged tree whose clone/ subdirectory is the repository a subject works in.

    It also holds a link to clone/ from inside the tree, a link to a directory outside it,
    and a file.
    """
    tree = scratch.root / "tree"
    (tree / "clone").mkdir(parents=True)
    (tree / "clone" / "README.md").write_text("clone body\n")
    (tree / "alias").symlink_to("clone")
    elsewhere = scratch.root / "elsewhere"
    elsewhere.mkdir()
    (tree / "out").symlink_to(elsewhere)
    return tree


def test_cwd_starts_the_session_in_a_subdirectory_of_the_work_dir(scratch: Scratch) -> None:
    # A subject that keeps its scratch beside its repository writes to the directory above the
    # one it starts in. Started at the work dir root, that is a directory it cannot write.
    scratch.env["STUB_PLANT"] = "../beside.md"
    proc = scratch.run(["--stage", str(make_tree(scratch)), "--cwd", "clone"])
    assert proc.stderr == ""
    assert proc.returncode == 0
    session_root = Path(scratch.recorded("dirs").splitlines()[0]).parent
    assert scratch.recorded("pwd") == str(session_root / "work" / "clone")
    assert scratch.recorded("plant") == "planted"
    assert scratch.argv() == [*BASE_ARGV, "PROMPT-TEXT"]
    # The whole work dir comes back, so the clone and what was written beside it both do.
    worked = scratch.run_dir / "worked"
    assert (worked / "clone" / "README.md").read_text() == "clone body\n"
    assert (worked / "clone" / "stub-marker.md").is_file()
    assert not (worked / "stub-marker.md").exists()
    assert (worked / "beside.md").read_text() == "planted\n"
    assert scratch.condition() == (
        CONDITION_HEAD + "model: stub-model\ncwd: clone\nresolved: stub-model-id\n"
    )


def test_cwd_leaves_the_directory_above_the_work_dir_closed(scratch: Scratch) -> None:
    scratch.env["STUB_PLANT"] = "../../above.md"
    proc = scratch.run(["--stage", str(make_tree(scratch)), "--cwd", "clone"])
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("plant") == "refused"


def test_cwd_composes_with_the_flags_that_change_the_session(scratch: Scratch) -> None:
    hooks, _ = make_hooks(scratch)
    plugin = make_plugin(scratch)
    mcp_config = scratch.root / "mcp.json"
    mcp_config.write_text("{}\n")
    context = scratch.root / "CLAUDE.md"
    context.write_text("CONTEXT-BODY\n")
    proc = scratch.run(
        [
            "--stage",
            str(make_tree(scratch)),
            "--cwd",
            "clone",
            "--stream",
            "--mcp-config",
            str(mcp_config),
            "--context",
            str(context),
            "--plugin-root",
            str(plugin),
            "--home-copy",
            str(hooks),
        ]
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "STUB-RESULT\ntwo lines\n"
    session_home = Path(scratch.recorded("dirs").splitlines()[0])
    session_root = session_home.parent
    assert scratch.recorded("pwd") == str(session_root / "work" / "clone")
    # The command line is the one these flags give a session that starts at the root.
    assert scratch.argv() == [
        "-p",
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(mcp_config),
        "--model",
        "stub-model",
        "--permission-mode",
        "acceptEdits",
        "--output-format",
        "stream-json",
        "--verbose",
        "--append-system-prompt-file",
        str(session_root / "context.md"),
        "--add-dir",
        str(session_root / "plugin"),
        "--add-dir",
        str(session_home / ".hooks"),
        "--",
        "PROMPT-TEXT",
    ]
    assert scratch.recorded("ctx").endswith("CONTEXT-BODY")
    assert [body for _, body in scratch.stream()][1:-1] == STREAM_LINES
    assert (scratch.run_dir / "worked" / "clone" / "stub-marker.md").is_file()
    assert [line.split(":")[0] for line in scratch.condition().splitlines()] == [
        "runner",
        "claude",
        "model",
        "context-sha256",
        "plugin-root",
        "home-copy",
        "cwd",
        "resolved",
    ]
    assert "cwd: clone\n" in scratch.condition()


@pytest.mark.parametrize(
    ("cwd", "message"),
    [
        pytest.param(lambda _: "", "is empty", id="empty"),
        pytest.param(lambda s: str(s.root / "tree" / "clone"), "is absolute", id="absolute"),
        pytest.param(lambda _: "..", "has a .. in it", id="the directory above"),
        pytest.param(lambda _: "clone/../..", "has a .. in it", id="climbs out"),
        pytest.param(lambda _: "clone/../clone", "has a .. in it", id="climbs and returns"),
        pytest.param(lambda _: "out", "leaves the work dir", id="link out of the work dir"),
        pytest.param(lambda _: "clone/README.md", "is not a directory", id="a file"),
        pytest.param(lambda _: "no-such-dir", "is not a directory", id="missing"),
    ],
)
def test_cwd_refusals_fail_before_claude(scratch: Scratch, cwd, message: str) -> None:
    proc = scratch.run(["--stage", str(make_tree(scratch)), "--cwd", cwd(scratch)])
    assert proc.returncode == 1
    assert proc.stderr.startswith("smevals-claude-code: --cwd ")
    assert message in proc.stderr
    assert not scratch.claude_invoked()
    assert not (scratch.run_dir / "worked").exists()


# Bash corrects a PWD that does not name its directory as it starts, so the stub cannot see
# the value the runner passed. This stands in front of the stub and records it first.
PWD_RECORDER = """#!/usr/bin/perl
open(my $log, ">", "$ENV{STUB_LOG}.envpwd") or die "open: $!";
print $log "$ENV{PWD}\\n";
close($log);
exec("$0-stub", @ARGV) or die "exec: $!";
"""


@pytest.mark.parametrize(
    ("args", "directory"),
    [
        pytest.param([], "work", id="the work dir root"),
        pytest.param(["--cwd", "clone"], "clone", id="a subdirectory"),
        # The directory the link leads to, by its own name: a PWD that differs from the
        # directory the process is in is one Claude Code treats as a second working directory
        # (read from the Claude Code 2.1.322 bundle).
        pytest.param(["--cwd", "alias"], "clone", id="a link to a subdirectory"),
    ],
)
def test_pwd_names_the_directory_the_session_starts_in(
    scratch: Scratch, args: list[str], directory: str
) -> None:
    # The caller's PWD names the run dir, which is hidden: a tool that trusts PWD, as /bin/pwd
    # does, is refused there.
    stub = scratch.root / "bin" / "claude"
    stub.rename(stub.with_name("claude-stub"))
    stub.write_text(PWD_RECORDER)
    stub.chmod(0o755)
    scratch.env["PWD"] = str(scratch.run_dir)
    proc = scratch.run(["--stage", str(make_tree(scratch)), *args])
    assert proc.returncode == 0, proc.stderr
    assert scratch.recorded("envpwd") == scratch.recorded("pwd")
    assert Path(scratch.recorded("envpwd")).name == directory
