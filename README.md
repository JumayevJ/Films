# Films

**A Python Telegram bot for browsing a movie catalog.**

Films provides a small conversational interface for discovering movie entries and helps an administrator maintain the catalog from Telegram. It uses the Telegram Bot API and local JSON storage. The bot does not host, download or stream movies; it stores administrator-provided reference links.

## Implemented capabilities

- Search movie titles and descriptions (up to five matching results).
- Browse the catalog or request a random recommendation.
- Add a movie through an administrator-only, five-step conversation: title, description, genre, year and Telegram link.
- Send administrator broadcast messages to registered user IDs.
- Persist movie and user records in JSON and record activity in a local log.
- Load configuration from environment variables or a local JSON file. The interface is in Uzbek.

## Run locally

You need Python, Git, a Telegram bot token from BotFather, and your own numeric Telegram user ID for the administrator account.

```bash
git clone https://github.com/JumayevJ/Films.git
cd Films
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows PowerShell, replace the activation line with `.\.venv\Scripts\Activate.ps1`.

Choose one configuration method:

**Option A — environment variables** (PowerShell):

```powershell
$env:TELEGRAM_BOT_TOKEN = 'replace-with-your-bot-token'
$env:TELEGRAM_ADMIN_ID = '123456789'
python main.py
```

Replace the placeholders with your own local credentials. Do not paste a real bot token into the repository, an issue, or a screenshot.

**Option B — local config file:** copy [`config.example.json`](config.example.json) to `config.json`; set `token` to your bot token and `admin_id` to your own positive Telegram numeric ID. Run `python main.py`. Environment variables take precedence when present. The local config and generated `data/` directory are gitignored.

| Configuration | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Bot API token, supplied locally |
| `TELEGRAM_ADMIN_ID` | Numeric ID of the authorized administrator |
| `config.json` (optional) | Local fallback for `token` and `admin_id` |

## Usage

Open your configured bot in Telegram. Start with `/start`, then use these commands:

| Command | Behavior |
| --- | --- |
| `/help` | List supported user and administrator commands |
| `/search Example` | Find movie titles or descriptions containing “Example” |
| `/random` | Return a random catalog entry, if any exist |
| `/list` | List stored titles and years |
| `/addmovie` | Administrator: follow prompts to add an entry |
| `/cancel` | Cancel an active add-movie conversation |
| `/broadcast <message>` | Administrator: send a message to recorded user IDs |
| `/admin` | Administrator: show the current admin menu |

For a safe demo, add a fictional sample movie with a reference to a Telegram channel you own or have permission to use. The implementation checks that year input contains digits and the link starts with `https://t.me/` or `t.me/`; it does not verify the linked content. Use only lawful reference links.

## Structure

| File | Responsibility |
| --- | --- |
| [`main.py`](main.py) | `MovieBot` registers command and conversation handlers; `Database` reads/writes local JSON; `Logger` records activity |
| [`requirements.txt`](requirements.txt) | Pinned `python-telegram-bot==22.8` dependency |
| [`config.example.json`](config.example.json) | Safe template for the optional local configuration |
| [`test_main.py`](test_main.py) | Configuration and first-run activity-log unit tests |

At runtime, the bot writes `data/movies.json`, `data/users.json`, and `data/activity.log` as needed. The data files contain administrator-provided catalog references and Telegram identifiers; treat them as private local records.

## Tests

Run the existing unit tests from the repository root:

```bash
python -m unittest -v
```

Four tests cover environment precedence, local configuration fallback, safe validation errors, and log-directory initialization. All four passed in an isolated local copy of commit `e6c4aa6` using the pinned Telegram library (22.8) during the December 17, 2026 documentation review. The tests do not contact Telegram. Live polling and message delivery were not exercised.

## Current limitations and roadmap

- **Admin menu:** the menu displays inline buttons for statistics, broadcasts and the movie list, but no callback-query handler is registered. Use the implemented commands; wire the buttons or remove them.
- **Storage:** JSON writes are not atomic and the catalog is not a relational database. Introduce atomic writes or SQLite and test missing, corrupt and concurrent records.
- **Validation:** add year bounds and real URL parsing; cap message lengths and paginate long catalogs to fit Telegram limits; handle empty searches explicitly.
- **Privacy and reliability:** define retention for user IDs/activity logs, avoid broad error logging, and test command authorization plus broadcast failures using mocks.
- **Demo:** capture a short walkthrough using a fresh bot and fictional catalog data after the testable command flows are complete.

No live deployment, audience size or production readiness is claimed.
