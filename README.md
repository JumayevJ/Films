# Films

Films is a Python Telegram bot for browsing a movie catalog. Users can search by title, list the catalog, or get a random suggestion. An administrator adds entries in a guided conversation. The bot interface uses Uzbek.

## Run locally

1. From the repository root, create a virtual environment with `python -m venv .venv` and activate it for your shell.
2. Install dependencies with `python -m pip install -r requirements.txt`.
3. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ADMIN_ID` in the process environment. You can also copy `config.example.json` to `config.json` and fill in the values locally. Environment variables take precedence when present.
4. Start polling with `python main.py`. Use `/help` to see the commands or `/addmovie` from the administrator account to add the first entry.

The bot creates `data/` automatically for the JSON catalog, user records, and activity log. Git ignores `config.json` and `data/`. Keep credentials and user records off GitHub.

## Verify

Run `python -m unittest -v` from the repository root. The tests cover configuration and first-run storage without contacting Telegram.
