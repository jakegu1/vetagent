"""Identifiers that were moved out of the public repo must not come back.

W13. The Cloudflare account id and zone id sat in docs/HANDOFF.md in plain text from
2026-09-03 to 2026-09-09. Neither is a secret and neither can be rotated -- Cloudflare
treats both as public identifiers -- so this is not credential hygiene. The threat is
narrower and more plausible: combined with the maintainer's real name, email, and the
workers.dev subdomain, they are exactly what makes a "Cloudflare security team" phishing
message sound like it already has access.

**Extended 2026-09-18**, before Experiment C sent readers here, at the owner's request: the
server's IP address, the owner's name and employer, the Windows user directory, and the
workers.dev subdomain came out of the current files (they stay in history). Those are words,
not 32-hex tokens, so a second scan hashes every word-like token -- and each dotted token's
dot-suffixes, so a subdomain is caught inside a longer host name -- against their digests.

**This test cannot prevent the original exposure.** Both values are still in public commit
`5a16721` and always will be. What it prevents is the second, third and fourth time
somebody pastes them back into a file while writing a deploy note -- which is how they got
here in the first place.

Why it stores hashes rather than the values: a guard that contains the string it forbids
fails on itself, and then gets an exemption, and then the exemption is the hole. So this
finds every 32-hex-character token in every TRACKED file, hashes each one, and compares
against known-bad digests. The forbidden values appear nowhere in this file.

Run: python tests/test_no_private_identifiers.py
"""

import hashlib
import io
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# sha256 of the Cloudflare account id and the vetagent.dev zone id. The values live in
# ../vetagent-private-notes.md, outside the repository.
FORBIDDEN = {
    "a89787c357c622790eaf0fb988e18ac4fc003a2d96c34201184ff75f3450d4f3": "Cloudflare account id",
    "7963e3b464a7de6f9515c33e33f9c850ef0b98aabd7ae9b32f30a04653026ee1": "vetagent.dev zone id",
}

# sha256 of lowercased words. Same rule: the values are nowhere in this file.
FORBIDDEN_WORDS = {
    "3f17783443a3c789e8f41800ca991ebc83ed91f208a105d14f1343657a69456f": "the owner's name",
    "4fa075f59a5b7db1137abf61bd46df536f3ba6847791511e903ccb7335d741f4": "the Windows user directory",
    "4289846a7508016a7f1de468e3e9e8fc57e821569e4c46db84a070f02462e052": "the server's IP address",
    "8ef9fda11e491014600527662b93562d33e20decf4601175f97b2a75b1f5bcae": "the workers.dev subdomain",
}

HEX32 = re.compile(r"\b[0-9a-f]{32}\b")
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

_PASSED = 0
_FAILURES = []
_UNCHECKED = []


def check(name, ok, detail=""):
    global _PASSED
    if ok:
        _PASSED += 1
        print("  PASS  %s" % name)
    else:
        _FAILURES.append((name, detail))
        print("  FAIL  %s  %s" % (name, detail))


def unchecked(name, why):
    """Report a dimension this environment cannot observe. Not a pass, not a failure.

    The first version of this file asserted that the private note exists, which is true on
    the maintainer's machine and false on a CI runner that checks out only the repository.
    It turned the build red on eight consecutive commits.

    Deleting the assertion would have been the wrong repair: "we could not look" would
    then have been indistinguishable from "we looked and it was fine", which is the single
    most repeated serious bug in this project. So it is reported as its own third state and
    printed in the summary.
    """
    _UNCHECKED.append((name, why))
    print("  ----  %s  (not checked here: %s)" % (name, why))


def _scan_text(text, forbidden):
    """Every 32-hex token in `text` whose digest is in `forbidden`. One place, so the
    self-test below exercises exactly the code the real scan runs."""
    return [forbidden[hashlib.sha256(t.encode()).hexdigest()]
            for t in HEX32.findall(text)
            if hashlib.sha256(t.encode()).hexdigest() in forbidden]


