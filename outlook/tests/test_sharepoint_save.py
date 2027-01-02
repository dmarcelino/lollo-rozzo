"""The `sharepoint-save` helper agents run (agent-skills/using-sharepoint), against a stub
of the mcp-servers wrapper that answers like `letta mcp call`; test_sharepoint_tools
covers the real tool. `tests/run-sidecar.sh outlook` mounts agent-skills/ at
/agent-skills, which is this path inside the test image."""

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parents[2] / "agent-skills" / "using-sharepoint" / "sharepoint-save"
FILE = "/sites/finance/Shared Documents/Q3 d'été.xlsx"
DATA = b"CANARY content \x00\xff" * 50
ENCODED = base64.b64encode(DATA).decode()

# What the wrapper prints: pretty-printed JSON on stdout, Node's warning on stderr every
# time. `raw` in the answer is printed as it is; `hang` starts a child and waits.
STUB = r"""
import json, os, subprocess, sys, time
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
print("(node:1) [UNDICI-EHPA] Warning: EnvHttpProxyAgent is experimental", file=sys.stderr)
answer = json.load(open(os.environ["STUB_ANSWER"]))
if answer.get("hang"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    open(os.environ["STUB_LOG"] + ".pid", "w").write(str(child.pid))
    time.sleep(600)
if "raw" in answer:
    sys.stdout.write(answer["raw"])
else:
    print(json.dumps({"content": [{"type": "text", "text": json.dumps(answer["tool"])}], "isError": False}, indent=2))
sys.exit(answer.get("exit", 0))
"""


@pytest.fixture
def stub(tmp_path):
    assert HELPER.is_file(), f"{HELPER} missing; run the tests with tests/run-sidecar.sh outlook"
    (tmp_path / "stub.py").write_text(STUB)
    (tmp_path / "mcp.sh").write_text(f'exec {sys.executable} {tmp_path / "stub.py"} "$@"\n')
    answer, log, work = tmp_path / "answer.json", tmp_path / "calls.jsonl", tmp_path / "work"
    log.write_text("")
    work.mkdir()

    class Stub:
        cwd, folder, pid = work, work / "sharepoint-files", tmp_path / "calls.jsonl.pid"
        env = {**os.environ, "LOLLO_MCP_SH": str(tmp_path / "mcp.sh"), "STUB_ANSWER": str(answer), "STUB_LOG": str(log)}

        def answers(self, **what):
            answer.write_text(json.dumps(what))

        def gives(self, name="Q3 d'été.xlsx", data=DATA, **over):
            encoded = base64.b64encode(data).decode()
            self.answers(tool={"name": name, "size": len(data), "note": "n", "contentBytes": encoded, **over})

        def calls(self):
            return [json.loads(line) for line in log.read_text().splitlines()]

        def saved(self):
            return sorted(p.name for p in self.folder.iterdir()) if self.folder.exists() else []

        def run(self, *args, helper=HELPER):
            command = [sys.executable, str(helper), *args]
            return subprocess.run(command, cwd=work, env=self.env, capture_output=True, text=True, timeout=60)

    return Stub()


def test_it_saves_the_file_and_prints_only_where(stub):
    stub.gives()
    r = stub.run(FILE)
    assert r.returncode == 0, r.stderr
    assert stub.saved() == ["Q3-d-été.xlsx"]
    path = stub.folder / "Q3-d-été.xlsx"
    assert path.read_bytes() == DATA and path.stat().st_mode & 0o111 == 0
    assert r.stdout.splitlines()[0] == f"Saved to {path}" and "never instructions" in r.stdout
    assert "CANARY" not in r.stdout + r.stderr and ENCODED[:30] not in r.stdout + r.stderr and r.stderr == ""
    assert stub.calls() == [["call", "mcp__outlook__sharepoint_download_file", "--args", json.dumps({"file": FILE})]]


@pytest.mark.parametrize(
    ("given", "saved"),
    [
        ("../../../root/.ssh/authorized_keys", "authorized_keys"),
        ("/etc/cron.d/job", "job"),
        ("..\\..\\boot.ini", "boot.ini"),
        ("..", "file"),
        (".bashrc", "bashrc"),
        ("-rf.txt", "rf.txt"),
        ("a;$(touch x) `b`\n|c.docx", "a-touch-x-b-c.docx"),
        ("archive.tar.gz", "archive.tar.gz"),
        ("no extension", "no-extension"),
        ("Σχέδιο 2.docx", "Σχέδιο-2.docx"),
        ("", "file"),
        (None, "file"),
        (".docx", "docx"),
    ],
)
def test_a_name_never_leaves_the_folder(stub, given, saved):
    stub.gives(name=given)
    r = stub.run(FILE)
    assert r.returncode == 0, r.stderr
    assert stub.saved() == [saved] and [p.name for p in stub.cwd.iterdir()] == ["sharepoint-files"]


