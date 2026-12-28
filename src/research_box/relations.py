"""Derive links from admitted records without reading any registered location."""
from .catalogue import actual_run, deletion, attachments, numbered_reports
from .validation import MENTION_LABELS, mentions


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


def edges(row):
    """Enumerate once per source, preserving the public relation metadata."""
    for section in row["sections"]:
        key = section["key"]
        if section.get("origin"):
            yield key, section["origin"], "origin", {}
        for item in section.get("inputs", []):
            if "ref" in item:
                if actual_run(section):
                    yield key, item["ref"], "input", dict(role=item["role"])
                else:
                    yield key, item["ref"], "mention", {}
        for ref in section_mentions(section, legacy=row["id"].startswith("K") or "inputs" not in section):
            yield key, ref, "mention", {}
        reports = dict(numbered_reports(section))
        for number, entry in enumerate(attachments(section), 1):
            texts = (entry.get("description", ""), reports.get(number, {}).get("markdown", ""))
            for ref in dict.fromkeys(ref for text in texts for ref in mentions(text)):
                yield key, ref, "report", dict(item=number, title=entry["name"])


def references(row):
    for source, target, kind, extra in edges(row):
        yield source, target, (kind, extra.get("item"))


def index(rows, *, scoped=True, moved=None):
    links = {}
    deleted = set()
    projects = {}
    for row in rows:
        for section in row["sections"]:
            projects[section["key"]] = row.get("project", "")
            links[section["key"]] = {"outgoing": [], "incoming": []}
            if deletion(row, section):
                deleted.add(section["key"])

    def add(source, target, kind, **extra):
        if moved:
            target = moved.get(target, target)
        if source == target or target not in links or (scoped and projects[source] != projects[target]):
            return
        for key, direction, ref in ((source, "outgoing", target), (target, "incoming", source)):
            edge = dict(ref=ref, kind=kind, **extra)
            if ref in deleted:
                edge["deleted"] = True
            links[key][direction].append(edge)

    for row in rows:
        for source, target, kind, extra in edges(row):
            add(source, target, kind, **extra)
    return links
