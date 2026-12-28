# merge-hydradb

Sync records from [Merge](https://merge.dev)'s unified API (ticketing, CRM, HRIS,
ATS, accounting, file storage) into [HydraDB](https://hydradb.com) knowledge.

## Install and run

HydraDB ingest goes through the HydraDB TypeScript SDK, which runs on Node.js.
Install Node.js 22 or later, then install the SDK once per user (the
HydraDB CrewAI, LangChain and Hermes plugins use the same install):

```bash
npm install --prefix "$HOME/.hydradb/python-plugins" --save-exact @hydradb/sdk@2.1.11
pip install "merge-hydradb>=0.2.1"

export MERGE_API_KEY=...          # Merge production API key
export MERGE_ACCOUNT_TOKEN=...    # the linked account to pull from
export HYDRADB_API_KEY=...        # from the HydraDB dashboard
export HYDRADB_DATABASE=...       # target HydraDB database

merge-sync ticketing tickets
```

The plugin accepts 2.1.11 or a later 2.x version of the SDK, and 2.1.8. It refuses
2.1.9, which drops the `app_knowledge` ingest field.
Before you move an existing 2.1.8 install to 2.1.11, upgrade every HydraDB
Python plugin that shares it: older plugin releases start only with 2.1.8.

The two arguments are the Merge category and model. They default to `ticketing`
and `tickets`. Run `merge-sync --help` for the full list of settings.

Merge requests and HydraDB ingest requests are tried again on HTTP 429, 5xx,
timeouts, and dropped connections (up to 4 retries with backoff). Other errors
stop the run.

The full guide is in the
[GitHub repository](https://github.com/hydra-db/hydradb-merge-plugin#readme).
