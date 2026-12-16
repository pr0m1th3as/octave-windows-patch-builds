#!/usr/bin/env python3
#
# Read a build request from a GitHub issue event and prepare the build.
#
# Usage: parse-request.py EVENT_JSON ALLOWLIST OUTDIR
#
# EVENT_JSON is the event payload of an "issues" or "issue_comment" event.
# The request is decided here, before anything is built:
#
#   ignore  the issue is not a build request, or the comment is not
#           /rebuild or /test: nothing happens, no comment is posted;
#   refuse  the request cannot be met: OUTDIR/refusal.md says why, and
#           OUTDIR/kind holds "test" for /test, "build" otherwise;
#   build   OUTDIR/request.json describes the base and whether the test
#           suite is to run, and the patches are downloaded and checked
#           into OUTDIR/patches/, in order;
#   test    (/test) the test suite is to run on the newest build of the
#           issue still kept: OUTDIR/request.json names it under "test_of".
#
# Finding that build reads the repository's artifacts through the API, with
# the token in GITHUB_TOKEN (it needs "actions: read").
#
# Everything taken from the issue is treated as data: it is never passed to
# a shell.  The action, the issue number, whether to run the test suite
# ("true" or "false"), and for /test the run and the artifact of the build
# ("test-run", "test-artifact") are written to $GITHUB_OUTPUT when it is
# set.

import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request

MAX_PATCHES = 20
MAX_BYTES = 5 * 1024 * 1024
EXTENSIONS = (".patch", ".cset")
BRANCHES = {
    "default (tip)": "default",
    "stable": "stable",
    "bytecode-interpreter": "bytecode-interpreter",
}
HG_CHOICE = "a Mercurial revision (below)"
NO_RESPONSE = "_No response_"


class Refusal(Exception):
    pass


def allowed_users(path):
    users = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line:
                users.add(line.lower())
    return users


def sections(body):
    """Split an issue-form body into {heading: text}."""
    result = {}
    current = None
    lines = []
    for line in (body or "").splitlines():
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            if current is not None:
                result[current] = "\n".join(lines).strip()
            current = m.group(1)
            lines = []
        elif current is not None:
            lines.append(line)
    if current is not None:
        result[current] = "\n".join(lines).strip()
    return result


def answer(text):
    text = (text or "").strip()
    return "" if text == NO_RESPONSE else text


def patch_links(text):
    """Return [(url, link_text)] in order of appearance."""
    links = []
    taken = []
    for m in re.finditer(r"\[([^\]]*)\]\((https?://[^)\s]+)\)", text):
        links.append((m.start(), m.group(2), m.group(1)))
        taken.append((m.start(), m.end()))
    for m in re.finditer(r"https?://[^\s<>()\[\]]+", text):
        if not any(a <= m.start() < b for a, b in taken):
            links.append((m.start(), m.group(0), ""))
    links.sort()
    return [(url, label) for _, url, label in links]


def host_allowed(url):
    """Only files attached to the issue on GitHub."""
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme == "https"
            and (parts.hostname or "").lower() == "github.com"
            and parts.path.startswith("/user-attachments/"))


def file_name(response, url, label):
    disposition = response.headers.get("Content-Disposition", "")
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", disposition)
    if m:
        return urllib.parse.unquote(m.group(1)).strip()
    name = os.path.basename(urllib.parse.urlsplit(response.geturl()).path)
    if name.lower().endswith(EXTENSIONS):
        return name
    return label.strip() or name


def looks_like_patch(data):
    text = data.decode("utf-8", errors="replace")
    first = next((l for l in text.splitlines() if l.strip()), "")
    if first.startswith("# HG changeset patch"):
        return True
    return re.search(r"^(diff |--- )", text, re.MULTILINE) is not None


