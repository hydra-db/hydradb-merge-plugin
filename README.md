<p align="center">
  <img src="assets/icon.png" width="88" alt="HydraDB" />
</p>

<h1 align="center">HydraDB for Merge</h1>

<p align="center">
  Turn 220+ business tools into graph-native memory, through one
  <a href="https://merge.dev">Merge</a> connection.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-FF5719" alt="MIT license" />
  <img src="https://img.shields.io/badge/python-3.9%2B-FF5719" alt="Python 3.9+" />
  <img src="https://img.shields.io/badge/HydraDB-context%20API-111111" alt="HydraDB" />
</p>

---

[Merge](https://merge.dev) gives you one API for 220+ ticketing, CRM, HRIS, ATS,
accounting, and file-storage tools. [HydraDB](https://hydradb.com) turns data
into a graph you can recall from. This connector joins the two: your customers'
business records flow through Merge into a HydraDB knowledge graph, ready for an
agent or app to query.

## Quick start

> **Release status.** This README is for version 0.2.0. Version 0.2.0 is not
> on PyPI yet. `pip install merge-hydradb` installs 0.1.0, an older version
> that does not have the `merge-sync` command. Until 0.2.0 is on PyPI, install
> from GitHub as shown below.

HydraDB ingest goes through the HydraDB TypeScript SDK, which runs on Node.js.
Install Node.js 22 or later, then install the pinned SDK once per user. The
HydraDB CrewAI, LangChain and Hermes plugins use the same install.

```bash
npm install --prefix "$HOME/.hydradb/python-plugins" --save-exact @hydradb/sdk@2.1.8
pip install "merge-hydradb @ git+https://github.com/hydra-db/hydradb-merge-plugin.git@main#subdirectory=sync"

export MERGE_API_KEY=...          # Merge production API key
export MERGE_ACCOUNT_TOKEN=...    # the linked account to pull from
export HYDRADB_API_KEY=...        # from the HydraDB dashboard
export HYDRADB_DATABASE=...       # target database

merge-sync ticketing tickets
```

The two positional arguments are the Merge **category** and **model**. They
default to `ticketing` and `tickets`. `merge-sync --help` shows the settings.

When 0.2.0 is on PyPI, `pip install "merge-hydradb>=0.2.0"` replaces the
GitHub install.

To work on the code, install the SDK as above, install from a checkout, and run the tests:

```bash
pip install -e "sync/[test]"
python -m pytest
```

## What it does

- **Any Merge model.** Tickets, contacts, employees, candidates, documents, and
  more, selected by category and model.
- **Incremental.** Pass `MERGE_MODIFIED_AFTER` (ISO 8601) to pull only records
  changed since the last run.
- **Resilient.** Merge requests and HydraDB ingest requests are tried again on
  HTTP 429, 5xx, timeouts, and dropped connections (up to 4 retries with
  backoff, `Retry-After` is used when it is a number of seconds). TLS errors
  on Merge requests are not tried again. Other errors
  stop the run. Per-item text is capped at 8,000 characters, and record ids
  longer than HydraDB's 100-byte limit are shortened to a stable hash.
- **Recall-ready.** Each record is normalized and ingested as HydraDB knowledge,
  so it comes back through the context API and graph queries.

## Configuration

| Variable | Required | Description |
| - | - | - |
| `MERGE_API_KEY` | yes | Merge production API key. |
| `MERGE_ACCOUNT_TOKEN` | yes | Token for the linked account to sync. |
| `HYDRADB_API_KEY` | yes | HydraDB API key from the dashboard. |
| `HYDRADB_DATABASE` | yes | Target HydraDB database. |
| `HYDRADB_COLLECTION` | no | Collection inside the database. |
| `HYDRADB_BASE_URL` | no | HydraDB API URL. Default `https://api.hydradb.com`. |
| `MERGE_CATEGORY` | no | Default category when no argument is given. |
| `MERGE_MODEL` | no | Default model when no argument is given. |
| `MERGE_MODIFIED_AFTER` | no | ISO 8601 cutoff for an incremental pull. |

## Also: HydraDB as a tool for Merge agents

The reverse direction lives in [`agent-handler/`](agent-handler/). It registers
HydraDB's hosted MCP server (`mcp.hydradb.com`) as a Merge Agent Handler Custom
MCP Connector, so agents built on Agent Handler can call HydraDB's recall,
ingest, and graph tools alongside Merge's connectors. See
[`agent-handler/README.md`](agent-handler/README.md) for the setup steps.

## License

MIT. See [LICENSE](LICENSE).
