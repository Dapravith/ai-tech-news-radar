# Private News Radar for n8n

Import private-news.json into a new inactive workflow. This optional companion
runs independently of the Python scheduler. It needs a running n8n instance
with public HTTPS webhooks. GitHub Actions does not host the Telegram listener.

1. Create a dedicated bot in BotFather and open its private chat. Use a test
   bot if an existing webhook or polling service already handles messages.
2. In n8n Credentials, add the bot token as Telegram API. Select that same
   credential on all Telegram nodes, including Private message, Send privately,
   Review privately, Acknowledge tap, Close review and Publish approved text. Keep tokens out of Git.
3. Open My settings. Replace REPLACE_WITH_PRIVATE_ID with your own positive
   numeric Telegram user ID as text. Leave daily off. Only private messages
   matching both the sender and chat ID continue to the model.
4. Create an OpenRouter credential in n8n. In Select a model choose one
   available tool-capable OpenAI GPT, Anthropic Claude or Google Gemini
   model. The initial model is an example. API costs may apply. Your query
   and public headlines and excerpts go to the selected provider via OpenRouter.
   Do not include confidential information. GitHub secrets are separate.
5. Test via Execute Workflow and message the bot /news. This sends a real
   private reply. Verify an unrelated account gets no answer. Publish only
   when ready, then use /tech, /cambodia, /post or ask a question in Khmer.
   Telegram can register one webhook per bot. Testing may replace production.
6. Optional daily brief at 07:30 Asia/Phnom_Penh. Switch daily on in My
   settings and publish again. Leave off when using GitHub alerts to avoid
   overlap. There is no shared history or cross-run deduplication. Each run
   uses up to 100 recent unique links from the last 24 hours, so topics may
   repeat or be missing. Edit feeds in My settings to change coverage.

## One approval per public post

Publishing the workflow enables the listener. Only the private owner can
request a review with /post. Verify the Khmer text and source links in
the chat. Tap **Approve → @dailynewsagents** within 30 minutes to publish
that exact message. Ignore the button to let the request expire. A new draft
does not cancel an older draft. Ordinary replies and scheduled reports have
no approval button. The channel is fixed in Publish approved text.

The dedicated bot needs permission to post in @dailynewsagents for this
action. Leave that permission off until private testing is complete.
Do not manually run the publish node or pin real callback data.
Approval checks the owner, chat, button, bot message and age. It acknowledges
the callback and edits the private message to close review before posting.
An acknowledgement confirms the tap only. Check the public channel for
delivery. If posting fails, check for duplicates before requesting a new
draft. There is no automatic retry or transactional delivery guarantee.

This policy covers this workflow only. Existing public GitHub Actions
workflows have independent posting rules. Malformed model JSON can stop
an execution. Review the model configuration if no reply arrives.
