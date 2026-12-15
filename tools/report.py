#!/usr/bin/env python3
#
# Write the comment that reports a build request's outcome.
#
# Usage: report.py OUTCOME RUN_URL REQUEST_DIR RESULT_DIR ARTIFACT_URL SOURCES_URL > comment.md
#
# OUTCOME is "start" (the comment posted when a build is accepted), "refuse",
# or the result of the build job: "success", "failure" or "cancelled".  REQUEST_DIR and RESULT_DIR are the downloaded
# request and result artifacts; either may be missing.

import json
import os
import sys


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return None


def patch_list(request):
    if not request:
        return ""
    lines = [f"{n}. [{p['name']}]({p['url']}) (SHA-256 `{p['sha256'][:12]}`)"
             for n, p in enumerate(request["patches"], start=1)]
    return "Patches, applied in this order:\n\n" + "\n".join(lines) + "\n"


def main():
    outcome, run_url, request_dir, result_dir, artifact_url, sources_url = \
        sys.argv[1:7]
    request = load(os.path.join(request_dir, "request.json"))
    result = load(os.path.join(result_dir, "result.json"))

    if outcome == "start":
        base = request["base"]
        on = (f"the tip of `{base['value']}`" if base["kind"] == "branch"
              else f"Mercurial revision `{base['value']}`")
        print(f"**Build requested** on {on}.  It starts when one of the "
              "three build slots is free, and takes about two hours.  "
              f"Follow it [here]({run_url}).  This comment will be updated "
              "with the result.\n")
        print(patch_list(request))
        return

    if outcome == "refuse":
        with open(os.path.join(request_dir, "refusal.md"),
                  encoding="utf-8") as f:
            print("**Build not started.**  " + f.read().strip())
        return

    if outcome == "success" and result:
        summary = f" (*{result['summary']}*)" if result["summary"] else ""
        print(f"**Built** on {result['built_on']}{summary}, "
              f"Octave {result['version']}.\n")
        print(patch_list(request))
        if result.get("fuzz"):
            names = ", ".join(f"`{n}`" for n in result["fuzz"])
            print(f"Applied with fuzz (as `hg import` allows): {names}.\n")
        print(f"Download: [{result['archive']}]({artifact_url}) "
              "(a GitHub account is needed; kept for 90 days).  Unpack it "
              "anywhere and run `octave.vbs`.  This is a test build, not "
              "a release, and it has not been tested here.\n")
        print(f"Source: `{result['source']}`, the patched Octave this was "
              "built from, is in the same download; the sources of the "
              f"bundled libraries are in [this release]({sources_url}).\n")
        print(f"[Build log]({run_url})")
    elif outcome == "cancelled":
        print("**Build cancelled.**  A newer request took its place in the "
              "queue, or it ran out of time.  Comment `/rebuild` to try "
              f"again.  [Build log]({run_url})")
    else:
        print("**Build failed.**  The patches may not apply to this base, or "
              f"the build stopped with an error: see the [build log]({run_url}).\n")
        print(patch_list(request))


if __name__ == "__main__":
    main()
