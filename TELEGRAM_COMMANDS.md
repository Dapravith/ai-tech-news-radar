# Private Telegram commands on GitHub Actions

Use a dedicated bot, with no webhook or other poller. The Mac manual test
can stay installed. Leave the n8n Telegram Trigger inactive.

1. Send /start in a private chat with the dedicated bot.
2. In Settings → Secrets and variables → Actions set RADAR_BOT_TOKEN and
   TELEGRAM_CHAT_ID (positive numeric owner ID). Leave TELEGRAM_BOT_TOKEN
   unchanged for legacy reports. Set OPENROUTER_API_KEY for Khmer writing and review.
   The optional RADAR_MODEL variable defaults to openai/gpt-4.1-mini.
   Public titles and short feed excerpts go to OpenRouter. Charges may apply.
   Missing keys or review failures suppress news. See PRIVATE_TRENDS.md.
3. Give the dedicated bot Post Messages in @agenttexh for publishing.
   Run Actions → Private Telegram commands → Run workflow on main once
   after setup to register the private menu and check channel access.
   This also processes pending commands. No sample channel post is sent.
4. Send /status, /news or /tech (combined), or /cambodia (local tech only). Polls are scheduled every five
   minutes, but GitHub can delay or drop them. Private commands expire after six hours.
   Manual draft approval expires 30 minutes after the draft was created.
   If a command is delayed, run the workflow manually on main to poll now.
   If a draft is close to expiry, request another. Telegram's callback
   spinner can time out while the poll is pending. Check for the bot's receipt.
5. /post, /post tech or /post cambodia creates one private draft. Check
   the facts in the named publication before tapping Approve. Ignore to let it expire.
   A tap authorizes only the displayed text, which is sent unchanged to
   @agenttexh after the bot closes the approval. A changed message,
   invalid sender, wrong chat, missing posting permission or expired draft
   cannot publish. Check the channel if a receipt is missing before retrying.

A job listens for about 150 seconds and stays available for at least 100
seconds after creating a draft, within the eight-minute job timeout. Each
update is acknowledged separately before processing. A crash or timeout can lose commands. Resubmit missed requests
after checking delivery. No credentials or messages are persisted to Git
by the listener. The separate Private trending agent requests scans every five minutes
using RADAR_BOT_TOKEN and starts a listener after delivery. Existing public
reports stay on their original schedules. To stop polling disable Private
Telegram commands under Actions. Disable Private trending agent separately
to stop automatic publishing.

Scheduled stories publish to @agenttexh automatically after AI review. Request a fresh /post after
the channel change. Buttons signed for @dailynewsagents cannot authorize
a post to the new destination. Legacy public reports remain separate.

## Photo drafts

/post prefers a reviewed story with an image in its own publisher RSS entry.
The owner sees the picture with the Khmer caption before approval. The approved
post reuses Telegram's stored photo and exact caption. No public text fallback
is sent when publishing a photo fails. Check accuracy, credit and permission
to reuse the image before approving. A feed image can be illustrative.

If a photo is missing or rejected, reply to the text draft with a photo you own
or have permission to use. The original button closes. Approve only the new
preview. Send the photo as an image, not as a file. A caption exceeding
Telegram's limit stays text-only. Private alerts and news replies are delivered
one story per message to keep photos paired with the right caption.

## Optional manual drafts

Use /post for a fresh Khmer brief. Open អានអត្ថបទដើម in the private draft to
read the publisher's article. Compare it with the headline, summary, optional
key facts and photo. Only press អនុម័ត if the preview is correct. The source
button is private. The public post retains the source name, publication date
and hashtag footer. An old draft without a source button must be regenerated.

## Correct a published story

The private receipt includes the source, post link and a Khmer recheck button.
Press it to request a fresh source comparison, or reply to that message with
/edit followed by your instructions. Example: /edit Clarify who reported the outage.
Up to 500 characters of the correction note go to the model. Do not include
secrets. The bot rechecks the same article and edits the original post directly
if the revised copy passes review. It leaves photos and message IDs unchanged.
It needs the article to remain in the feed within the 36-hour review window.
If the source disappears, no supported change is found or the revised caption
is too long, the message stays unchanged. Use the newest receipt for later edits.
