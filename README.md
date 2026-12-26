# Datalyst

Ask your databases questions in plain English. Datalyst finds the right tables, writes the query, checks that it only reads, runs it, and says in plain English what the data shows, with a table or a chart.

It is open source, runs on your own server, and works with the AI model you choose: OpenAI, Anthropic, Google Gemini, Groq, or a local one through Ollama, LM Studio or vLLM.

## What it does

- **Chat with your data.** Ask follow-up questions, speak instead of typing, and attach CSV, Excel, Parquet or PDF files.
- **Learns what your data means.** An admin explains it by speaking, and checks what Datalyst makes of it.
- **Works on messy databases.** It profiles columns, finds joins nobody declared, and describes tables whose names mean nothing.
- **Only reads.** Every query is checked, runs in a read-only session, and should use a read-only login.
- **Remembers.** Chats can be continued later, and each person's definitions ("revenue means paid orders") are kept.
- **Connects to AI tools.** ChatGPT, Claude, Gemini, Codex, Cursor and others can ask Datalyst questions over MCP.
- **Made for teams.** Admins choose who can use which data, and every answer shows how it was made.

## Supported data

| Source | Tested versions |
|---|---|
| PostgreSQL | 13 to 18 |
| MySQL | 8.0, 8.4, 9 |
| MariaDB | 10.11, 11.4, 11.8 |
| SQL Server | 2017, 2019, 2022, 2025 |
| Oracle Database | 18c, 21c, 26ai |
| ClickHouse | 24.3, 24.8, 25.3, 25.8, 26.3, 26.8 |
| MongoDB | 6.0, 7.0, 8.0, 8.2, 9.0 |
| SQLite | Version 3 files |
| Files | CSV, Excel (`.xlsx`, `.xlsm`), Parquet, tables in PDFs |
| Google Sheets | Shared by link, or private with a service account |
| S3 buckets | CSV, Excel, Parquet and PDF files on Amazon S3, or storage that works the same way, such as Cloudflare R2 and MinIO |

Cloud versions of these databases use the same connectors, but aren't part of the automatic tests. [Connecting databases](docs/databases.md) has the details.

## Install

You need Docker with Compose v2.

```bash
git clone https://github.com/mohdfurkan4903/datalyst.git && cd datalyst
```

```bash
cp deploy/.env.example deploy/.env
```

In `deploy/.env`, set two long random values. `openssl rand -hex 32` makes one:

- `METASTORE_PASSWORD`: the password of Datalyst's own database.
- `DATALYST_SECRET_KEY`: encrypts the database passwords you save. Keep a copy.

```bash
docker compose -f deploy/compose.yaml up -d
```

Then open `http://localhost`. After the first step, everything is under **Settings**, in the menu with your name:

1. **Create the admin account.** This page only appears while there are no users.
2. **AI model:** choose the provider and model, enter the key, and save.
3. **Data:** add a database with a read-only login, or upload a file. It is ready within a minute or two.
4. **People:** add your team.

For a real server with HTTPS and backups, follow the [deployment guide](docs/deployment.md). Without Docker, follow [these steps](docs/install-without-docker.md).

## Documentation

| Guide | For |
|---|---|
| [Using Datalyst](docs/using.md) | Everyone: chats, voice, memory, files |
| [Connecting AI tools](docs/ai-tools.md) | ChatGPT, Claude, Gemini, Codex and other MCP clients |
| [Connecting databases](docs/databases.md) | Read-only logins, encryption, SSH tunnels, cloud sign-in |
| [Deployment](docs/deployment.md) | Running it on a server: setup, backups, upgrades, troubleshooting |
| [Domain, HTTPS and proxy](docs/https.md) | Caddy, Nginx or another proxy |
| [Install without Docker](docs/install-without-docker.md) | Linux services, or a Mac to try it |
| [Settings](docs/settings.md) | Every setting and environment variable |
| [API and commands](docs/api.md) | Scripts, and correcting what Datalyst knows |
| [Architecture](docs/architecture.md) | The parts, how each behaves, and safety |
| [Changing the code](docs/changing-code.md) | Recipes for common changes, tests, what often goes wrong |
| [Contributing](CONTRIBUTING.md) | Development setup and tests |
| [Evals](evals/README.md) | How accuracy is measured |

## License

[MIT](LICENSE)

The Docker image also contains [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) by Kyutai, which reads answers aloud: the program is MIT, [its model](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning) is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its [speakers](https://huggingface.co/kyutai/tts-voices): Alba is by Alba MacKenna (CC BY 4.0), Mary, Michael and Jane are from the [VCTK corpus](https://datashare.ed.ac.uk/handle/10283/3443) (CC BY 4.0), and Marius and Javert were donated (CC0).
