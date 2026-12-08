"""Small, dependency-free protocol shared by the desktop bridge and API."""
import json
import re
from urllib.parse import urlsplit

MAX_PACKET = 512 * 1024
MAX_SELECTION = 30000
SOCKET_PATH = "/run/jobpilot-browser/bridge.sock"
TOKEN_PATTERN = re.compile(r"[a-f0-9]{64}")
JOB_PATH = re.compile(r"/jobs/view/(?:[A-Za-z0-9._~%-]+-)?([0-9]{1,30})/?")
HOSTS = {"www.linkedin.com", "linkedin.com"}


def canonical_job_url(value):
    if not isinstance(value, str) or len(value) > 2048 or "\\" in value or any(
        c.isspace() or ord(c) < 32 for c in value
    ):
        raise ValueError("Enter a direct LinkedIn job posting URL")
    try:
        parsed = urlsplit(value)
        match = JOB_PATH.fullmatch(parsed.path)
        valid = (parsed.scheme == "https" and parsed.hostname in HOSTS
                 and not parsed.username and not parsed.password
                 and parsed.port in (None, 443) and match is not None)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Open the individual LinkedIn job (/jobs/view/...) and use its URL")
    return "https://www.linkedin.com/jobs/view/" + match.group(1) + "/"


def page_for_url(result, url):
    pages = result.get("structuredContent", {}).get("pages", [])
    if not isinstance(pages, list):
        raise ValueError("Unexpected browser page list")
    matches = []
    for page in pages:
        if not isinstance(page, dict) or type(page.get("id")) is not int:
            continue
        try:
            if canonical_job_url(page.get("url")) == url:
                matches.append(page["id"])
        except ValueError:
            continue
    if len(matches) != 1:
        raise ValueError("Open exactly one tab for this individual job posting")
    return matches[0]


def selection_function(url):
    # The only evaluated function is this fixed, local read. No caller-supplied code.
    job_id = canonical_job_url(url).rstrip("/").rsplit("/", 1)[-1]
    return """() => {
      const expected = """ + json.dumps(job_id) + """;
      const path = /^\\/jobs\\/view\\/(?:[A-Za-z0-9._~%-]+-)?([0-9]{1,30})\\/?$/.exec(location.pathname);
      if (location.protocol !== 'https:' || !['www.linkedin.com','linkedin.com'].includes(location.hostname)
          || location.port && location.port !== '443' || !path || path[1] !== expected)
        return {error:'The selected tab changed. Open the original posting.'};
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed || sel.rangeCount !== 1)
        return {error:'Highlight the job description in the browser first.'};
      const range = sel.getRangeAt(0);
      const nodes = [range.startContainer, range.endContainer, range.commonAncestorContainer];
      for (const n of nodes) {
        const el = n.nodeType === 1 ? n : n.parentElement;
        if (!el || el.closest('input,textarea,[contenteditable]:not([contenteditable="false"])'))
          return {error:'Select only the visible job description, not a form.'};
      }
      const text = sel.toString().trim();
      if (text.length < 80 || text.length > 30000)
        return {error:'Select between 80 and 30000 characters of the job description.'};
      return {description:text};
    }"""


def parse_selection(result):
    # v1.15.0 formats the evaluation result as a fenced JSON message.
    message = result.get("structuredContent", {}).get("message")
    if not isinstance(message, str):
        raise ValueError("Unexpected browser selection response")
    prefix = "Script ran on page and returned:\n" + chr(96)*3 + "json\n"
    suffix = "\n" + chr(96)*3
    if not message.startswith(prefix) or not message.endswith(suffix):
        raise ValueError("Unexpected browser selection response")
    data = json.loads(message[len(prefix):-len(suffix)])
    if not isinstance(data, dict):
        raise ValueError("Unexpected browser selection response")
    if "error" in data:
        raise ValueError("Select the job description on the original posting and try again")
    value = data.get("description")
    if not isinstance(value, str) or not 80 <= len(value.strip()) <= MAX_SELECTION:
        raise ValueError("Select between 80 and 30000 characters of the job description")
    return value.strip()
