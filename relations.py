"""Derive links from admitted records without reading any registered location."""
from catalogue import MENTION_LABELS, attachments, mentions


def section_mentions(section, legacy=False):
    texts = []
    for line in section["body"].splitlines():
        label, sep, content = line.removeprefix("- ").partition("：")
        if (sep and label in MENTION_LABELS) or (legacy and sep and label in {"使用", "适用"}):
            texts.append(content)
        elif legacy and not sep:
            texts.append(line)
    for guide in section.get("guides", []):
        texts.extend(guide[k] for k in ("applies", "verify", "text") if k in guide)
        source = guide.get("source", "")
        if source.startswith("@") and list(mentions(source)) == [source[1:]]:
            texts.append(source)
    texts.extend(c["statement"] for c in section.get("corrections", []))
    return dict.fromkeys(ref for text in texts for ref in mentions(text))


def index(rows):
    links = {}
    for row in rows:
        for section in row["sections"]:
            links[section["key"]] = {"outgoing": [], "incoming": []}

    def add(source, target, kind, **extra):
        if source == target or target not in links:
            return
        links[source]["outgoing"].append(dict(ref=target, kind=kind, **extra))
        links[target]["incoming"].append(dict(ref=source, kind=kind, **extra))

    for row in rows:
        for section in row["sections"]:
            key = section["key"]
            if "origin" in section:
                add(key, section["origin"], "origin")
            for item in section.get("inputs", []):
                if "ref" in item:
                    add(key, item["ref"], "input", role=item["role"])
            for ref in section_mentions(section, legacy=row["id"].startswith("K") or "inputs" not in section):
                add(key, ref, "mention")
            for item, entry in enumerate(attachments(section), 1):
                for ref in dict.fromkeys(mentions(entry.get("description", ""))):
                    add(key, ref, "report", item=item, title=entry["name"])
    return links
