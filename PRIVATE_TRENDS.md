# Private trending agent

A single Python editor uses the seven topic groups in trending_radar.py.
It reads RSS entries up to three hours old, checks publisher metadata,
filters duplicates and shortlists up to seven items. Trending means
recent editorial significance. Social share counts are unavailable.

## Enable on main

1. Start a private chat with your bot and send /start.
2. Under Settings → Secrets and variables → Actions, verify TELEGRAM_BOT_TOKEN
   and TELEGRAM_CHAT_ID (your positive numeric user chat ID). Keep both secret.
3. Set OPENROUTER_API_KEY for AI selection. The model receives public RSS
   excerpts, titles, categories, publisher names and story IDs only. It can
   choose up to three IDs or stay silent. Only feed text and links are rendered.
   Missing key, provider errors or invalid IDs trigger local ranking with
   MIN_RANK = 58. A valid empty list suppresses the alert.
4. Merge the workflow into main. Scheduled delivery starts automatically.
   Allow Actions to write the private-trend-history branch. This public
   branch contains story hashes and timestamps, never chat IDs or tokens.
5. In Actions → Private trending agent, leave send unchecked for a no-send
   RSS preview without secrets or prior history. Check send on main to run
   a real delivery subject to the same freshness and cooldown rules.

The schedule requests scans at minutes 07, 22, 37 and 52 every hour.
GitHub may delay runs. After delivery, runs skip fetching for one hour.
Adjust COOLDOWN and WINDOW in private_trends.py. No qualifying story means
no message. Public digests have separate history and may overlap.

Telegram must acknowledge delivery before history advances. If the history
push fails after acknowledgement, check the chat and workflow logs before
retrying as duplicates are possible. The current snapshot retains seven days
of IDs. Earlier commits remain in Git. The workflow serializes deliveries.

## Local checks with Python 3.12

    python -m unittest discover -s tests -p test_private_trends.py -v
    python private_trends.py

Local preview uses OpenRouter if configured. No additional packages are required.
