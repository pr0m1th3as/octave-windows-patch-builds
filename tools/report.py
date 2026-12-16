#!/usr/bin/env python3
#
# Write the comment that reports a build request's outcome.
#
# Usage: report.py OUTCOME RUN_URL REQUEST_DIR RESULT_DIR ARTIFACT_URL
#                  SOURCES_URL [FAILURE_DIR [TESTS_OUTCOME TESTS_DIR
#                  TESTS_URL]] > comment.md
#
# OUTCOME is "start" (the comment posted when a request is accepted),
# "refuse", the result of the build job ("success", "failure" or
# "cancelled"), or "tested" for /test, which reports the test suite on an
# earlier run's build.
# TESTS_OUTCOME is "running" while the test suite runs, then the result of
# the test job; "skipped" or empty when the suite is not run.  REQUEST_DIR,
# RESULT_DIR, FAILURE_DIR and TESTS_DIR are the downloaded request, result,
# failure and test artifacts; any of them may be missing.

import json
import os
import sys


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return None


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def patch_list(request):
    if not request:
        return ""
    lines = [f"{n}. [{p['name']}]({p['url']}) (SHA-256 `{p['sha256'][:12]}`)"
             for n, p in enumerate(request["patches"], start=1)]
    return "Patches, applied in this order:\n\n" + "\n".join(lines) + "\n"


SUMMARY_ROWS = (("PASS", "pass"), ("FAIL", "fail"),
                ("REGRESSION", "regress"),
                ("XFAIL (reported bug)", "xbug"),
                ("XFAIL (expected failure)", "xfail"),
                ("SKIP (missing feature)", "skip"),
                ("SKIP (run-time condition)", "rtskip"))
MAX_LINES = 100


def code_block(text):
    lines = text.rstrip().splitlines()
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"... ({len(lines) - MAX_LINES} more "
                                     "lines in the test logs)"]
    return "```\n" + "\n".join(lines).replace("```", "'''") + "\n```\n"


def failure_summary(log):
    """The files with failures, as __run_test_suite__ lists them."""
    start = log.find("Failure Summary:")
    if start < 0:
        return ""
    start += len("Failure Summary:")
    end = log.find("\nSummary:", start)
    return log[start:end if end >= 0 else None].strip("\n")


def tests_report(outcome, tests_dir, tests_url, run_url):
    """The paragraphs on the test suite, or "" when it was not run."""
    if outcome in ("", "skipped"):
        return ""
    if outcome == "running":
        return ("**Test suite on Windows: running.**  This comment will be "
                "updated with its result.\n")
    counts = load(os.path.join(tests_dir, "tests.json"))
    log = read(os.path.join(tests_dir, "suite.log"))
    logs = (f"[test logs]({tests_url})" if tests_url
            else f"[log of the run]({run_url})")
    if outcome == "success" and counts:
        # As __run_test_suite__ prints it: PASS and FAIL always, the rest
        # when not zero.
        rows = [f"  {label:<30} {counts[key]:6d}"
                for label, key in SUMMARY_ROWS
                if key in ("pass", "fail") or counts.get(key, 0) > 0]
        text = ("**Test suite on Windows** (`__run_test_suite__`, Octave "
                f"{counts['version']}):\n\n" + code_block("\n".join(rows)))
        failed = failure_summary(log)
        if failed:
            text += ("\nFiles with failing tests, as the suite lists them:"
                     "\n\n" + code_block(failed))
        return text + (f"\nThe {logs} hold the suite's output and "
                       "`test_suite.log`, with each failure in full.\n")
    if outcome == "cancelled":
        return f"**Test suite on Windows cancelled.**  See the {logs}.\n"
    text = ("**The test suite on Windows did not finish**: Octave stopped "
            "before the end of the suite, or the job ran out of time.\n")
    if log:
        tail = "\n".join(log.rstrip().splitlines()[-25:])
        text += "\nLast lines of its output:\n\n" + code_block(tail)
    return text + f"\nSee the {logs}.\n"


