#!/usr/bin/env python3
"""
Autonomous Web3 Bounty Hunter & CNCF Issue Radar
Scans GitHub for high-probability, actionable cash bounties and CNCF mentorship issues.
Includes multi-channel alerting for Discord and Telegram.
"""

import os
import sys
import json
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
MONGODB_URI = os.getenv("MONGODB_URI")
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

def fetch_github_api(url):
    req = urllib.request.Request(url)
    req.add_header("Accept", "application/vnd.github.v3+json")
    req.add_header("User-Agent", "BountyRadar-Sentinel/1.0")
    if GITHUB_TOKEN:
        req.add_header("Authorization", f"Bearer {GITHUB_TOKEN}")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"Error querying {url}: {e}", file=sys.stderr)
        return None

EXCLUDED_REPOS = {
    "zhangjiayang6835-cyber/bounty-plaza",
    "Ikalus1988/MisakaNet",
    "limitlessprojects/Go-Hybrid",
    "Scottcjn/rustchain-bounties",
    "tadanobutubutu/screeps",
    "claude-builders-bounty/claude-builders-bounty",
    "Daisuke134/anicca",
    "alfrexo95/bounty-bot",
    "relayhop/sn-monetization-runtime",
    "PhanKhoa95/oss-bot-trap-benchmark",
    "jarvismorphe/jarvis-patches",
    "fitzss/valun-open",
    "incidere/solana-agent-bounties",
    "siccfo/sic-escrow",
    "lefttosolve2/open-math-agents",
    "dbourdeau/cyphersolver",
    "xpex-systems-ai/GXEON-Wallet-Command-Center",
    "tradermarketcap/tradermarketcap-open",
    "freedom-winds/BountyScout",
    "HCTDIP/corps-jobs",
}


def search_issues(query, limit=10, sort="created"):
    time.sleep(1.5)
    encoded = urllib.parse.quote(query)
    url = f"https://api.github.com/search/issues?q={encoded}&sort={sort}&order=desc&per_page={limit}"
    data = fetch_github_api(url)
    if data and "items" in data:
        return data["items"]
    return []


def count_open_prs(repo, issue_number):
    """Count open PRs referencing this issue via the REST timeline API (avoids Search API rate limits)."""
    url = f"https://api.github.com/repos/{repo}/issues/{issue_number}/timeline?per_page=50"
    data = fetch_github_api(url)
    if not isinstance(data, list):
        return -1
    open_prs = set()
    for ev in data:
        if ev.get("event") == "cross-referenced":
            issue = ev.get("source", {}).get("issue", {})
            if issue.get("pull_request") and issue.get("state") == "open":
                open_prs.add(issue.get("number"))
    return len(open_prs)

def send_discord_alert(bounties):
    if not DISCORD_WEBHOOK_URL or not bounties:
        return
    embeds = []
    for b in bounties[:5]:
        embeds.append({
            "title": f"💰 Bounty Alert: {b['title'][:80]}",
            "url": b["html_url"],
            "description": f"**Repo:** `{b['repo']}`\n**Category:** {b['category']}\n**Updated:** {b['updated_at']}",
            "color": 3066993
        })
    payload = json.dumps({"content": "🚨 **New Bounty Opportunities Detected!**", "embeds": embeds}).encode("utf-8")
    req = urllib.request.Request(DISCORD_WEBHOOK_URL, data=payload, headers={"Content-Type": "application/json", "User-Agent": "BountyRadar/1.0"})
    try:
        urllib.request.urlopen(req, timeout=10)
        print("Successfully dispatched Discord alert.")
    except Exception as e:
        print(f"Discord webhook error: {e}", file=sys.stderr)

def persist_to_mongodb(web3_results, cncf_results):
    if not MONGODB_URI:
        print("MONGODB_URI not set, skipping MongoDB persistence.")
        return
    try:
        import pymongo
        client = pymongo.MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
        db = client.bounty_radar
        
        # Ensure unique index on html_url
        db.bounties.create_index("html_url", unique=True)
        
        now = datetime.now(timezone.utc)
        upserted_count = 0
        
        all_items = []
        for item in web3_results:
            all_items.append({**item, "type": "web3_bounty", "updated_at_utc": now})
        for item in cncf_results:
            all_items.append({**item, "type": "cncf", "updated_at_utc": now})
            
        for item in all_items:
            db.bounties.update_one(
                {"html_url": item["html_url"]},
                {"$set": item, "$setOnInsert": {"discovered_at": now}},
                upsert=True
            )
            upserted_count += 1
            
        db.scan_history.insert_one({
            "timestamp": now,
            "web3_count": len(web3_results),
            "cncf_count": len(cncf_results),
            "status": "success"
        })
        print(f"MongoDB Atlas: Successfully synchronized {upserted_count} opportunities into 'bounty_radar.bounties'.")
    except Exception as e:
        print(f"MongoDB Atlas sync error (non-fatal): {e}", file=sys.stderr)

