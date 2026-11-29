# UCI Adult (census income), for Option C

| | |
|---|---|
| source | UCI Machine Learning Repository, dataset 2, <https://archive.ics.uci.edu/dataset/2/adult> (files from <https://archive.ics.uci.edu/ml/machine-learning-databases/adult/>) |
| citation | Becker, B. & Kohavi, R. (1996). *Adult*. UCI Machine Learning Repository. doi:10.24432/C5XW20 |
| licence | CC BY 4.0, as stated on the UCI dataset page (`adult.names` states none) |
| fetched | 2026-11-29 by `python scripts/data/fetch_adult.py`; `--check` verifies the cache |
| cached at | `.cache/raw/` (gitignored, not committed) |

| file | rows | sha256 |
|---|---|---|
| `adult.data` | 32,561 (official train) | `5b00264637dbfec36bdeaab5676b0b309ff9eb788d63554ca0a249491c86603d` |
| `adult.test` | 16,281 (official test, **held out**; a header line `|1x3 Cross validator`, labels end in ".") | `a2a9044bc167a35b2361efbabec64e89d69ce82d9790d2980119aac5fd7e9c05` |
| `adult.names` | description | `c248284c0b5de30c9e1958d6cdd168a34a654758b620e68f46aefa83fc0a576a` |

**Processed data:** `cd apps/ml_target && python -m ml_target.data` writes `.cache/ml/{train,valid,test}.parquet` and
`manifest.json` (hashes, row counts, positive rates). The cleaning rules are in
`apps/ml_target/ml_target/data.py`.

**Read results with these in mind:**
- The data comes from the 1994 US census.
- The positive rate differs a lot by sex: 30.6 % of men and 10.9 % of women in `adult.data`.
- `fnlwgt` is a census sampling weight (dropped), and `education` duplicates `education-num`
  (dropped).