def download(url, label):
    request = urllib.request.Request(
        url, headers={"User-Agent": "octave-windows-patch-builds"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(MAX_BYTES + 1)
        name = file_name(response, url, label)
    if len(data) > MAX_BYTES:
        raise Refusal(f"`{name}` is larger than {MAX_BYTES // 1024 // 1024} MB.")
    if not name.lower().endswith(EXTENSIONS):
        raise Refusal(f"`{name}` is not a `.patch` or `.cset` file.")
    if not looks_like_patch(data):
        raise Refusal(f"`{name}` does not look like a patch made by `hg export`.")
    return name, data


def base(fields):
    choice = answer(fields.get("Build on"))
    revision = answer(fields.get("Mercurial revision")).lower()
    if choice in BRANCHES:
        if revision:
            raise Refusal("A Mercurial revision was given, but a branch was "
                          "chosen under \"Build on\".  Choose \"a Mercurial "
                          "revision\" to build on it, or leave it empty.")
        return {"kind": "branch", "value": BRANCHES[choice]}
    if choice == HG_CHOICE:
        if not revision:
            raise Refusal("\"a Mercurial revision\" was chosen, but no "
                          "revision was given.")
        if not re.fullmatch(r"[0-9a-f]{12}|[0-9a-f]{40}", revision):
            raise Refusal("The Mercurial revision must be a changeset id of "
                          "12 or 40 hexadecimal characters.")
        return {"kind": "hg", "value": revision}
    raise Refusal("Unknown choice under \"Build on\".")


def tests(fields):
    """Whether the test suite was asked for.  An issue opened before the
    form had the box has no "Tests" section, and runs no tests."""
    return re.search(r"^\s*-\s*\[[xX]\]\s*Run the test suite",
                     fields.get("Tests", ""), re.MULTILINE) is not None


def latest_build(artifacts, number):
    """The newest build artifact of issue NUMBER not yet expired, from the
    API's list of the repository's artifacts, or None."""
    prefix = f"octave-windows-issue-{number}-run-"
    builds = [a for a in artifacts
              if a["name"].startswith(prefix) and not a["expired"]]
    return max(builds, key=lambda a: a["created_at"], default=None)


def list_artifacts():
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    repo = os.environ["GITHUB_REPOSITORY"]
    headers = {"User-Agent": "octave-windows-patch-builds",
               "Accept": "application/vnd.github+json",
               "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"}
    artifacts = []
    for page in range(1, 51):
        url = f"{api}/repos/{repo}/actions/artifacts?per_page=100&page={page}"
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=60) as response:
            listed = json.load(response)["artifacts"]
        artifacts += listed
        if len(listed) < 100:
            break
    return artifacts


def command_of(event):
    """The command: "/build" for a new issue, else the comment's first
    word."""
    if "comment" not in event:
        return "/build"
    words = (event["comment"].get("body") or "").split()
    return words[0] if words else ""


def decide(event, users, outdir, artifacts=list_artifacts):
    issue = event["issue"]
    command = command_of(event)
    if command not in ("/build", "/rebuild", "/test"):
        return "ignore"
    if "comment" in event:
        author = event["comment"]["user"]["login"]
    else:
        author = issue["user"]["login"]

    fields = sections(issue.get("body"))
    if "Patches" not in fields or "Build on" not in fields:
        return "ignore"

    if author.lower() not in users:
        raise Refusal(f"@{author} is not listed in "
                      "`.github/allowed-users.txt`, so nothing was "
                      "started.  To be added, open an issue asking for "
                      "access.")

    if command == "/test":
        build = latest_build(artifacts(), issue["number"])
        if build is None:
            raise Refusal("No build of this issue is kept to test (builds "
                          "are kept for 90 days).  Comment `/rebuild` to "
                          "build it again; tick \"Run the test suite on "
                          "Windows\" in the issue first to test it too.")
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        run = build["workflow_run"]["id"]
        request = {"issue": issue["number"], "author": author,
                   "test_of": {
                       "artifact": build["name"], "run": run,
                       "run_url": (f"{server}/{os.environ['GITHUB_REPOSITORY']}"
                                   f"/actions/runs/{run}"),
                       "created": build["created_at"]}}
        with open(os.path.join(outdir, "request.json"), "w",
                  encoding="utf-8") as f:
            json.dump(request, f, indent=2)
        return "test"

    request = {"issue": issue["number"], "author": author,
               "base": base(fields), "tests": tests(fields), "patches": []}

    links = patch_links(fields["Patches"])
    if not links:
        raise Refusal("No patch files are attached under \"Patches\".")
    if len(links) > MAX_PATCHES:
        raise Refusal(f"At most {MAX_PATCHES} patches can be built at once.")

    os.makedirs(os.path.join(outdir, "patches"), exist_ok=True)
    for number, (url, label) in enumerate(links, start=1):
        if not host_allowed(url):
            raise Refusal(f"<{url}> is not a file attached to this issue.  "
                          "Attach the patches here instead of linking "
                          "to them.")
        name, data = download(url, label)
        stored = f"{number:02d}.patch"
        with open(os.path.join(outdir, "patches", stored), "wb") as f:
            f.write(data)
        request["patches"].append({
            "file": stored, "name": name, "url": url,
            "sha256": hashlib.sha256(data).hexdigest()})

    with open(os.path.join(outdir, "request.json"), "w",
              encoding="utf-8") as f:
        json.dump(request, f, indent=2)
    return "build"


def main():
    if len(sys.argv) != 4:
        sys.exit("usage: parse-request.py EVENT_JSON ALLOWLIST OUTDIR")
    event_path, allowlist, outdir = sys.argv[1:]
    with open(event_path, encoding="utf-8") as f:
        event = json.load(f)
    os.makedirs(outdir, exist_ok=True)

    try:
        action = decide(event, allowed_users(allowlist), outdir)
    except Refusal as reason:
        action = "refuse"
        with open(os.path.join(outdir, "refusal.md"), "w",
                  encoding="utf-8") as f:
            f.write(str(reason) + "\n")
        with open(os.path.join(outdir, "kind"), "w", encoding="utf-8") as f:
            f.write("test\n" if command_of(event) == "/test" else "build\n")

    number = event["issue"]["number"]
    outputs = {"action": action, "issue": number, "tests": "false",
               "test-run": "", "test-artifact": ""}
    if action in ("build", "test"):
        with open(os.path.join(outdir, "request.json"),
                  encoding="utf-8") as f:
            request = json.load(f)
        if action == "test":
            outputs.update({"tests": "true",
                            "test-run": request["test_of"]["run"],
                            "test-artifact": request["test_of"]["artifact"]})
        elif request["tests"]:
            outputs["tests"] = "true"
    for key, value in outputs.items():
        print(f"{key}={value}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            for key, value in outputs.items():
                f.write(f"{key}={value}\n")


if __name__ == "__main__":
    main()