def main():
    print("Starting Bounty & CNCF Radar Scan...")
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # 1. High-Signal Unassigned Cash Bounties (Low Competition)
    web3_queries = [
        ('label:bounty is:open is:issue no:assignee "$"', "Unassigned USD Bounties"),
        ('label:bounty is:open is:issue no:assignee "USDC" OR "USD"', "Unassigned USDC/USD Bounties"),
        ('"algora-pbc" is:open is:issue no:assignee', "Algora Stripe Bounties"),
        ('repo:Fractal-Neurons/pacta is:open is:issue no:assignee', "Pacta Verification Bounties"),
        ('org:safetrustcr is:open is:issue no:assignee', "SafeTrust Protocols"),
    ]

    # 2. CNCF & Linux Foundation High-Impact Issues (Unassigned)
    cncf_queries = [
        ('org:open-telemetry is:open is:issue no:assignee label:"good first issue"', "OpenTelemetry (CNCF Graduated)"),
        ('org:kubernetes-sigs is:open is:issue no:assignee label:"good first issue"', "Kubernetes SIGs (LFX Mentorship)"),
        ('org:jaegertracing is:open is:issue no:assignee label:"good first issue"', "Jaeger Tracing (CNCF Graduated)"),
        ('org:kyverno is:open is:issue no:assignee label:"good first issue"', "Kyverno Policy Engine (CNCF Graduated)"),
    ]

    web3_results = []
    seen_urls = set()
    for q, label in web3_queries:
        items = search_issues(q, limit=10, sort="created")
        for item in items:
            url = item.get("html_url", "")
            if not url or url in seen_urls:
                continue
            repo = item.get("repository_url", "").replace("https://api.github.com/repos/", "")
            if repo in EXCLUDED_REPOS or "BountyScout" in repo:
                continue
            if item.get("assignees"):
                continue
            comments = item.get("comments", 0)
            if comments > 15:
                continue
            issue_number = item.get("number")
            open_prs = count_open_prs(repo, issue_number) if issue_number else -1
            if open_prs > 1:
                continue
            seen_urls.add(url)
            web3_results.append({
                "category": label,
                "title": item.get("title", ""),
                "html_url": url,
                "repo": repo,
                "comments": comments,
                "open_prs": open_prs,
                "updated_at": item.get("updated_at", "")[:10]
            })

    cncf_results = []
    for q, label in cncf_queries:
        items = search_issues(q, limit=5, sort="updated")
        for item in items:
            cncf_results.append({
                "category": label,
                "title": item.get("title", ""),
                "html_url": item.get("html_url", ""),
                "repo": item.get("repository_url", "").replace("https://api.github.com/repos/", ""),
                "comments": item.get("comments", 0),
                "updated_at": item.get("updated_at", "")[:10]
            })

    # Deduplicate by url
    def dedup(lst):
        seen = set()
        out = []
        for x in lst:
            if x["html_url"] not in seen:
                seen.add(x["html_url"])
                out.append(x)
        return out

    web3_results = dedup(web3_results)
    cncf_results = dedup(cncf_results)

    # Optional multi-channel alerts
    send_discord_alert(web3_results)

    # Persist to MongoDB Atlas cloud database
    persist_to_mongodb(web3_results, cncf_results)

    # Generate Markdown Report
    report_content = f"""# 📡 Live Bounty & Mentorship Radar Report

> **Last Updated:** `{timestamp}`  
> **Autonomous Engine:** GitHub Actions 24/7 Cloud Sentinel (Smart Filter: Unassigned & `open_prs <= 1`)

---

## 💰 Active Low-Competition Cash Bounties (Unassigned, ≤1 Open PR)

| Project / Repo | Issue Title | Open PRs | Comments | Updated | Action |
|---|---|:---:|:---:|:---:|---|
"""

    if not web3_results:
        report_content += "| No low-competition unassigned bounties detected in this cycle | - | - | - | - | Check again next cycle |\n"
    else:
        for b in web3_results[:15]:
            pr_str = str(b["open_prs"]) if b["open_prs"] >= 0 else "?"
            report_content += f"| `{b['repo']}` | [{b['title'][:55]}...]({b['html_url']}) | {pr_str} | {b['comments']} | {b['updated_at']} | [Inspect Issue]({b['html_url']}) |\n"

    report_content += """
---

## 🏛️ Top CNCF & Linux Foundation Openings (LFX Mentorship Targets)

| Project | Issue Title | Comments | Updated | Action |
|---|---|:---:|:---:|---|
"""

    if not cncf_results:
        report_content += "| No fresh good-first-issues detected in this cycle | - | - | - | Check again next cycle |\n"
    else:
        for c in cncf_results[:12]:
            report_content += f"| `{c['repo']}` | [{c['title'][:55]}...]({c['html_url']}) | {c['comments']} | {c['updated_at']} | [View Issue]({c['html_url']}) |\n"

    report_content += """
---
*Automated by [givemehat/bounty-radar](https://github.com/givemehat/bounty-radar) powered by GitHub Actions.*
"""

    os.makedirs("reports", exist_ok=True)
    with open("reports/LATEST_BOUNTIES.md", "w", encoding="utf-8") as f:
        f.write(report_content)

    print(f"Successfully generated report with {len(web3_results)} bounties and {len(cncf_results)} CNCF issues.")

if __name__ == "__main__":
    main()
