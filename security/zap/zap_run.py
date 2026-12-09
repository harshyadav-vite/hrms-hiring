"""U32 C2: drive OWASP ZAP (daemon, 127.0.0.1:8090) through its JSON API.

Modes
  baseline  passive spider of the SPA origin, then passive scan of everything found (ZAP baseline style).
  api       OpenAPI import of the dev schema, authenticated active scan with a staff bearer token
            (ZAP replacer rule; the token is read from HRMS_U32_TOKEN and never written to disk),
            then an unauthenticated pass over the public API prefix.

Only localhost targets are accepted. Output: security/reports/zap-<mode>.json (summary + alerts).
The script refuses to write a report that contains the token value.

Usage (run with the system or venv python, stdlib only):
  python -I security/zap/zap_run.py baseline --target http://localhost:5232
  python -I security/zap/zap_run.py api --target http://localhost:8132 --api-prefix /api/v1
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ZAP = "http://127.0.0.1:8090"
ALLOWED_HOSTS = {"localhost", "127.0.0.1"}
REPO = Path(__file__).resolve().parents[2]
REPORTS = REPO / "security" / "reports"
RULE_NAME = "u32-staff-auth"


def check_local(url: str) -> str:
    host = urllib.parse.urlparse(url).hostname or ""
    if host not in ALLOWED_HOSTS:
        raise SystemExit(f"refusing non-localhost target: {host}")
    return url


def zap(path: str, **params) -> dict:
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    url = f"{ZAP}{path}" + (f"?{query}" if query else "")
    with urllib.request.urlopen(url, timeout=900) as resp:  # noqa: S310 (localhost ZAP API only)
        return json.loads(resp.read().decode("utf-8"))


def wait_spider(scan_id: str) -> None:
    while int(zap("/JSON/spider/view/status/", scanId=scan_id)["status"]) < 100:
        time.sleep(5)


def wait_ascan(scan_id: str) -> None:
    while int(zap("/JSON/ascan/view/status/", scanId=scan_id)["status"]) < 100:
        time.sleep(10)


def wait_pscan() -> None:
    while int(zap("/JSON/pscan/view/recordsToScan/")["recordsToScan"]) > 0:
        time.sleep(3)


def alerts(base_url: str) -> list[dict]:
    out = zap("/JSON/core/view/alerts/", baseurl=base_url, start=0, count=5000)
    return out.get("alerts", [])


def summarize(items: list[dict]) -> dict:
    counts = {"High": 0, "Medium": 0, "Low": 0, "Informational": 0}
    for a in items:
        risk = a.get("risk", "Informational")
        counts[risk] = counts.get(risk, 0) + 1
    return counts


def slim(items: list[dict]) -> list[dict]:
    keep = ("pluginId", "alert", "risk", "confidence", "url", "param", "cweid", "wascid", "solution", "reference")
    return [{k: a.get(k) for k in keep} for a in items]


def write_report(name: str, body: dict, secret: str | None) -> Path:
    text = json.dumps(body, indent=2, ensure_ascii=False)
    if secret and secret in text:
        raise SystemExit("report contains the token; not written")
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / name
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return path


def baseline(target: str) -> None:
    check_local(target)
    zap("/JSON/core/action/accessUrl/", url=target, followRedirects="true")
    sp = zap("/JSON/spider/action/scan/", url=target, maxChildren=50, recurse="true")
    wait_spider(sp["scan"])
    wait_pscan()
    items = alerts(target)
    path = write_report("zap-baseline.json", {
        "mode": "baseline", "target": target, "tool": "OWASP ZAP 2.17.1 (passive spider)",
        "summary": summarize(items), "alerts": slim(items),
    }, None)
    print(f"baseline written: {path} {summarize(items)}")


def api(target: str, api_prefix: str, schema_url: str, token: str | None) -> None:
    check_local(target)
    check_local(schema_url)
    host_override = urllib.parse.urlparse(target).netloc
    if token:
        try:  # a rule left by an earlier failed run would make addRule return already_exists
            zap("/JSON/replacer/action/removeRule/", description=RULE_NAME)
        except urllib.error.HTTPError:
            pass
        zap("/JSON/replacer/action/addRule/", description=RULE_NAME, enabled="true", matchType="REQ_HEADER",
            matchRegex="false", matchString="Authorization", replacement=f"Bearer {token}", initiators="")
    # ZAP's OpenAPI importer needs a servers entry; the dev schema has none. Import a copy with one added.
    with urllib.request.urlopen(schema_url, timeout=120) as resp:  # noqa: S310 (localhost only)
        spec = resp.read().decode("utf-8")
    if "\nservers:" not in spec:
        spec = spec.replace("openapi: 3.0.3", f"openapi: 3.0.3\nservers:\n  - url: {target}", 1)
    copy = Path(tempfile.gettempdir()) / "u32-schema-servers.yml"
    copy.write_text(spec, encoding="utf-8", newline="\n")
    imp = zap("/JSON/openapi/action/importFile/", file=str(copy), hostOverride=host_override)
    print(f"openapi import: {len(imp.get('importFile', []))} new urls (0 when the urls were already in the site tree)")
    auth_base = f"{target}{api_prefix}/"
    sc = zap("/JSON/ascan/action/scan/", url=auth_base, recurse="true", inScopeOnly="false", scanPolicyName="",
             method="", postData="", contextId="")
    wait_ascan(sc["scan"])
    auth_items = alerts(target)
    if token:
        zap("/JSON/replacer/action/removeRule/", description=RULE_NAME)
    # Unauthenticated pass: public prefix only, no replacer rule.
    public_base = f"{target}{api_prefix}/public/"
    sp = zap("/JSON/spider/action/scan/", url=public_base, maxChildren=50, recurse="true")
    wait_spider(sp["scan"])
    sc2 = zap("/JSON/ascan/action/scan/", url=public_base, recurse="true", inScopeOnly="false", scanPolicyName="",
              method="", postData="", contextId="")
    wait_ascan(sc2["scan"])
    wait_pscan()
    all_items = alerts(target)
    path = write_report("zap-api.json", {
        "mode": "api", "target": target, "schema": schema_url, "authenticatedPass": True,
        "unauthenticatedPass": f"{api_prefix}/public/",
        "tool": "OWASP ZAP 2.17.1 (OpenAPI import, active scan)",
        "summary": summarize(all_items), "authenticatedSummary": summarize(auth_items),
        "alerts": slim(all_items),
    }, token)
    print(f"api written: {path} {summarize(all_items)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["baseline", "api", "shutdown"])
    ap.add_argument("--target", default="")
    ap.add_argument("--api-prefix", default="/api/v1")
    ap.add_argument("--schema", default="")
    args = ap.parse_args()
    if args.mode == "shutdown":
        zap("/JSON/core/action/shutdown/")
        print("shutdown requested")
        return
    if args.mode == "baseline":
        baseline(args.target)
        return
    token = os.environ.get("HRMS_U32_TOKEN") or None
    api(args.target, args.api_prefix, args.schema or f"{args.target}/api/schema", token)


if __name__ == "__main__":
    sys.exit(main())
