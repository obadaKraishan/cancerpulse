# CancerPulse

**Not medical advice.** CancerPulse measures how often people read about cancer on Wikipedia;
it holds no medical information. For questions about your own health, talk to a doctor or nurse.

CancerPulse will be a daily index of public attention to cancers, screening tests and treatments
on Wikipedia, by language, and by country where Wikimedia's privacy-protected country data
allow. A calendar will sit beside it: awareness months, changes to screening guidelines, FDA
approvals and, possibly, public figures' announced diagnoses, so that rises in attention can be
read against what happened.

**Work in progress: nothing is released yet.**

## Who it is for
- Researchers in health communication and public health who study attention to cancer.
- Journalists, cancer charities and educators who want to see when people look for information.

## What it is not
- It is not medical advice and not medical information.
- Page views count reading, not illness: they are not a count of cases or a sign of risk.
- It holds no data about people who read Wikipedia. Country figures are used only as Wikimedia
  publishes them, with no filling of missing rows.

## Independence
CancerPulse is an independent research project. It is not affiliated with or endorsed by NCI,
the Wikimedia Foundation or any AI company.

## Development
```bash
uv sync
uv run pytest
```

## License
The code is licensed under the Apache License 2.0 (see [LICENSE](LICENSE)). The data licenses
will be set at the first release.