def _scan_words(text, forbidden):
    """Every word-like token (or dot-suffix of one) in `text` whose lowercased digest is in
    `forbidden`."""
    hits = []
    for token in WORD.findall(text):
        token = token.lower().rstrip(".")
        parts = token.split(".")
        for i in range(len(parts)):
            digest = hashlib.sha256(".".join(parts[i:]).encode()).hexdigest()
            if digest in forbidden:
                hits.append(forbidden[digest])
    return hits


def tracked_files():
    """Only files git actually tracks. `.wrangler/` holds the account id and is ignored."""
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                         encoding="utf-8", errors="replace").stdout
    return [p for p in out.splitlines() if p.strip()]


def test_the_identifiers_are_not_in_any_tracked_file():
    print("\n[W13] identifiers moved to a private note have not come back")
    files = tracked_files()
    check("git ls-files returned something -- an empty list would pass vacuously",
          len(files) > 20, "%d files" % len(files))

    hits = []
    for rel in files:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            continue
        try:
            with io.open(path, encoding="utf-8", errors="ignore") as f:
                for lineno, line in enumerate(f, 1):
                    for what in _scan_text(line, FORBIDDEN):
                        hits.append((rel, lineno, what))
        except OSError:
            continue

    check("no tracked file carries either identifier", not hits,
          "; ".join("%s:%d is the %s" % h for h in hits))

    # The word scan. Harvested market data (bench/snapshots) is skipped: it is public pool
    # data written by a bot and is most of the repository's bytes.
    words = []
    for rel in files:
        if rel.startswith("bench/snapshots/"):
            continue
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            continue
        try:
            with io.open(path, encoding="utf-8", errors="ignore") as f:
                for lineno, line in enumerate(f, 1):
                    for what in _scan_words(line, FORBIDDEN_WORDS):
                        words.append((rel, lineno, what))
        except OSError:
            continue
    check("no tracked file carries the owner's private details", not words,
          "; ".join("%s:%d is %s" % h for h in words))


def test_the_private_note_exists_and_is_outside_the_repo():
    """The values have to live somewhere, and that somewhere must not be here.

    Only observable where the note is: on a CI runner the repository is checked out alone,
    so its parent directory is the runner's workspace and the note is legitimately absent.
    That is reported as unchecked rather than asserted either way.
    """
    print("\n[W13] the private note is outside the repository")
    note = os.path.join(os.path.dirname(ROOT), "vetagent-private-notes.md")

    # This half is checkable everywhere and is the one that matters: whatever else is
    # true, the note must never be a tracked file.
    check("git does not track a private note",
          "vetagent-private-notes.md" not in tracked_files())

    if not os.path.exists(note):
        unchecked("the note exists and holds the values",
                  "no note beside the repo -- expected on a CI runner, "
                  "a real problem on the maintainer's machine")
        return
    inside = os.path.abspath(note).startswith(os.path.abspath(ROOT) + os.sep)
    check("and it is not inside the repo", not inside, note)


def test_the_guard_actually_catches_the_thing():
    """A guard nobody has watched fail is not a guard. Watch it here, on every run.

    The fixture is synthesised rather than read from the private note. Using the note was
    the original design and it was wrong twice over: it could not run in CI, and it tested
    the *data* rather than the *machinery*. This plants a value that exists only inside
    this function, so the regex, the hashing and the lookup are exercised everywhere the
    suite runs -- including on a runner that has never seen the real identifiers.
    """
    print("\n[W13] the guard fires on a planted value")
    planted = "0123456789abcdef0123456789abcdef"
    digest = hashlib.sha256(planted.encode()).hexdigest()
    fixture = {digest: "a synthetic control value"}

    hits = _scan_text("deploy with account %s today" % planted, fixture)
    check("the detector finds a planted identifier", len(hits) == 1, str(hits))

    check("and does not fire on an unrelated 32-hex token",
          not _scan_text("md5 was ffffffffffffffffffffffffffffffff", fixture))

    check("and does not fire on a 40-char git sha",
          not _scan_text("commit 5a16721" + "a" * 33, fixture))

    word_fixture = {hashlib.sha256(b"planted-sub.workers.dev").hexdigest(): "planted host"}
    check("the word scan finds a planted subdomain inside a longer host",
          _scan_words("https://app.planted-sub.workers.dev/x", word_fixture) == ["planted host"],
          str(_scan_words("https://app.planted-sub.workers.dev/x", word_fixture)))
    check("  and not a different subdomain",
          not _scan_words("https://app.other-sub.workers.dev/x", word_fixture))

    # The real digests must still be the ones the real scan uses.
    check("the real forbidden list is non-empty and hashed",
          len(FORBIDDEN) == 2 and all(len(d) == 64 for d in FORBIDDEN),
          str(list(FORBIDDEN)[:1]))


