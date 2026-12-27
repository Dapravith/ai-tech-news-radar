"""Export one aggregate sample after a scheduled publish attempt."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPORT = Path("out/runs/scheduled_reviews.json")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def feed_percent(metrics):
    ready, total = metrics["feeds_ready"], metrics["feeds_total"]
    if type(ready) is not int or type(total) is not int or not 0 <= ready <= total or total == 0:
        raise ValueError("Invalid RSS counts")
    return round(100 * ready / total, 1)


def sample(report, success):
    metrics = report.get("metrics", {})
    calls = report.get("model_calls", [])
    fields = {
        "heartbeat_seconds": int(time.time()),
        "run_ok": int(success and report.get("exit_code") == 0),
        "model_calls": len(calls),
        "model_errors": sum(bool(call.get("error")) for call in calls),
        "model_seconds": round(sum(call["seconds"] for call in calls), 3),
    }
    if report:
        fields["run_seconds"] = report["seconds"]
        for key in ("posts", "uncertain", "corrections", "corrected"):
            fields[key] = metrics.get(key, 0)
        if metrics.get("feeds_total"):
            fields["feed_percent"] = feed_percent(metrics)
    if not all(type(v) in (int, float) and 0 <= v < float("inf") for v in fields.values()):
        raise ValueError("Invalid metric")
    return "newsradar,channel=agenttexh " + ",".join(f"{k}={v}" for k, v in fields.items())


def push(url, user, token, line):
    url = url.strip().rstrip("/")
    if url.endswith("/api/v1/push/influx"):
        url += "/write"
    if not re.fullmatch(r"https://influx-[a-z0-9-]+\.grafana\.net/api/v1/push/influx/write", url):
        raise ValueError("Expected Grafana Cloud Influx write endpoint")
    if not user.isdecimal() or not token:
        raise ValueError("Missing metrics credentials")
    auth = base64.b64encode(f"{user}:{token}".encode()).decode()
    request = Request(url, data=line.encode(), headers={"Authorization": "Basic " + auth,
                                                        "Content-Type": "text/plain"})
    with build_opener(NoRedirect).open(request, timeout=8) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError("Metrics rejected")


def main(rss_only=False):
    events = ("push", "workflow_dispatch") if rss_only else ("schedule",)
    if os.getenv("GITHUB_EVENT_NAME") not in events or os.getenv("GITHUB_REF") != "refs/heads/main":
        return
    url = os.getenv("GRAFANA_INFLUX_URL", "").strip()
    if not url:
        print("::warning::Grafana export disabled. Set GRAFANA_INFLUX_URL in Actions variables.")
        return int(rss_only)
    try:
        if rss_only:
            report = json.loads(REPORT.with_name("private_trends.json").read_text())
            if report["agent"] != "private_trends" or report["exit_code"] != 0:
                raise ValueError("No successful preview")
            percent = feed_percent(report["metrics"])
            line = f"newsradar,channel=agenttexh feed_percent={percent}"
        else:
            report = json.loads(REPORT.read_text()) if REPORT.exists() else {}
            line = sample(report, os.getenv("DELIVERY_STATUS") == "success")
        push(url, os.getenv("GRAFANA_METRICS_ID", "").strip(),
             os.getenv("GRAFANA_METRICS_TOKEN", "").strip(), line)
    except Exception as exc:
        reason = type(exc).__name__
        if isinstance(exc, HTTPError):
            reason = f"HTTP {exc.code}"
            exc.close()
        level = "error" if rss_only else "warning"
        print(f"::{level}::Grafana export failed ({reason}). Check the Influx write URL, "
              "metrics user ID and metrics:write token for this stack.")
        return int(rss_only)
    print("RSS preview metric accepted" if rss_only else "Scheduled delivery metrics accepted")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rss-only", action="store_true")
    raise SystemExit(main(parser.parse_args().rss_only))
