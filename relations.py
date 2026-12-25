"""Derive links from admitted records without reading any registered location."""
from catalogue import MENTION_LABELS, attachments, mentions


def section_mentions(section, legacy=False):
    texts = [section.get("markdown", section.get("body_text", ""))]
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


def references(row):
    """Current links for project validation, including explicit inputs and saved reports."""
    for section in row["sections"]:
        key = section["key"]
        if section.get("origin"):
            yield key, section["origin"], "origin"
        for item in section.get("inputs", []):
            if "ref" in item:
                yield key, item["ref"], "input"
        for ref in section_mentions(section, legacy="inputs" not in section):
            yield key, ref, "mention"
        for item in attachments(section):
            for ref in mentions(item.get("description", "")):
                yield key, ref, "attachment"
        for report in section.get("reports", []):
            for ref in mentions(report.get("markdown", "")):
                yield key, ref, "report"


def index(rows, *, scoped=True):
    links = {}
    deleted = set()
    projects = {}
    for row in rows:
        for section in row["sections"]:
            projects[section["key"]] = row.get("project", "")
            links[section["key"]] = {"outgoing": [], "incoming": []}
            if row.get("deleted"):
                deleted.add(section["key"])

    def add(source, target, kind, **extra):
        if source == target or target not in links or (scoped and projects[source] != projects[target]):
            return
        for key, direction, ref in ((source, "outgoing", target), (target, "incoming", source)):
            edge = dict(ref=ref, kind=kind, **extra)
            if ref in deleted:
                edge["deleted"] = True
            links[key][direction].append(edge)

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
