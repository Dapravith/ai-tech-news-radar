"""Export one aggregate sample after a scheduled publish attempt."""
import base64
import json
import os
from pathlib import Path
import re
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPORT = Path("out/runs/scheduled_reviews.json")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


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
            fields["feed_percent"] = round(100 * metrics["feeds_ready"] / metrics["feeds_total"], 1)
    if not all(type(v) in (int, float) and 0 <= v < float("inf") for v in fields.values()):
        raise ValueError("Invalid metric")
    return "newsradar,channel=agenttexh " + ",".join(f"{k}={v}" for k, v in fields.items())


def push(url, user, token, line):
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


def main():
    if os.getenv("GITHUB_EVENT_NAME") != "schedule" or os.getenv("GITHUB_REF") != "refs/heads/main":
        return
    url = os.getenv("GRAFANA_INFLUX_URL", "")
    if not url:
        print("Grafana export disabled")
        return
    try:
        report = json.loads(REPORT.read_text()) if REPORT.exists() else {}
        line = sample(report, os.getenv("DELIVERY_STATUS") == "success")
        push(url, os.getenv("GRAFANA_METRICS_ID", ""), os.getenv("GRAFANA_METRICS_TOKEN", ""), line)
    except Exception as exc:
        print(f"::warning::Grafana export failed ({type(exc).__name__}). Check endpoint and metrics:write access.")
        return
    print("Scheduled delivery metrics accepted")


if __name__ == "__main__":
    main()
