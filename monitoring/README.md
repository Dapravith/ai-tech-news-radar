# Scheduled news monitoring

## 1. Check live delivery

Open [Private trending agent](https://github.com/Dapravith/ai-tech-news-radar/actions/workflows/private-trends.yml) and select a scheduled run on main. In the deliver job, inspect the publish step after tests. A successful Gemini write/review shows model access. A correction only runs when needed. Count only a channel acknowledgement for @agenttexh with its message ID. A run can succeed with zero eligible stories. For an uncertain send, inspect Telegram before considering another attempt.

## 2. Connect Grafana Cloud

1. In the Cloud Portal open the InfluxDB connection for your metrics stack. Copy the HTTPS write URL ending in `/api/v1/push/influx/write` on the regional `influx-…grafana.net` host and the numeric metrics user ID. If the example ends in `/influx`, append `/write` once.
2. In [Actions variables](https://github.com/Dapravith/ai-tech-news-radar/settings/variables/actions) set `GRAFANA_INFLUX_URL` and `GRAFANA_METRICS_ID`. Store a stack-scoped access policy token with only `metrics:write` in [Actions secrets](https://github.com/Dapravith/ai-tech-news-radar/settings/secrets/actions) as `GRAFANA_METRICS_TOKEN`. Never use your admin password. Remove the URL to disable export.
3. After a scheduled run, check for “Scheduled delivery metrics accepted”. In Explore, select the stack's Prometheus data source and query `last_over_time(newsradar_run_ok{channel="agenttexh"}[24h])`. A value of 1 means the job succeeded through history persistence. Zero indicates failure. Missing samples can indicate a delayed schedule, an exporter problem or a data source outage.
4. Under Dashboards → New → Import, upload [dashboard.json](dashboard.json) and select that same data source. The dashboard uses Cambodia time. The age stat changes at 20 and 45 minutes. The RSS gauge uses 60% and 90% of feeds returning entries. Failed runs turn amber at one and red at three. Look at report age before interpreting an old gauge. Rolling totals count observed samples only.

Grafana visualizes the data. Grafana Cloud Metrics (Mimir) stores the Prometheus time series. Each completed schedule pushes a single sample per field, using the Influx HTTP ingestion endpoint. The only application label is the public channel. No article text, chat IDs, credentials or message links are exported. PromQL uses range windows because GitHub jobs are intermittent. Model errors include parsing errors. Correction counts refer to the extra pass. The duration chart excludes runner queue time.

### Test the connection without publishing

On main, the merge preview for this change sends just the measured feed percentage.
For another check open **Private trending agent → Run workflow** on main and leave
**Send reviewed drafts** unchecked. The preview never receives AI or Telegram keys.
Check **Verify Grafana ingestion with the RSS preview only** for acceptance, then
query `last_over_time(newsradar_feed_percent{channel="agenttexh"}[24h])` in Explore.
Only the RSS gauge should change. Scheduled heartbeat, post counts and failure alerts
use real scheduled runs only. A missing sample is different from zero posts.

If the check fails, verify the regional Influx URL and metrics user ID in the Grafana
Cloud Portal. For HTTP 401/403 check the token's stack, expiration and metrics:write
scope. Do not paste credentials into logs. Scheduled export failures remain warnings.

## 3. Alerting and recovery

After confirming the first sample, import [alerts.yml](alerts.yml) into the Cloud Metrics ruler as a Prometheus rule group, or create equivalent data source-managed rules with the supplied expressions and durations. Select the same Prometheus source. In Alerting, choose the corresponding Alertmanager, configure a private email or Telegram contact point, and route these rules by alert name. Test only with an authorized private destination. Group by alert name and channel. Do not route alerts to the news channel.

- A missing heartbeat for 45 minutes enters Pending. After another 10 minutes it becomes Firing. Check Actions and credentials. Check the Grafana data source health separately because the ruler cannot reliably diagnose its own outage.
- Two or more runs with no success in 30 minutes must persist for five minutes. Review model, Telegram and history errors.
- An ambiguous public send fires immediately. Reconcile the channel and history. Never replay the whole workflow as a diagnostic.

The five-minute schedule is best effort. GitHub may skip triggers. The concurrency group queues pending jobs and serializes writers. Each job loads history after acquiring its slot and enforces freshness and cooldown. A 10-minute publish timeout reserves time in the 15-minute job for state persistence. Only the identical history commit is retried on push failure. This cannot guarantee exactly-once delivery if the process stops between Telegram acceptance and saving history. A failed exporter does not block delivery.

## Scope

Node Exporter is useful on long-lived hosts. These runners are ephemeral. Keep logs in Actions for now. Consider Loki for centralized logs, Tempo for distributed traces, or a read-only PostgreSQL/MySQL source for stored business data if needed. Kafka becomes useful when multiple consumers need independent replay. This single publisher needs none of these additional services.

[Grafana HTTP ingestion](https://grafana.com/blog/how-to-use-http-apis-to-send-metrics-and-logs-to-grafana-cloud/) · [GitHub concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
