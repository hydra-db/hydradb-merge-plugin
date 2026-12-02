# merge-hydradb

Sync records from [Merge](https://merge.dev)'s unified API (ticketing, CRM, HRIS,
ATS, accounting, file storage) into [HydraDB](https://hydradb.com) knowledge.

## Install and run

```bash
pip install "merge-hydradb>=0.2.0"

export MERGE_API_KEY=...          # Merge production API key
export MERGE_ACCOUNT_TOKEN=...    # the linked account to pull from
export HYDRADB_API_KEY=...        # from the HydraDB dashboard
export HYDRADB_DATABASE=...       # target HydraDB database

merge-sync ticketing tickets
```

The two arguments are the Merge category and model. They default to `ticketing`
and `tickets`. Run `merge-sync --help` for the full list of settings.

Merge requests and HydraDB ingest requests are tried again on HTTP 429, 5xx,
timeouts, and dropped connections (up to 4 retries with backoff). Other errors
stop the run.

The full guide is in the
[GitHub repository](https://github.com/hydra-db/hydradb-merge-plugin#readme).
