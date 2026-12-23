# Khmer technology alerts and drafts

One editor covers Cambodia and international technology. The scheduled window
is three hours, with a 12-hour catch-up window after a delivery gap of at least three hours when no fresh candidates exist. Commands and previews use 24 hours. /news and /tech cover both
regions. /cambodia filters for local technology. /post and /post cambodia
are optional. The bot sends private review drafts automatically.
If there are no fresh candidates before the first source-linked delivery
of the Cambodia calendar day, the agent checks unseen articles from the
last 24 hours. It still requires a publisher link, sufficient evidence
and a successful review. A manual request does not reset this daily check.

The editor checks publication dates, feed domains and the existing Google News
publisher allowlist. Google News is an index. Only the reported publisher is
credited. Indexed headlines get no extra prose. RSS publication dates are shown
in Cambodia time and may differ from product launch dates. Ranking uses recency,
headline significance, publisher and local relevance. No social engagement
counts are available. Up to two stories pass through writing and a separate
Khmer and evidence review with the same OpenRouter model. Each pass costs tokens.
For approval drafts only, the bot selects direct HTTPS publisher URLs.
It includes up to 2,400 characters from the RSS entry or accessible paragraphs
inside the article. The model receives public evidence, never bot credentials.
A lead and each optional point require a matching source span. This checks
the presence of evidence, not the accuracy of the translation. Index-only
headlines may appear on /news but cannot be approved. Open the article and
check attribution, dates, numbers and photos before approving.

Use RADAR_BOT_TOKEN, a positive TELEGRAM_CHAT_ID and OPENROUTER_API_KEY.
RADAR_MODEL defaults to openai/gpt-4.1-mini. Review failure stops delivery.
Source labels, dates and final hashtags come from code. No article URLs appear.
On main, changes to private_trends.py or scheduled_reviews.py trigger a no-send
preview unless the deployment commit includes [verify-private]. That marker
executes the scheduled private delivery path once, honoring history and cooldown.
PR and manual no-send previews count candidates without secrets. Use the send
option on main for a real private run. Keep history branch writes enabled.

The schedule requests scans every five minutes starting at minute 02.
GitHub can delay or drop runs. Draft batches are at least five minutes apart.
A new shortlist is evaluated immediately on a scan. An unchanged rejected
shortlist is cached for an hour by a hash. More frequent checks can increase
OpenRouter usage. After a delivery a listener runs for about 150 seconds,
serialized with the existing polling job. No publication occurs without approval.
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

## Scheduled review

The scheduled job runs scheduled_reviews.py using the dedicated bot only.
Each eligible story gets a separate private preview with a 30-minute approval
button for @agenttexh. No /post command is needed. Review the source and
photo before approving. An ignored draft expires without publishing. The
command listener handles approvals and may be delayed by GitHub Actions.
Conflicting model verdicts block delivery. If a later draft fails, earlier
successful drafts are still recorded. The plain local --send option sends
a private alert only and does not start the scheduled approval workflow.
