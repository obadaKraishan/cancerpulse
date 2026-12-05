**Not medical advice.** CancerPulse counts how often Wikipedia articles about cancers, screening
tests, treatments and vaccines were read, each day and in each language, from 2015-07-01 to
$end. It measures attention to pages, not health: it says nothing about illness, risk, screening
or treatment, holds no data about readers, and collects no people.

This is the Kaggle copy of the Hugging Face dataset $hf_url (version $version), with one plain
CSV file per table. The Hugging Face page has the same tables as Parquet files and a fuller
description.

## Start here

- **`00_start_here.csv`**: one row per topic and month ($start_rows rows), with the views of the
  topic's English Wikipedia article, the views of its articles in every Wikipedia together, and
  English Wikipedia's total views that month. It opens in Excel or any spreadsheet.
- **`00_start_here.xlsx`**: the same rows, with a sheet that explains each column.
- **The last month is partial**: $last_month holds $last_month_days days (the `days` column gives
  each month's days), so its low total is not a drop.
- **`fields.csv`** explains every column of every file.
- The daily tables are large (`views_language_daily.csv` has $rows_views_language_daily rows):
  more than a spreadsheet holds. Read them with R, Python or a database, for example
  `pandas.read_csv("/kaggle/input/cancerpulse/views_language_daily.csv")`.

## Files

| File | Rows | What a row is |
|---|---:|---|
| `topics.csv` | $rows_topics | a Wikidata item: a cancer, a screening test, a treatment or a vaccine |
| `series.csv` | $rows_series | an article on a topic in one Wikipedia |
| `views_language_daily.csv` | $rows_views_language_daily | views of a series on a day (exact; agent `user`) |
| `totals_daily.csv` | $rows_totals_daily | all views of a Wikipedia on a day (the denominator) |
| `views_country_daily.csv` | $rows_views_country_daily | a series, a country and a day where Wikimedia's noisy count passed the 90-view threshold |
| `calendar.csv` | $rows_calendar | a dated US event: awareness month, USPSTF final recommendation, FDA approval |
| `known_breaks.csv` | | the days Wikimedia changed its bot detection, with the step in each core Wikipedia |

## Read with care

- **Country counts** are Wikimedia's differentially private figures, used as published: a page
  appears for a country only when its noisy count passed the release threshold (90 views for
  lower-risk countries; Wikimedia's README says more than 90, the files hold counts of 90 or
  more). A missing row is not a zero.
- **Known breaks:** Wikimedia changed how it tells people from automated traffic on 2025-03-15,
  2026-06-20 and 2026-10-26, and single Wikipedias step down at those dates. Do not compare a
  language across them without allowing for them (`known_breaks.csv`).
- **Redirects are not added**, and the calendar is US-centred and incomplete.

## License and source

Data: CC0 1.0 (Wikimedia's page views, Wikimedia's differentially private country files and
Wikidata are CC0; the calendar holds dates, names and links from US federal pages). Code:
Apache-2.0, https://github.com/obadaKraishan/cancerpulse; the code and documents are archived
on Zenodo, https://doi.org/10.5281/zenodo.24867909 (all versions).

Wikipedia and Wikimedia are trademarks of the Wikimedia Foundation. CancerPulse is an
independent project and is not endorsed by or affiliated with the Wikimedia Foundation.
