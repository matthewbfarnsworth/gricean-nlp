# analysis

These scripts turn the study's database into the results in `results.md` and the charts in `figures/`. The data itself, in `data/`, isn't included in this repository, since participants agreed to its use for the class project only.

## Setup

From the repository root:

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## From the live database to the results

1. Export the database from Cloudflare. Run this in `app/`:

   ```
   npx wrangler d1 export gricean-nlp --remote --output=../data/gricean-2026-12-08.sql
   ```

2. Load the export into a new SQLite database and remove the two test sessions, numbered 0 and 1. Run these from the repository root:

   ```
   sqlite3 data/gricean.db < data/gricean-2026-12-08.sql
   sqlite3 data/gricean.db < analysis/remove_test_sessions.sql
   ```

3. Run the scripts from the repository root:

   ```
   .venv/bin/python analysis/export.py
   .venv/bin/python analysis/transcripts.py
   .venv/bin/python analysis/analyze.py
   ```

   `export.py` writes each table to a CSV in `data/`, and `transcripts.py` writes every finished conversation to `data/transcripts.md` for reading. `analyze.py` keeps only finished sessions and writes `results.md` and `figures/`.