_PRIVATE_PUBLIC_PATHS = {
    "docs/EXPERIMENT_C.md", "usage.txt", "usage-report.zip",
    "AGENTS.md", "CLAUDE.md", ".mcp.json", "docs/OWNER.md", "docs/STRATEGY.md",
    "docs/OPPORTUNITIES.md", "docs/HANDOFF.md", "docs/AUDIT_BRIEF.md",
    "docs/answers2.txt", "docs/OPENAI_SUBMISSION.md", "docs/BACKLOG.md", "docs/ROUNDS.md",
    "tools/owner.py", "tools/rounds.py", "tests/test_owner_page.py",
    "tests/test_gates_get_reviewed.py", "tests/test_experiment_d_deadline.py",
    "tests/test_backlog.py", "tests/test_rounds.py",
}
_PRIVATE_ORIGINAL_BLOBS = {
    "320ce8d52723656ef0bf9ad30e396ec631b00cfd", "da6144032f1a272fb537225509ae6f472e64c7fb",
    "777c3f983a406ffebb1f9d056581b3501fc4757b",
    "bc45cb1ececc2e33cff6944f9426fd04f2ec7d09", "6dc7b15fda606cfa864e5dc7e1538b9214381caa",
    "15dff02aa566acf2cca4ccc10248afd1c0f37d4c", "939f40e034a2faa3e6cde41b3a6d5b8ddbed8851",
    "6ba4a388d88fe24b7231428574a74ba297de1666", "0bfde42821c6189968cd32b03f758e44018f48e1",
    "4c5ac8f64a588f2f9c6605bc4f51afa3d504d0b1", "04b559f900516baa9881e9c20f8fca6c9fa75b67",
    "c13302a607fe9225556b49ad96ca8c0908686aad", "38f6fb312b770709151aeb534362559805b2351d",
    "f7df228789ad53fea8531c4b1e3abbd6d725bbbd", "ca444f0e99ed8a26894a4d3769d49f7685930c28",
    "f37e0d8a056cd7004c21406de842779424995403", "dd531c0b9a93463b0905242209d59af1e274f66a",
}


def _private_public_path(path):
    return (path in _PRIVATE_PUBLIC_PATHS or path.startswith((".claude/", ".codex/"))
            or (path.startswith("lead/") and path != "lead/checks.py"))


def test_publication_boundary_keeps_controls_but_not_management():
    files = set(tracked_files())
    forbidden = sorted(p for p in files if _private_public_path(p))
    check("T093 no internal management or local agent configuration is tracked",
          not forbidden, ", ".join(forbidden))
    required = {"lead/checks.py", "docs/AGENT-INTEGRATION.md", "plugin/.mcp.json",
                "plugin/README.md", "plugin/skills/vet-token/SKILL.md",
                "tools/no_untagged_probe.py", "tests/test_probe_guard.py",
                "tests/test_deploy_gate.py", "tests/test_decisions_enforcement.py"}
    check("T093 public integration and safety entry points remain tracked",
          required <= files, str(sorted(required - files)))
    copies = []
    for rel in sorted(files):
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as handle:
            raw = handle.read().replace(b"\r\n", b"\n")
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
        if blob in _PRIVATE_ORIGINAL_BLOBS:
            copies.append(rel)
    check("T093 original management bodies were not republished under another filename",
          not copies, ", ".join(copies))
    check("T093 boundary distinguishes product plugin files from local settings",
          _private_public_path(".claude/settings.json")
          and _private_public_path("lead/tasks/example.md")
          and not _private_public_path("plugin/.mcp.json")
          and not _private_public_path("lead/checks.py"))
    for name in ("docs/EXPERIMENT_C.md", "usage.txt", "usage-report.zip"):
        ignored = subprocess.run(["git", "check-ignore", "--no-index", "-q", name], cwd=ROOT)
        check("Private reports and drafts are excluded from staging: " + name,
              ignored.returncode == 0 and _private_public_path(name))