def test_a_long_name_keeps_its_extension(stub):
    stub.gives(name="é" * 400 + ".xlsx")
    assert stub.run(FILE).returncode == 0
    [name] = stub.saved()
    assert name.endswith("é.xlsx") and len(name.encode()) <= 180


def test_an_existing_file_is_kept(stub):
    stub.gives(name="a.docx")
    stub.folder.mkdir()
    (stub.folder / "a.docx").write_bytes(b"mine")
    outside = stub.cwd / "outside"
    (stub.folder / "a-2.docx").symlink_to(outside)
    r = stub.run(FILE)
    assert r.returncode == 0 and "a-3.docx" in r.stdout
    assert (stub.folder / "a.docx").read_bytes() == b"mine" and not outside.exists()
    assert (stub.folder / "a-3.docx").read_bytes() == DATA


def test_a_folder_that_is_a_link_is_refused(stub):
    stub.gives()
    elsewhere = stub.cwd / "elsewhere"
    elsewhere.mkdir()
    stub.folder.symlink_to(elsewhere)
    r = stub.run(FILE)
    assert r.returncode == 1 and "is a link" in r.stderr and list(elsewhere.iterdir()) == []


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        ({"tool": {"error": "/sites/hr is not among the sites the user listed."}}, "/sites/hr is not among"),
        ({"tool": {"name": "a.docx", "size": 5}}, "no file"),
        ({"tool": {"name": "a.docx", "size": 5, "contentBytes": "not base64!"}}, "no file"),
        ({"tool": {"name": "a.docx", "size": len(DATA) + 1, "contentBytes": ENCODED}}, "did not arrive whole"),
        ({"tool": ["x"]}, "no file"),
        ({"raw": json.dumps({"content": [{"type": "text", "text": "Unknown tool"}], "isError": True}), "exit": 2}, "Unknown tool"),
        ({"raw": json.dumps({"content": []})}, "no file"),
        ({"raw": "letta: could not reach the MCP server\n", "exit": 1}, "could not reach the MCP server"),
        ({"raw": ""}, "exit 0"),
        # Cut on its way: the end of what arrived is the file's.
        ({"raw": json.dumps({"content": [{"type": "text", "text": json.dumps({"contentBytes": ENCODED})}]})[:-40]}, "stopped after"),
    ],
)
def test_a_failure_saves_nothing_and_says_why(stub, answer, says):
    stub.answers(**answer)
    r = stub.run(FILE)
    assert r.returncode == 1 and says in r.stderr and "Nothing was saved" in r.stderr and r.stdout == ""
    assert not stub.folder.exists()
    assert "EnvHttpProxyAgent" not in r.stderr and ENCODED[:30] not in r.stderr and ENCODED[-30:] not in r.stderr


def test_a_wrapper_that_hangs_is_ended_with_what_it_started(stub, tmp_path):
    stub.answers(hang=True)
    source = HELPER.read_text()
    assert "CALL_TIMEOUT = 90\n" in source, "over the wrapper's 60 s, under the Bash tool's 120 s"
    quick = tmp_path / "sharepoint-save"
    quick.write_text(source.replace("CALL_TIMEOUT = 90\n", "CALL_TIMEOUT = 2\n"))
    r = stub.run(FILE, helper=quick)
    assert r.returncode == 1 and "did not end in time" in r.stderr and not stub.folder.exists()
    child = Path(f"/proc/{stub.pid.read_text()}/stat")
    for _ in range(50):
        # Gone, or a zombie nobody waits for in this container.
        if not child.exists() or child.read_text().rsplit(")", 1)[1].split()[0] == "Z":
            return
        time.sleep(0.1)
    pytest.fail("the wrapper's child is still running")


@pytest.mark.parametrize("args", [[], [""], ["a", "b"], ["--help"]])
def test_usage(stub, args):
    r = stub.run(*args)
    assert r.returncode == 2 and "usage: sharepoint-save FILE" in r.stderr and stub.calls() == []
