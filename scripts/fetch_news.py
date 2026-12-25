#!/usr/bin/env python3
"""Collects new AI announcements from the publishers' own feeds into news.json. No AI writes anything here."""
import datetime as dt, email.utils, html, json, os, re, sys, urllib.request
import xml.etree.ElementTree as ET

FEEDS = [
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
    ("OpenAI", "https://openai.com/news/rss.xml"),
    ("Hugging Face", "https://huggingface.co/blog/feed.xml"),
    ("AWS", "https://aws.amazon.com/blogs/machine-learning/feed/"),
]
WEEKS, PER_SOURCE_PER_WEEK, SUMMARY_CHARS = 8, 5, 300


def text(value):
    """Feed text as plain words: no tags, no doubled spaces."""
    value = re.sub(r"<(script|style)\b.*?</\1>", " ", html.unescape(value or ""), flags=re.S | re.I)
    value = re.sub(r"<[^>]*>", " ", value)
    return " ".join(html.unescape(value).split())


def short(value):
    """The publisher's opening sentences, cut to a short excerpt."""
    value = text(value)
    if len(value) <= SUMMARY_CHARS:
        return value
    cut = value[:SUMMARY_CHARS]
    end = max(cut.rfind(mark) for mark in (". ", "! ", "? "))
    return cut[: end + 1] if end > 80 else cut.rsplit(" ", 1)[0] + "…"


def when(value):
    value = (value or "").strip()
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    try:
        return email.utils.parsedate_to_datetime(value).date()
    except (TypeError, ValueError):
        return None


def parse(source, body):
    """Reads an RSS or Atom feed."""
    items = []
    for node in ET.fromstring(body).iter():
        if node.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        fields, link = {}, ""
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            if name == "link":
                if child.get("rel", "alternate") == "alternate":
                    link = link or (child.get("href") or child.text or "").strip()
            else:
                fields.setdefault(name, "".join(child.itertext()))
        date = when(fields.get("pubDate") or fields.get("published") or fields.get("updated") or fields.get("date"))
        title = text(fields.get("title"))
        if title and date and link.startswith("https://"):
            summary = short(fields.get("description") or fields.get("summary"))
            items.append({"source": source, "date": date.isoformat(), "title": title, "url": link, "summary": summary})
    return items


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "learn-ai-news/1.0 (weekly feed reader)"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read(20_000_000)


def merge(old, new, today):
    """Keeps the last few weeks, newest first, with a limit for each publisher each week."""
    by_url = {item["url"].rstrip("/"): item for item in old}
    for item in new:
        key = item["url"].rstrip("/")
        by_url[key] = {**item, "summary": item["summary"] or by_url.get(key, {}).get("summary", "")}
    first = (today - dt.timedelta(weeks=WEEKS)).isoformat()
    kept, count = [], {}
    for item in sorted(by_url.values(), key=lambda i: (i["date"], i["url"]), reverse=True):
        week = (item["source"], tuple(dt.date.fromisoformat(item["date"]).isocalendar()[:2]))
        if first <= item["date"] <= today.isoformat() and count.get(week, 0) < PER_SOURCE_PER_WEEK:
            count[week] = count.get(week, 0) + 1
            kept.append(item)
    return kept


def main(path="news.json"):
    today = dt.datetime.now(dt.timezone.utc).date()
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)["items"]
    except FileNotFoundError:
        old = []
    new, report, read = [], [], 0
    for source, url in FEEDS:
        try:
            found = parse(source, download(url))
            if not found:
                raise ValueError("no items found")
            new += found
            read += 1
            report.append(f"- {source}: read")
        except Exception as error:  # one broken feed must not stop the others
            report.append(f"- {source}: FAILED ({error})")
            print(f"::warning::{source} feed failed: {error}")
    if not read:
        sys.exit("No feed could be read; news.json is unchanged.")
    items = merge(old, new, today)
    known = {i["url"].rstrip("/") for i in old}
    added = [i for i in items if i["url"].rstrip("/") not in known]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "items": items}, f, indent=1, ensure_ascii=False)
        f.write("\n")
    summary = "\n".join(["## Feeds", *report, "", f"## {len(added)} new", *[f"- {i['date']} {i['source']}: [{i['title']}]({i['url']})" for i in added]])
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(summary + "\n")


if __name__ == "__main__":
    main()
