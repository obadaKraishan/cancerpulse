# Automation

**Built and dry-run; switched on only with the maintainer's yes.** The weekly job runs on the
maintainer's computer (launchd), not on a hosted runner.

## When
Once a week, on **Tuesdays at 10:17** (US Central time). Tuesday keeps it away from another
project's weekly job, which calls the same Analytics API on Mondays and fetches the country
files this project then reads. A start the computer missed while asleep runs when it wakes; a
week it missed altogether is caught up by the next run, because the update starts where the
stored days stop.

## The steps
1. **Checks:** the data drive is mounted with the raw answers on it; no other run is going on;
   the shared Wikimedia lock comes free within 60 seconds (another client holds it only for one
   request at a time); at least 5 GiB free on the computer; the repository is on `main` with no
   uncommitted change; no paid API key in the job's environment.
2. **Delivery on:** the job's own Hugging Face token, a fine-grained token that can read the
   dataset and open pull requests on it and nothing else, is read by name into the job's process
   and checked with a read-only call first. No pull request may be open on the dataset.
3. **The versions:** the version on the dataset's `main` (read signed out) is the previous one,
   and its pack on the drive must match `main` by hash; the next one raises the patch number
   (0.1.1, 0.1.2 …). Weekly versions are not tagged and get no archive or Kaggle version.
4. **Under `caffeinate -i`:** `cancerpulse update --through <yesterday>` (one per-article call per
   series, about 5,900; every Wikipedia's total, about 210; the core Wikipedias' automated totals,
   23; at least 1.05 s apart, about two hours; caps of 7,000 Analytics calls, no Action API call
   and 1 GB), `cancerpulse country extract` (the new days of the country files, read in place),
   then `cancerpulse tables` (the previous tables are kept aside) and `cancerpulse validate`.
5. **`cancerpulse release build --previous <pack> --final`:** files whose rows did not change are
   copied from the previous pack byte for byte, so only the current year's files change; then
   `release check`. The card is written for release (`--final`: its title names the version and
   it carries no draft mark), because the pull request is what gets merged. A build that follows
   a version whose card is final refuses to write a draft card.
6. **The summary**, in counts only: requests, statuses and bytes; files, rows and files carried
   over.
7. **Delivery:** a **draft** pull request on the dataset with the files new or changed against
   `main`, then a check, signed out, that the pull request holds the pack by hash. The
   maintainer reads the counts and "checks: all passed" in its description, publishes it and
   merges it; the merge is the release.

A failed step delivers nothing and leaves one notice (an issue on the repository, or a
notification on the computer) and the log; it never retries.

## The dry run
`CANCERPULSE_DRY_RUN=1` sends no request at all: `update` only says what it would fetch, the
tables as they are are validated, a pack is built with carry-over and checked, and nothing is
delivered.

## Costs
None in money: the job runs on the maintainer's computer, and storage on the dataset hosts is
free at this size.
