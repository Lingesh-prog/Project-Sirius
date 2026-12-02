"""Extract bounded plain text from public HTML, without rendering it."""

import re
from html.parser import HTMLParser

from app.tools.web.http import WebError


_SKIP = {"script", "style", "noscript", "template", "head", "nav", "footer", "aside", "svg", "form", "iframe"}
_SPACE = re.compile(r"\s+")


class _Extract(HTMLParser):
    def __init__(self, limit):
        super().__init__(convert_charrefs=True)
        self.limit = limit
        self.title = []
        self.text = []
        self.size = 0
        self.hidden = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in _SKIP:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()

    def handle_data(self, data):
        data = _SPACE.sub(" ", data).strip()
        if not data:
            return
        if self.in_title and sum(map(len, self.title)) < 240:
            self.title.append(data[:240])
        elif not self.hidden and self.size < self.limit:
            piece = data[:self.limit - self.size]
            self.text.append(piece)
            self.size += len(piece) + 1


def html_text(text, limit=6000):
    parser = _Extract(limit)
    try:
        parser.feed(text)
        parser.close()
    except (ValueError, AssertionError) as error:
        raise WebError("The page could not be read.") from error
    return " ".join(parser.title)[:240], " ".join(parser.text)[:limit]


def extract(response, limit=6000):
    content_type = response.headers["content-type"]
    charset = re.search(r"charset\s*=\s*[\"']?([\w.-]+)", content_type, re.I)
    encoding = charset.group(1).lower() if charset else "utf-8"
    if encoding not in {"utf-8", "utf8", "iso-8859-1", "windows-1252", "us-ascii"}:
        encoding = "utf-8"
    text = response.body.decode(encoding, errors="replace")
    if content_type.split(";", 1)[0].strip().lower() == "text/plain":
        title, text = "", _SPACE.sub(" ", text).strip()[:limit]
    else:
        title, text = html_text(text, limit)
    if not text:
        raise WebError("The page has no extractable text. It may require JavaScript.")
    return title or response.url, text