def tested_build(request):
    """The earlier run whose build a /test runs on, as a link."""
    build = request["test_of"]
    return (f"[run {build['run']}]({build['run_url']}) on "
            f"{build['created'][:10]}")


def main():
    outcome, run_url, request_dir, result_dir, artifact_url, sources_url = \
        sys.argv[1:7]
    failure_dir = sys.argv[7] if len(sys.argv) > 7 else ""
    tests_outcome, tests_dir, tests_url = (sys.argv[8:11] + ["", "", ""])[:3]
    request = load(os.path.join(request_dir, "request.json"))
    result = load(os.path.join(result_dir, "result.json"))

    if outcome == "start" and "test_of" in request:
        print("**Test requested** of the build made by "
              f"{tested_build(request)}.  Octave's test suite runs on it on "
              f"Windows as soon as a runner is free.  Follow it [here]"
              f"({run_url}).  This comment will be updated with the "
              "result.\n")
        return

    if outcome == "start":
        base = request["base"]
        on = (f"the tip of `{base['value']}`" if base["kind"] == "branch"
              else f"Mercurial revision `{base['value']}`")
        then = ("; Octave's test suite then runs on Windows"
                if request.get("tests") else "")
        print(f"**Build requested** on {on}.  It starts as soon as a "
              f"runner is free and takes about an hour and a half{then}.  "
              f"Follow it [here]({run_url}).  This comment will be updated "
              "with the result.\n")
        print(patch_list(request))
        return

    if outcome == "refuse":
        what = ("Test" if read(os.path.join(request_dir, "kind")) == "test"
                else "Build")
        with open(os.path.join(request_dir, "refusal.md"),
                  encoding="utf-8") as f:
            print(f"**{what} not started.**  " + f.read().strip())
        return

    if outcome == "tested":
        print(f"On the build made by {tested_build(request)}:\n")
        print(tests_report(tests_outcome, tests_dir, tests_url, run_url))
        print(f"[Test log]({run_url})")
        return

    if outcome == "success" and result:
        summary = f" (*{result['summary']}*)" if result["summary"] else ""
        print(f"**Built** on {result['built_on']}{summary}, "
              f"Octave {result['version']}.\n")
        print(patch_list(request))
        if result.get("fuzz"):
            names = ", ".join(f"`{n}`" for n in result["fuzz"])
            print(f"Applied with fuzz (as `hg import` allows): {names}.\n")
        tests = tests_report(tests_outcome, tests_dir, tests_url, run_url)
        untested = "" if tests else ", and it has not been tested here"
        print(f"Download: [{result['archive']}]({artifact_url}) "
              "(a GitHub account is needed; kept for 90 days).  Unpack it "
              "anywhere and run `octave.vbs`.  This is a test build, not "
              f"a release{untested}.\n")
        if tests:
            print(tests)
        print(f"Source: `{result['source']}`, the patched Octave this was "
              "built from, is in the same download; the sources of the "
              f"bundled libraries are in [this release]({sources_url}).\n")
        print(f"[Build log]({run_url})")
    elif outcome == "cancelled":
        print("**Build cancelled.**  A newer `/rebuild` of this issue took "
              "its place, or it ran out of time.  Comment `/rebuild` to try "
              f"again.  [Build log]({run_url})")
    else:
        stage = read(os.path.join(failure_dir, "stage")) if failure_dir else ""
        tail = read(os.path.join(failure_dir, "tail")) if failure_dir else ""
        where = f" while {stage}" if stage else ""
        print(f"**Build failed{where}.**", end="")
        if stage.startswith("applying patch"):
            print("  It does not apply to this base, even with the 2 lines "
                  "of fuzz `hg import` allows.", end="")
        print(f"  See the [build log]({run_url}).\n")
        if tail:
            print("Last lines of the output:\n")
            print("```\n" + tail.replace("```", "'''").rstrip() + "\n```\n")
        print(patch_list(request))


if __name__ == "__main__":
    main()
