# CancerPulse

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24867909.svg)](https://doi.org/10.5281/zenodo.24867909)

**Not medical advice.** CancerPulse measures attention to Wikipedia pages: how often people
open articles about cancers, screening tests and treatments. It says nothing about anyone's
health and holds no medical information. For questions about your own health, talk to a doctor
or nurse.

CancerPulse is a daily index of public attention to cancers, screening tests, treatments and
cancer-preventing vaccines on Wikipedia, from July 2015, in every language edition that has an
article, with a thin table by country where Wikimedia's privacy-protected country data allow. A
calendar sits beside it: US awareness months, USPSTF screening recommendations and FDA approvals,
so that rises in attention can be read against what happened. It collects no people.

**Status: published and updated weekly.** Release 0.1.0 (5 December 2026) covers 2015-07-01 to
2026-12-03: 392 topics (355 cancers, 13 screening tests, 22 treatments, 2 vaccines) in 5,892
article series in 209 Wikipedias, 19.5 million daily rows, the thin country table from
2023-02-06 and a calendar of 613 US events.
- The dataset on Hugging Face: <https://huggingface.co/datasets/obadakr/cancerpulse> (tag
  `v0.1.0`). New days arrive each week as a patch version (0.1.1, 0.1.2 …), proposed as a pull
  request on the dataset and published when the maintainer merges it.
- A copy of the same tables on Kaggle, one CSV file per table, renewed with each minor version:
  <https://www.kaggle.com/datasets/obadakraishan/cancerpulse>.

Start with `00_start_here.csv` (one row per topic and month, which opens in a spreadsheet); the
data card on Hugging Face explains every table, the known breaks in Wikimedia's bot detection and
what an absent row means. The code and documents of each release are archived on Zenodo:
<https://doi.org/10.5281/zenodo.24867909> (all versions; 0.1.0 is
<https://doi.org/10.5281/zenodo.24867910>).

## Who it is for
- Researchers in health communication and public health who study attention to cancer.
- Journalists, cancer charities and educators who want to see when people look for information.

## What it is not
- It is not medical advice and not medical information.
- Page views count reading, not illness: they are not a count of cases or a sign of risk.
- It holds no data about people who read Wikipedia.
- Country figures are used only as Wikimedia publishes them: a page appears for a country and
  day only when its privacy-protected count passed the release threshold of 90 views (550 or
  1,000 for some countries; Wikimedia's README says more than 90, and the files hold counts of
  90 or more), missing rows are never zeros, and nothing is filled in.

## How it is built
- [The data card](docs/data-card.md) and [how versions are published](docs/publish.md)
- [Sources and their terms](docs/sources.md) and [licenses](docs/licenses.md)
- [The topic set](docs/topics.md)
- [Schema](docs/schema.md) and [method](docs/method.md)
- [The calendar](docs/calendar.md)
- [The weekly update](docs/automation.md)
- [Prior art](docs/prior-art.md) and [provenance of the code](docs/provenance.md)

The counts are derived from Wikipedia through the Wikimedia Foundation's public data (page
views, the privacy-protected country files and Wikidata, all released under CC0).

## Independence
CancerPulse is an independent research project. It is not affiliated with or endorsed by NCI
(whose blog "Cancer Data Science Pulse" is unrelated), the Wikimedia Foundation, any body whose
events appear in the calendar, or any AI company. Wikipedia and Wikimedia are trademarks of the
Wikimedia Foundation.

## Development
```bash
uv sync
uv run pytest
```

## License
The code is licensed under the Apache License 2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)).
The data is released under CC0 1.0, as its sources are ([licenses](docs/licenses.md)).
