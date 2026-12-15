# Running your own copy

Any Octave developer can run this service in their own GitHub account by
forking this repository.  Builds then run on your account's share of
GitHub's runners, not on this repository's, and only the people you list
can request them.  For a public fork it costs nothing.

You do not need to build anything yourself: your copy uses the same
prebuilt container image as this repository, which is public.

## Setting it up

1. **Fork the repository.**  On the repository's page on GitHub, click
   **Fork**, keep the name, and create the fork in your own account.  Keep
   it public: on a public repository GitHub's standard runners are free,
   while a private one uses the minutes included in your GitHub plan.

2. **Turn on Issues.**  GitHub turns them off in forks.  In your fork, open
   **Settings**, stay on **General**, scroll down to **Features** and tick
   **Issues**.

3. **Turn on the workflows.**  GitHub also turns workflows off in forks
   until you agree to run them.  Open the **Actions** tab of your fork and
   click the button that enables them.

4. **Keep the workflows' default permissions read-only.**  In
   **Settings**, open **Actions** and then **General** in the left sidebar.
   Under **Workflow permissions**, choose **Read repository contents and
   packages permissions**, and save.  The one job that writes, the comment
   with the result, asks for that permission itself.

5. **List who may request builds.**  Edit `.github/allowed-users.txt` in
   your fork so that it holds your own GitHub login, and the login of
   anyone else you want to allow, one per line.  Commit the change to the
   `main` branch.  Builds requested by anyone else are refused with a
   comment.

That is all.  To check it, open an issue in your fork with the **Build
request** form and attach a patch.

## Requesting a build

The same as in this repository: see "Requesting a build" in the
[README](README.md).  The comment with the result appears on the issue in
your fork.

## Keeping your copy up to date

When the workflows here change, or move to a newer container image, your
fork does not follow by itself.  On your fork's page, click **Sync fork**
and then **Update branch**.  If you have changed only
`.github/allowed-users.txt`, that merges without conflicts.

## What your copy can and cannot do

- It builds whatever your listed users submit, on your account.  The
  patches run during the build on GitHub's machines, never on yours.
- It uses your account's limit on jobs running at the same time, which is
  shared with the continuous integration of your other repositories.
- The archives it produces are kept for 90 days as workflow artifacts in
  your fork.  Nothing is published as a release.
