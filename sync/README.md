# merge-hydradb

Sync records from [Merge](https://merge.dev)'s unified API (ticketing, CRM, HRIS,
ATS, accounting, file storage) into [HydraDB](https://hydradb.com) knowledge.

## Install and run

Version 0.2.0 is not on PyPI yet. `pip install merge-hydradb` installs 0.1.0,
which does not have the `merge-sync` command. Until 0.2.0 is on PyPI, install
from GitHub as shown below. When 0.2.0 is on PyPI,
`pip install "merge-hydradb>=0.2.0"` replaces the GitHub install.

HydraDB ingest goes through the HydraDB TypeScript SDK, which runs on Node.js.
Install Node.js 22 or later, then install the pinned SDK once per user (the
HydraDB CrewAI, LangChain and Hermes plugins use the same install):

```bash
npm install --prefix "$HOME/.hydradb/python-plugins" --save-exact @hydradb/sdk@2.1.8
pip install "merge-hydradb @ git+https://github.com/hydra-db/hydradb-merge-plugin.git@main#subdirectory=sync"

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
