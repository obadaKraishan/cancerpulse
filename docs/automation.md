# Automation

**Built and dry-run; switched on only with the maintainer's yes.** The weekly job runs on the
maintainer's computer (launchd), not on a hosted runner.

## When
Once a week, on **Tuesdays at 10:17** (US Central time). Tuesday keeps it away from another
project's weekly job, which calls the same Analytics API on Mondays and fetches the country
files this project then reads. A start the computer missed while asleep runs when it wakes; a
week it missed altogether is caught up by the next run, because every call starts where its own
stored days stop.

## The steps
1. **Checks:** the data drive is mounted with the raw answers on it; no other run is going on;
   the shared Wikimedia lock comes free within 60 seconds (another client holds it only for one
   request at a time); at least 5 GiB free on the computer; the repository is on `main` with no
   uncommitted change, and that `main` is the hosted repository's `main`; no paid API key in the
   job's environment.
2. **Delivery on:** the job's own Hugging Face token, a fine-grained token that can read the
   dataset and open pull requests on it and nothing else, is read by name into the job's process
   and checked with a read-only call first. No pull request may be open on the dataset.
3. **The versions:** the version on the dataset's `main` (read signed out) is the previous one,
   and its pack on the drive must match `main` by hash; the next one raises the patch number
   (0.1.1, 0.1.2 …). Weekly versions are not tagged and get no archive or Kaggle version.
4. **Under `caffeinate -i`:** `cancerpulse update --through <yesterday>` (one per-article call per
   series, about 5,900; one per old title of a renamed series, 170; every Wikipedia's total,
   about 210; the core Wikipedias' automated totals, 23; about 6,300 calls at least 1.05 s
   apart, about two hours; caps of 7,000 Analytics calls, no Action API call and 1 GB),
   `cancerpulse country extract` (the new days of the country files, read in place), then
   `cancerpulse tables` (the previous tables are kept aside) and `cancerpulse validate`.
5. **`cancerpulse release build --previous <pack> --final`:** files whose rows did not change are
   copied from the previous pack byte for byte, so only the current year's files change (a
   version that corrects earlier rows replaces their years' files too, and names the
   correction on the card and in its manifest); then `release check`. The card is written for release (`--final`: its title names the version and
   it carries no draft mark), because the pull request is what gets merged. A build that follows
   a version whose card is final refuses to write a draft card.
6. **The summary**, in counts only: requests, statuses and bytes; files, rows and files carried
   over.
7. **Delivery:** a **draft** pull request on the dataset with the files new or changed against
   `main` (the pull request is opened as a draft first, then the files are committed to it),
   then a check, signed out, that the pull request holds the pack by hash. The maintainer reads
   the counts and "checks: all passed" in its description, publishes the draft and merges it;
   the merge is the release. If the files cannot be committed, the job closes the empty draft
   again.

A failed step delivers nothing and leaves one notice (an issue on the repository, or a
notification on the computer) and the log; it never retries.

## What each call asks for
**Each call asks from the day after its own last stored day to yesterday.** In a usual week
that is the same window for every call. It differs in three cases:

- a series or an old title **never fetched** (added at a review) asks for the whole span, from
  2015-07-01;
- an **old title whose stored answers stop earlier** is caught up from the day after them. The
  first weekly run that asked for old titles asked them from 2026-12-04, the day after the first
  release's last day;
- after **a run that a cap or a refusal stopped**, the calls whose answers were stored ask only
  for the new days, and the others ask from where their own answers stop.

Answers are stored in a folder named by their window, `<first day>_<last day>`. A folder can
therefore hold answers for some calls only, and what is stored for a call is read from its own
answers, never from the folders' names.

**Old titles.** A renamed article's old titles (163 series, 170 old titles) are fetched like the
series and stored as the backfill stored them, by the item's id and a hash of the title. The
tables add an old title's views to its series on every day, from every window that holds an
answer for it. A table is not built unless every old title's answers reach the span's last
day: the build stops with "no raw answer up to … for an old title of …".

**A run that a cap stops** ends its calls there. `update` exits with **code 4** (3 after a
refusal by the source), the job stops at the step 'update' and builds no table. What is stored
stays and counts for its own call, so the next run asks nothing twice and skips nothing. A run
in which **a single call failed** goes on with the other calls and then exits with code 4 too:
its line in the log names the call by its ids, and the next run asks it again.

## When the drive goes away during a run
The raw answers, the progress files and the country extracts are on an external drive, reached
through links in `data/`. If the drive is disconnected while a run is going on, no answer can be
saved any more. **The run stops at once and makes no further call.**

- **The test is whether the folders are there, not which error came back.** Before each call, and
  after any error, the run checks that the store's folder still leads to a folder, and for the
  series also the progress file's. A connection that fails and a drive that is missing can raise
  the same kind of error, so the kind says nothing.
