# CancerPulse

**Not medical advice.** CancerPulse measures attention to Wikipedia pages: how often people
open articles about cancers, screening tests and treatments. It says nothing about anyone's
health and holds no medical information. For questions about your own health, talk to a doctor
or nurse.

CancerPulse will be a daily index of public attention to cancers, screening tests and treatments
on Wikipedia, by language, and by country where Wikimedia's privacy-protected country data
allow. A calendar will sit beside it: awareness months, changes to screening recommendations,
FDA approvals and, possibly, public figures' announced diagnoses, so that rises in attention can
be read against what happened.

**Work in progress: nothing is released yet.**

## Who it is for
- Researchers in health communication and public health who study attention to cancer.
- Journalists, cancer charities and educators who want to see when people look for information.

## What it is not
- It is not medical advice and not medical information.
- Page views count reading, not illness: they are not a count of cases or a sign of risk.
- It holds no data about people who read Wikipedia.
- Country figures are used only as Wikimedia publishes them: a page appears for a country and
  day only when its privacy-protected count is above 90 views (550 or 1,000 for some countries),
  missing rows are never zeros, and nothing is filled in.

## How it is built (drafts)
- [Sources and their terms](docs/sources.md)
- [The topic set](docs/topics.md)
- [Schema](docs/schema.md) and [method](docs/method.md)
- [The calendar](docs/calendar.md)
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
The data licenses will be set at the first release (CC0 is proposed in the schema draft).
