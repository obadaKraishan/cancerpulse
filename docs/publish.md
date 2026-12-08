# Publishing

How CancerPulse versions reach Hugging Face, Kaggle and Zenodo, and what the maintainer checks.

## Weekly versions (0.1.1, 0.1.2, …)

The weekly job ([automation.md](automation.md)) runs on Tuesdays at 10:17 Central on the
maintainer's computer. It fetches the new days of every series and of the renamed series' old
titles, rebuilds and validates the tables, builds the next patch version with every unchanged
file carried over byte for byte, checks it, and opens a **draft pull request** on the Hugging
Face dataset with only the files that are new or changed.
It uses its own token, which can read the dataset and open pull requests and nothing else.

Before merging, the maintainer opens the pull request and checks:

1. **"checks: all passed"** is in its description (the job opens a pull request only after the
   validator, the release check and the pack's hashes pass);
2. **the counts** in the description: the span's last day is the day before the run; the rows of
   `views_language_daily` and `totals_daily` grew by about one week (about 41,000 and 1,460 rows);
   `topics`, `series` and `calendar` did not change unless a session changed them; files changed
   are the current year's and the documents, and none was removed. A version that corrects
   earlier values replaces the files of the years it touches too; its description then ends
   with "Correction:" and the sentence the data card carries (version 0.1.1 replaces every
   year's `views_language_daily` file for three corrected series);
3. the job's notification or the repository's issues show no stop.

Then he publishes the draft and merges it; the merge is the release. Weekly versions are not
tagged, and get no Zenodo record and no Kaggle version.

**When a run cannot go on** it stops before it changes anything: with the data drive not
mounted, the repository not on a clean `main`, the shared Wikimedia lock busy for a minute, under
5 GiB free, a token that can do more than read and open pull requests, a pull request still open
on the dataset, or main not holding the previous pack by hash. A start missed while the computer
sleeps runs when it wakes. In the next run each call asks for every day since its own last
stored day, so no day is lost.

**When something looks wrong,** he closes the pull request instead of merging it, and the
delivery is marked as withdrawn in the job's record of deliveries; the next Tuesday's run then
builds the same version number again from `main`. Closing alone is not enough: the job does not
build a version twice while its delivery stands. Version 0.1.1 went this way: its first pull
request (2026-12-08, through 2026-12-07) lacked the old titles' views of the 163 renamed series
on its four new days, was closed unmerged, and 0.1.1 is the following run's version.

**When a cap stops the calls,** the run stops at the step 'update' (exit code 4) and builds no
table; the next run asks the calls that were left from their own last stored day
([what each call asks for](automation.md#what-each-call-asks-for)).

**When Wikimedia has not published the last day yet,** the run stops after its calls (exit code
75) and builds no table: a call made too early looks like a page nobody read that day, and the
day would be stored as zeros. The stored answers then count only up to the last day that came
back for every call, and the next run asks for the later days again
([the day check](automation.md#the-day-check)).

A run that stops leaves one notice ("Weekly update stopped", an issue on this repository, or a
notification on the computer) and never retries.

## Minor versions (0.2.0, …)

A minor version (a new topic set, new tables, a method change) is built and checked in a
maintenance session, uploaded as a pull request, tagged `v<version>` on the dataset after the
merge, mirrored to Kaggle as a new version, and archived on Zenodo through a GitHub release of
this repository. The calendar is refreshed in these sessions.

**The Kaggle page.** `cancerpulse release kaggle` writes the Kaggle folder: one plain CSV per
table, the start-here files, the field list, the known breaks, and `dataset-metadata.json` with
every setting the page has (public visibility, description, tags, sources, update frequency,
file and column descriptions). A settings update sends every setting at once, so it is sent only
from this full file, and never with a cover: the command line would crop it at fixed pixels. The
cover (`assets/cancerpulse_kaggle.png`) is set by hand on the website.

## The first version, 0.1.0

0.1.0 (2026-12-05) was uploaded privately, checked file by file against its manifest, read by
the maintainer, then made public on Hugging Face (tag `v0.1.0`), mirrored to Kaggle (one plain
CSV per table, the start-here file first; the cover from `assets/cancerpulse_kaggle.png`, set by
hand) and archived on Zenodo (https://doi.org/10.5281/zenodo.24867909, all versions).
