# octave-windows-patch-builds

Test builds of GNU Octave patches under review, for Windows.  **These are
not releases.**  Official GNU Octave is at <https://octave.org>.

Most Octave developers and reviewers work on Linux, so a patch that touches
Windows-specific code is hard to try before it is merged.  This repository
builds GNU Octave for Windows with one or more patches applied and hands the
result back, so that anyone reviewing the patch can try it on Windows.

## Requesting a build

1. Open a new issue with the **Build request** form.
2. Attach the patch files to the issue, in the order to apply them.  Only
   `.patch` files are accepted, as made by `hg export`, and only as
   attachments: links to files elsewhere are refused.  GitHub does not
   accept `.cset` attachments, so rename a `.cset` file to `.patch`.
3. Choose what to build on: the tip of `default` (the default), `stable`
   or `bytecode-interpreter`, taken from the git mirror of Octave on GitHub,
   or a Mercurial revision, given by its changeset id.  A Mercurial revision
   is found in the git mirror through a map that is updated when new
   changesets are pulled, so the newest ones may need a little time.
4. Tick **Run the test suite on Windows** to have Octave's test suite run
   on the build afterwards.

The build starts when the issue is opened, and a comment on the issue links
to the result when it is done, naming what it was built on.  When the test
suite was asked for, the download is there as soon as the build is done,
and the same comment is updated again with the suite's result.  To build again,
comment `/rebuild` on the issue: a branch is then taken at its new tip, a
Mercurial revision stays the same.  To run the test suite on a build that
is already done, comment `/test`: it runs on the issue's newest build that
is still kept, without building again.

Builds run only for developers listed in
[`.github/allowed-users.txt`](.github/allowed-users.txt).  To be added, open
an issue asking for access, or ask on the Octave forum.

## Running your own copy

Any developer can fork this repository and run the same service in their
own account, for their own patches, without asking anyone.  The steps are
in [`FORKING.md`](FORKING.md).

## What you get

A 7z archive of GNU Octave for 64-bit Windows, built the same way as the
official installers, with [mxe-octave](https://hg.octave.org/mxe-octave).
Unpack it anywhere and run `octave.vbs` or `octave-launch.exe`.  It does not
replace an installed Octave.

The archive is attached to the workflow run as an artifact, kept for 90
days.  Downloading it needs a GitHub account.

A build shows that the patches build on Windows, and gives reviewers
something to try.  When the request asks for it, Octave's test suite
(`__run_test_suite__`) then runs on the build on a GitHub-hosted Windows
runner: the comment gives its summary and the files with failing tests,
and the suite's output and `test_suite.log` are kept for 90 days.  Without
it, a build is not tested here.

## Source code

Each build's download holds, next to its 7z archive, the source tarball of
the patched Octave it was built from, and its comment names the base and
the patches.  The source code of the libraries bundled in the archive is
published once per container image, as the release
`sources-mxe-<revision>` of the mxe-octave revision the image was built
from.  It stays published as long as the image does, and for 90 days after,
until the last build made from that image has expired.

## How it works

The workflows run on GitHub-hosted runners.  They start from a container
image that holds mxe-octave with every dependency of Octave already built
for Windows, apply the patches to Octave's sources, build Octave natively
to make its source tarball, and then cross-build it for Windows.  The image
is built from [`image/Containerfile`](image/Containerfile).

## License

The scripts and workflows in this repository are free software, released
under the GNU General Public License, version 3 or later.  See
[`LICENSE`](LICENSE).
