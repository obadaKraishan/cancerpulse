# Licenses

## The data: CC0 1.0

Every data file of the release is dedicated to the public domain under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Its sources allow it:

| Source | Used for | The source's terms |
|---|---|---|
| Wikimedia Analytics API | page views (`views_language_daily`, `totals_daily`, `series`) | "Data provided by the API is available under the CC0 1.0 license" |
| Wikimedia's differentially private `country_project_page` files | `views_country_daily` | "All Analytics datasets are available under the Creative Commons Zero (CC0) public domain dedication, unless otherwise specified." |
| Wikidata | `topics` | "All structured data … is released into the public domain under Creative Commons Zero." |
| US Federal Register and GovInfo, the USPSTF, the FDA | `calendar` | dates, names and links only, from US federal pages |

Article titles are names of Wikipedia articles; no article text is included. [sources.md](sources.md)
quotes each source's terms in full.

## The code: Apache-2.0

The software in this repository is licensed under the Apache License, Version 2.0 (see
`LICENSE`). Code ported from NewsAttention (Apache-2.0, same author) is named in `NOTICE` and in
[provenance.md](provenance.md).

## Language models

The release's data uses no text written by a language model. One step of topic set v1 used a
model, and this project makes an exception for it:

- **The 39 seed rows** of topic set v1 (screening tests, treatments, two vaccines and a few
  general cancer items) are Wikidata items that a language model, `claude-opus-5-5` (Anthropic;
  proprietary), proposed from a seed list of names. The maintainer checked each one, one by
  one, and dropped the ones that were wrong. Each released row is a fact taken from Wikidata (the
  item's id, its English label and its articles' titles); the model chose which items to look
  at, and none of its text ships.
- These rows keep their provenance, `llm_drafted_human_validated`, and the model's name in the
  `model` column, so a user can leave them out.
- Every other topic is `rule_selected`: chosen by a fixed rule (a malignant-neoplasm code) from
  Wikidata's human-edited items, with no model involved. The calendar's rows are copied by code
  from US federal pages.

A later version that uses a model on the data will say so here and in the data card, by row.

## The cover

The covers in `assets/` are drawn from the dataset's page views by `src/cancerpulse/cover.py`.
Their type is Inter 4.1 by Rasmus Andersson, under the SIL Open Font License 1.1, taken from its
official release; the font files are not in this repository (see `NOTICE`).

## Marks

Wikipedia and Wikimedia are trademarks of the Wikimedia Foundation. CancerPulse is an independent
project and is not endorsed by or affiliated with the Wikimedia Foundation, the US federal
government, the USPSTF, the FDA or the National Cancer Institute.
