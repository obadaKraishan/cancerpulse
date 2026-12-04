# Automation

**Built and run once as a dry run; not switched on.** The weekly job is switched on only after
the first release is approved.

## When
Once a week, on **Tuesdays at 10:17** (US Central time), started by the maintainer's computer
(launchd). Tuesday keeps it away from another project's weekly job, which calls the same
Analytics API on Mondays and fetches the country files this project then reads. A week the
computer missed is caught up by the next run: the update starts where the stored days stop.

## The steps
1. **Checks:** the data drive is mounted; no other run is going on; no Anthropic API key is set in
   the job's environment; the repository is on `main` with no uncommitted change; at least 5 GiB
   free on the drive. Every Wikimedia request takes the shared lock (one request at a time across
   the maintainer's projects), and the update refuses to start on Mondays from 10:30 to 13:00
   Central.
2. **The versions:** the newest pack is the previous version; the next one raises the patch
   number (0.1.1, 0.1.2 …).
3. **`cancerpulse update --through <yesterday>`:** one new window of days for every series (one
   per-article call each, about 6,300) and every Wikipedia's total (about 230 calls), at least
   1.05 s apart: about two hours. A topic added at a review is fetched over the whole span.
4. **`cancerpulse country extract`:** the new days of the country files, read in place (no
   requests). A day still missing after the other project's Monday job is listed in the summary;
   it is fetched only when absent there.
5. **`cancerpulse tables`** and **`cancerpulse validate`**.
6. **`cancerpulse release build`**, which also runs **`release check`** (every rule of the
   release, and the raw files' names).
7. **The summary**, in counts only: requests and bytes, the pack's files and size.
8. **Delivery:** only when switched on, with the approval file present and the job's own token
   (it may open pull requests on the dataset, nothing else): a **draft** pull request on the
   dataset with the new pack. The maintainer reviews and merges it; the merge is the release.

A failed step stops the run, sends nothing and leaves a notice on the computer and the log.

## The dry run
`CANCERPULSE_DRY_RUN=1` sends no request at all: `update` only says what it would fetch, the
tables and the pack are rebuilt from what is stored, the checks run, and the pull request it
would open is written to the log.

## Costs
None in money: the job runs on the maintainer's computer and storage on the dataset hosts is
free at this size.
