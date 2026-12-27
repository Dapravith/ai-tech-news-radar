import json
import os
from pathlib import Path
import re
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from scripts import push_metrics as exporter
from src.harness import trace

URL = 'https://influx-prod-01.grafana.net/api/v1/push/influx/write'
ROOT = Path(__file__).resolve().parents[1]


class MonitoringTests(unittest.TestCase):
    def test_export_is_numeric_and_dashboard_uses_actual_metrics(self):
        report = dict(seconds=20, exit_code=0, args=['sensitive'], metrics=dict(
            posts=1, feeds_ready=11, feeds_total=12, unexpected='sensitive'),
            model_calls=[dict(model='sensitive', error=None, seconds=5)])
        line = exporter.sample(report, True)
        self.assertNotIn('sensitive', line)
        self.assertIn('feed_percent=91.7', line)
        self.assertIn('posts=1', line)
        self.assertIn('run_ok=0', exporter.sample(report, False))
        dashboard = json.loads((ROOT / 'monitoring/dashboard.json').read_text())
        self.assertEqual({p['type'] for p in dashboard['panels']}, {'timeseries', 'stat', 'gauge'})
        for panel in dashboard['panels']:
            for target in panel['targets']:
                for field in re.findall(r'newsradar_(\w+)', target['expr']):
                    self.assertIn(field + '=', line)

    def test_quiet_scan_and_missing_report_are_distinct(self):
        quiet = exporter.sample(dict(seconds=3, exit_code=0), True)
        self.assertIn('posts=0', quiet)
        self.assertIn('run_ok=1', quiet)
        self.assertNotIn('feed_percent', quiet)
        missing = exporter.sample({}, True)
        self.assertIn('run_ok=0', missing)
        self.assertNotIn('posts=', missing)

    def test_invalid_destination_never_receives_credentials(self):
        with patch.object(exporter, 'build_opener') as opener:
            for url in [URL.replace('https:', 'http:'), URL + '?redirect=1', URL.replace('.net/', '.net.invalid/')]:
                with self.assertRaises(ValueError):
                    exporter.push(url, '123', 'secret', 'sample')
            opener.assert_not_called()
            opener.return_value.open.return_value.__enter__.return_value.status = 204
            exporter.push(URL, '123', 'secret', 'sample')
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.data, b'sample')
            self.assertTrue(request.get_header('Authorization').startswith('Basic '))

    def test_only_scheduled_main_exports_and_outage_is_nonfatal(self):
        with patch.dict(os.environ, GRAFANA_INFLUX_URL=URL, GITHUB_REF='refs/heads/main'), \
                patch.object(exporter, 'push', side_effect=TimeoutError('sensitive')) as send, \
                patch('builtins.print') as output:
            for event in ('push', 'pull_request', 'workflow_dispatch'):
                os.environ['GITHUB_EVENT_NAME'] = event
                exporter.main()
            send.assert_not_called()
            os.environ['GITHUB_EVENT_NAME'] = 'schedule'
            exporter.main()
            send.assert_called_once()
            self.assertNotIn('sensitive', str(output.call_args))

    def test_rss_only_sends_no_delivery_metrics(self):
        report = dict(agent='private_trends', exit_code=0, metrics=dict(feeds_ready=9, feeds_total=12, posts=8))
        with patch.dict(os.environ, GITHUB_REF='refs/heads/main', GRAFANA_INFLUX_URL=URL), \
                patch.object(Path, 'read_text', return_value=json.dumps(report)), \
                patch.object(exporter, 'push') as send:
            for event in ('push', 'workflow_dispatch'):
                os.environ['GITHUB_EVENT_NAME'] = event
                self.assertFalse(exporter.main(rss_only=True))
                self.assertEqual(send.call_args.args[-1], 'newsradar,channel=agenttexh feed_percent=75.0')
            for event in ('pull_request', 'schedule'):
                os.environ['GITHUB_EVENT_NAME'] = event
                exporter.main(rss_only=True)
            os.environ.update(GITHUB_EVENT_NAME='push', GITHUB_REF='refs/heads/feature')
            exporter.main(rss_only=True)
            self.assertEqual(send.call_count, 2)

    def test_rss_only_is_strict_and_redacts_errors(self):
        report = dict(agent='private_trends', exit_code=0, metrics=dict(feeds_ready=1, feeds_total=1))
        denied = HTTPError(URL, 403, 'sensitive', {}, None)
        with patch.dict(os.environ, GITHUB_REF='refs/heads/main', GITHUB_EVENT_NAME='push',
                        GRAFANA_INFLUX_URL=URL, GRAFANA_METRICS_TOKEN='sensitive'), \
                patch.object(Path, 'read_text', return_value=json.dumps(report)) as read, \
                patch.object(exporter, 'push', side_effect=denied) as send, patch('builtins.print') as logs:
            self.assertEqual(exporter.main(rss_only=True), 1)
            self.assertIn('HTTP 403', str(logs.call_args))
            self.assertNotIn('sensitive', str(logs.call_args))
            read.return_value = json.dumps(dict(report, exit_code=1))
            self.assertEqual(exporter.main(rss_only=True), 1)
            send.assert_called_once()

    def test_rss_counts_are_bounded(self):
        for value in (-1, 3, True, '1,posts=9'):
            with self.assertRaises(ValueError):
                exporter.feed_percent(dict(feeds_ready=value, feeds_total=2))

    def test_metrics_are_isolated_by_run(self):
        trace.start()
        trace.count('posts')
        self.assertEqual(trace.stop()['metrics']['posts'], 1)
        trace.start()
        self.assertNotIn('metrics', trace.stop())
