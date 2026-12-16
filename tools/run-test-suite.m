## Run Octave's test suite in the current folder, and write its counts to
## tests.json there.  __run_test_suite__ writes test_suite.log beside it, and
## prints the files with failures under "Failure Summary:", which
## tools/report.py quotes from the output.
##
## Usage: octave --no-gui --norc --eval "source ('tools/run-test-suite.m')"
##
## Failed tests are a result, not an error: Octave exits with 0 whenever the
## suite runs to its end, so that a crash or a timeout is told apart.

[pass, fail, xfail, xbug, skip, rtskip, regress] = __run_test_suite__ ();

counts = struct ("version", version (), "pass", pass, "fail", fail,
                 "regress", regress, "xbug", xbug, "xfail", xfail,
                 "skip", skip, "rtskip", rtskip);

fid = fopen ("tests.json", "w");
fputs (fid, jsonencode (counts));
fclose (fid);