- **An error of a single call stays that call's own.** With the folders there, a bad answer or a
  cut connection is logged and the run goes on, as before.
- **This holds for every kind of call** (series, totals, automated totals, old titles) and for
  the country step, which sends no request. There, a day is recorded as "no file" only while the
  folders are there to look in, so a missing drive never removes a day's extract.

`update` then exits with **code 4**, and its summary and last line say that the store could not
be written. The job stops at that step, builds no table and delivers nothing. Progress is saved
only if its own folder is still there.

**After such a stop,** connect the drive and start the job again, or leave it to the next
Tuesday. Nothing has to be repaired: every answer stored before the stop counts, and the next
start asks only the rest.

**Two limits.** A drive that is full or read-only still leads to a folder, so this check does not
see it. And the day check (below) cannot be made when the store cannot be read: the next start
makes it for its own calls, not for the ones stored before the stop.

## The day check
The Analytics API answers a range of days with the days it has. A call made before a day is
published therefore looks like a call for a page nobody read that day, and one call cannot tell
the two apart. So after its calls `cancerpulse update` looks at all of them together and says
one of three things about the span's last day:

- **every**: it came back for every call. The run goes on.
- **none**: no call returned it. Wikimedia had not published it yet.
- **some**: Wikimedia was publishing it while the run was going on, so the calls made before it
  was there hold it as a day without views.

On **none** or **some**, `update` stops with **exit code 75** and one message in counts. The job
stops at the step 'update', builds no table and delivers nothing. `update` also writes one
record next to the stored answers for each window the run wrote into
(`unpublished/<window>.json`: the last day that did come back for every call), and from then on
that window counts only up to that day. So the next run asks
for the missing days again, and no table can be built with a zero for them: a build through
such a day stops with "no raw answer up to …". No stored answer is changed or removed.

**How a call is judged.** A call *returned* the day when its answer lists it, with or without
views (the API lists a day with 0 views when only traffic it classes as automated reached the
page). Each series is checked against its own day before, and only a series with **20 or more
views the day before** is judged: most series are small, and the API lists a small page on one
day and leaves it out on the next. Three kinds of calls are judged, each on its own: the series'
views, each Wikipedia's total, and the core Wikipedias' automated totals. A run counts as
*every* when all three tests pass for each kind (`DAY_CHECK_*` in `update.py`):

| Test, over the judged calls | Measured on 704 stored days | Passes when |
|---|---|---|
| Share that returned the last day, against the same share one day back | at most 0.32 points under | at most 5 points under |
| The same in each tenth of the run, in the order of the calls (tenths with 20 or more judged calls) | at most 2.27 points under | at most 10 points under |
| Most judged calls in a row without the last day | none on 684 days, one on 20 days | at most 5 |

The measured numbers come from this project's own stored answers: each day from 2025-01-03 to
2026-12-07 taken as a run's last day, in the update's call order (519 to 1,588 of the 5,892
calls judged, at most 3 of them without the day). The thresholds start from those of
NewsAttention's check (5 points, 10 points, 10 calls in a row). Its rule for which calls are
judged, every call with a row the day before, does not fit this project: on the same 704 days
77 to 644 such calls lack the day, up to 7 of them in a row, and the share moves by up to 6
points from one day to the next, so 10 of those days would have stopped a run with nothing
wrong. With the 20-view floor the limit in a row can be 5.

**Old titles are not judged.** No old title has 20 or more views a day (on four days in
late 2026, none of the 170 did): they are redirects with a few readers. They are asked last,
after every series, and a day that is published stays published, so when the series' calls all
returned the day it was out before the first old title was asked. When the run's verdict is
none or some, the old titles' window is recorded with the others, so their answers also count
only up to the published day and are asked again.

**What it catches and what it does not.** A run made hours early, the usual mistake, is always
caught: every judged call lacks the day. A run that starts just before the day is published
loses it for its first calls only: tried on 101 of those days, it was caught from the sixth
judged call, which was between the 20th and the 43rd call of the run (about 45 seconds of
calls). A day that arrives within those first calls is not caught; at most 42 series, at most 5
of them with 20 or more views the day before, could then hold that day without views.

**After a stop.** Run the update again later: a run through the same day fetches a new window
that starts at the missing day. If that window was itself asked too early, a further try for it
on the same day sends nothing (a stored answer is never fetched again) and says so; a run
through a later day asks again. The weekly job needs nothing by hand: the next Tuesday's window
starts at the first missing day.

## The dry run
`CANCERPULSE_DRY_RUN=1` sends no request at all: `update` only says what it would fetch (the
calls of each kind, the windows they go to, and their total against the cap of 7,000), the
tables as they are are validated, a pack is built with carry-over and checked, and nothing is
delivered. `cancerpulse update --through <day> --dry-run --cap-analytics 7000` gives the same
plan for any day.

## Costs
None in money: the job runs on the maintainer's computer, and storage on the dataset hosts is
free at this size.
