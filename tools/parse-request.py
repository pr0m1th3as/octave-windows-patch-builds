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
#           /rebuild: nothing happens, no comment is posted;
#   refuse  the request cannot be built: OUTDIR/refusal.md says why;
#   build   OUTDIR/request.json describes the base and whether the test
#           suite is to run, and the patches are downloaded and checked
#           into OUTDIR/patches/, in order.
#
# Everything taken from the issue is treated as data: it is never passed to
# a shell.  The action, the issue number and whether to run the test suite
# ("true" or "false") are written to $GITHUB_OUTPUT when it is set.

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


def decide(event, users, outdir):
    issue = event["issue"]
    if "comment" in event:
        words = (event["comment"].get("body") or "").split()
        if not words or words[0] != "/rebuild":
            return "ignore"
        author = event["comment"]["user"]["login"]
    else:
        author = issue["user"]["login"]

    fields = sections(issue.get("body"))
    if "Patches" not in fields or "Build on" not in fields:
        return "ignore"

    if author.lower() not in users:
        raise Refusal(f"@{author} is not listed in "
                      "`.github/allowed-users.txt`, so no build was "
                      "started.  To be added, open an issue asking for "
                      "access.")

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

    number = event["issue"]["number"]
    run_tests = "false"
    if action == "build":
        with open(os.path.join(outdir, "request.json"),
                  encoding="utf-8") as f:
            run_tests = "true" if json.load(f)["tests"] else "false"
    print(f"action={action}")
    print(f"tests={run_tests}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"action={action}\n")
            f.write(f"issue={number}\n")
            f.write(f"tests={run_tests}\n")


if __name__ == "__main__":
    main()
