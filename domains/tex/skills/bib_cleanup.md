1. Parse all entries; report syntax errors, duplicate keys, and duplicate works (same DOI or normalized title).
2. Correct types: @article needs journal; @inproceedings needs booktitle; theses, reports, and arXiv preprints get their own type. Prefer the published version over the preprint.
3. Fields: DOI bare (no https://doi.org/), pages 12--34, "and" between authors, "and others" not "et al.", year four digits.
4. Protect capitals with braces for acronyms and names only: {MOSFET}, {B}ayesian. Never brace the whole title.
5. Use one journal style, full or ISO 4 abbreviated, as the venue requires.
6. Drop abstract, keywords, file, and url when a DOI exists.
7. Keep keys stable; if renaming, give an old-to-new map.
8. Missing data: mark as TODO in the report; never guess.
