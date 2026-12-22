# Private News Radar for n8n

Import private-news.json into a new inactive workflow. This optional companion
runs independently of the Python scheduler. It needs a running n8n instance
with public HTTPS webhooks. GitHub Actions does not host the Telegram listener.

1. Create a dedicated bot in BotFather and open its private chat. Use a test
   bot if an existing webhook or polling service already handles messages.
2. In n8n Credentials, add the bot token as Telegram API. Select that same
   credential on Private message and Send privately. Keep tokens out of Git.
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

The agent drafts in Khmer using RSS excerpts. Review claims against the linked
sources. The workflow sends to the configured owner only. /post creates a
private draft. There is no public posting node. Malformed model JSON can
stop an execution. Check the selected model supports tools and JSON output
if no reply arrives. An empty scheduled selection sends nothing.
