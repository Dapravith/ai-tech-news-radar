# Khmer technology alerts and drafts

Scheduled scans automatically publish reviewed technology news up to three hours
old to @agenttexh. No owner approval is required. A private copy with the source,
channel permalink and correction button follows publication. Manual /post drafts
remain private until approved. Top Tech Morning Brief runs once on an eligible
scheduled scan from 07:00 until noon Cambodia time. Delayed or missed runs
and insufficient evidence can leave a day without an edition. The digest
summarizes up to two unseen stories aged over 3 and at most 15 hours.
It excludes labeled warnings. Each headline and lead has a source and date.
The private digest receipt links to all sources. Use Telegram for manual
digest corrections. Single-story editions can use a publisher thumbnail.
Multiple stories use text to avoid a misleading cover. Full alerts stay
within the three-hour window. Text takes priority over photos if too long.

The schedule requests a scan every five minutes. GitHub can delay or skip scans.
Scheduled stories and model-enabled previews need three distinct source passages for the lead, key point
and answered question. The first reviewer gets local source errors on the
writer's draft so it can fix them within the normal review request. Every
approved result is checked again. If all approved drafts fail, the editor
gets the specific validation error for each story and one correction pass per batch, followed by the configured verifier and
the same local checks. This can cost one extra review and, if enabled, one
extra verification per batch. Rejected stories stay out. No Telegram send
is retried by this correction step. Previews cannot publish or record delivery.

For live confirmation, check the scheduled deliver job's production publish step.
A valid Telegram response produces one `Channel post confirmed` line with the
channel and public message permalink. Ignore test output and preview logs.

The editor can mark good news and warnings with a supporting passage.
HIGH requires explicit high severity security evidence and sourced impact.
CRITICAL requires active exploitation and an urgent update instruction.
These editorial labels cannot diagnose the reader's device.

To stop automatic publication disable Private trending agent
in GitHub Actions. Leave Private Telegram commands enabled for corrections.

The editor checks publication dates, feed domains and the existing Google News
publisher allowlist. Google News is an index. Only the reported publisher is
credited. Indexed headlines get no extra prose. RSS publication dates are shown
in Cambodia time and may differ from product launch dates. Ranking uses recency,
headline significance, publisher and local relevance. No social engagement
counts are available. Up to two stories pass through writing and a separate
Khmer and evidence review with a configurable provider. Each pass costs tokens.
For public stories and approval drafts, the bot selects direct HTTPS publisher URLs.
It includes up to 3,600 characters from the RSS entry or accessible paragraphs
inside the article. The model receives public evidence, never bot credentials.
Full stories require a lead, at least one key point and a direct answer with distinct evidence. Translation can still contain mistakes. Index-only
headlines may appear on /news but cannot be approved. Open the article and
check attribution, dates, numbers and photos before approving.

## Direct providers

Keep `RADAR_BOT_TOKEN` and a positive private `TELEGRAM_CHAT_ID`. In Settings → Secrets and variables → Actions,
add the secret for each selected provider. Never put keys in variables or command arguments.

| Provider value | Secret | Optional model variable | Default |
| --- | --- | --- | --- |
| `gemini` | `GEMINI_API_KEY` | `GEMINI_MODEL` | `gemini-3.6-flash` |
| `claude-code` | `ANTHROPIC_API_KEY` | `CLAUDE_CODE_MODEL` | `sonnet` |
| `codex` | `CODEX_API_KEY` (OpenAI API key) | `CODEX_MODEL` | CLI default |
| `openrouter` | `OPENROUTER_API_KEY` | `RADAR_MODEL` and role overrides | existing presets |

GitHub Actions uses `RADAR_PROVIDER=gemini` by default for the trending editor and Telegram commands.
Set `RADAR_REVIEW_PROVIDER` to change the reviewer. It inherits the writer by default.
Set `RADAR_VERIFY_PROVIDER` to add a separate yes/no check. A preexisting `RADAR_VERIFY_MODEL`
also enables verification and uses the primary provider unless a verifier provider is selected.
The legacy `RADAR_*_MODEL` IDs apply only to OpenRouter. Clear unused role settings before switching.

For Gemini alone add only the Google key and leave role variables blank. For all three set
`RADAR_PROVIDER=gemini`, `RADAR_REVIEW_PROVIDER=claude-code` and `RADAR_VERIFY_PROVIDER=codex`.
This shares the supplied evidence, editorial lessons and relevant drafts with each selected service.
Each can incur usage charges. Errors stop publication without provider fallback.
The workflows install selected CLIs from pinned npm packages. They run in temporary directories
with only their own API credential. Browser subscriptions are not used.

The no-send Actions preview retrieves RSS without credentials. Run
`python -m unittest discover -s tests -p test_direct.py -v` for the offline end-to-end checks.
For actual delivery check the scheduled publish step for the channel acknowledgement.

Review failure stops delivery. See [model options](../README.md#choose-ai-models).
Source labels, dates and final hashtags come from code. Article URLs are private.
On main, changes to src/agent/private_trends.py or src/agent/scheduled_reviews.py trigger a no-send
preview unless the deployment commit includes [verify-private]. That marker
executes the scheduled private delivery path once, honoring history and cooldown.
Push, PR and manual no-send previews count RSS candidates without model credentials. Use the send
option on main for a real private run. Keep history branch writes enabled.

The schedule requests scans every five minutes starting at minute 02.
GitHub can delay or drop runs. Draft batches are at least five minutes apart.
A new shortlist is evaluated immediately on a scan. An unchanged rejected
shortlist is cached for an hour by a hash. More frequent checks can increase
provider usage. After a delivery a listener runs for about 150 seconds,
serialized with the existing polling job. Manual previews have no automatic publication.
Adjust COOLDOWN and WINDOW in src/agent/private_trends.py. No qualifying story means
no message. Public digests have separate history and may overlap.

Confirmed sends and uncertain network outcomes are recorded to avoid blind retries. If the history
push fails after acknowledgement, check the chat and workflow logs before
retrying as duplicates are possible. The current snapshot retains seven days
of IDs. Earlier commits remain in Git. The workflow serializes deliveries.

## OpenRouter HTTP 402

The affected batch stops immediately. The agent keeps the configured models,
does not retry a 402 or switch providers, and never publishes unchecked copy.
Check [account credits](https://openrouter.ai/settings/credits) and the
[configured key’s spending limit](https://openrouter.ai/settings/keys).
After credit is available, the next scheduled run can review fresh stories.
A successful RSS preview does not confirm model access or Telegram delivery.

## Local checks with Python 3.12

    python -m unittest discover -s tests -p test_private_trends.py -v
    python -m src.agent.private_trends

Local runs retain the OpenRouter default. Export RADAR_PROVIDER explicitly to test a direct provider. Install the selected CLI on PATH for local CLI runs.

## Scheduled publication

Only scheduled events pass --publish to src/agent/scheduled_reviews.py. A manual dispatch
with send enabled or a marked verification deployment still sends private
drafts. Each public item requires affirmative review, a matching article and
a supported Khmer lead. Optional points and impact require supporting spans.
These checks cannot guarantee correct translation, image suitability or reuse
rights. Review the private receipt and correct any errors promptly. Feed
images or approved publisher poster URLs are used when available. A rejected
photo or oversized caption falls back to a text post. A missing receipt
after publication fails the job without replaying the channel send.