def test_public_regeneration_does_not_recreate_management_pages():
    import runpy
    import tempfile
    from pathlib import Path
    support = runpy.run_path(os.path.join(ROOT, "tests/test_bot_commits_stay_green.py"))
    bash, folders, why = support["_find_bash"]()
    check("T093 regeneration uses an available native shell", bash is not None, why or "")
    if bash is None:
        return
    environment = support["_no_git_vars"]()
    environment["PATH"] = os.pathsep.join(folders + [environment.get("PATH", "")])
    script = Path(ROOT, ".github/scripts/regenerate-derived.sh").read_bytes()
    with tempfile.TemporaryDirectory(prefix="publication-regeneration-") as temporary:
        folder = Path(temporary)
        for child in ("bench", "tools", "docs"):
            (folder / child).mkdir()
        subprocess.run(["git", "init", "--quiet"], cwd=folder, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (folder / "regenerate.sh").write_bytes(script)
        for name in ("scorecard", "publish_numbers"):
            (folder / "bench" / (name + ".py")).write_text("pass\n", encoding="utf-8")
        for name, page in (("owner", "OWNER"), ("rounds", "ROUNDS")):
            (folder / "tools" / (name + ".py")).write_text(
                "from pathlib import Path\nPath('docs/%s.md').write_text('private marker')\n" % page,
                encoding="utf-8")
        result = subprocess.run([bash, "--noprofile", "--norc", "regenerate.sh", "regenerate"],
                                cwd=folder, env=environment, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=30)
        check("T093 ordinary regeneration still succeeds", result.returncode == 0)
        check("T093 ordinary regeneration never invokes retired management generators",
              not (folder / "docs/OWNER.md").exists() and not (folder / "docs/ROUNDS.md").exists())


def test_current_public_markdown_links_have_public_targets():
    from urllib.parse import unquote
    import posixpath
    files = set(tracked_files())
    missing = []
    for rel in sorted(p for p in files if p.endswith(".md") and not _private_public_path(p)):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
            body = handle.read()
        for target in re.findall(r"\[[^\]\n]*\]\(([^)\s]+)(?:\s+[^)]*)?\)", body):
            target = unquote(target.strip("<>").split("#", 1)[0])
            if not target or ":" in target or target.startswith("//"):
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel), target))
            if (resolved not in files and not any(p.startswith(resolved.rstrip("/") + "/") for p in files)):
                missing.append((rel, target))
            elif _private_public_path(resolved):
                missing.append((rel, target))
    check("T093 current public Markdown links resolve to retained public content", not missing,
          str(missing))


def main():
    print("=" * 68)
    print("W13: private identifiers stay out of the public repository")
    print("=" * 68)
    for _, fn in sorted((k, v) for k, v in globals().items() if k.startswith("test_")):
        fn()
    print("\n" + "=" * 68)
    print("%d passed, %d failed, %d not checked here"
          % (_PASSED, len(_FAILURES), len(_UNCHECKED)))
    for name, why in _UNCHECKED:
        print("  ----  %s  (%s)" % (name, why))
    if _FAILURES:
        print("\nFailures:")
        for name, detail in _FAILURES:
            print("  - %s  %s" % (name, detail))
        return 1
    print("All passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
