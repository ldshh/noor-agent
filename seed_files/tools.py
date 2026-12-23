"""Tools: web search, page reading, files, safe shell. Stdlib only.
Safety: public pages only; no login bypass; shell allowlist; writes stay in workspace."""
import re, html, subprocess, urllib.request, urllib.parse, os

UA = {"User-Agent": "NoorAgent/0.1 (open-source learning agent)"}
WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "workspace"))

def _get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")

def web_search(query, n=5):
    """Search the public web: DuckDuckGo first, Bing fallback."""
    out = []
    try:
        page = _get("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query))
        for m in re.finditer(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
            link = html.unescape(m.group(1))
            if "uddg=" in link:
                link = urllib.parse.unquote(link.split("uddg=")[1].split("&")[0])
            title = re.sub("<[^>]+>", "", html.unescape(m.group(2))).strip()
            if title and link.startswith("http"):
                out.append({"title": title, "url": link})
            if len(out) >= n:
                return out
    except Exception:
        pass
    if out:
        return out
    page = _get("https://www.bing.com/search?q=" + urllib.parse.quote(query))
    for m in re.finditer(r'<h2[^>]*>\s*<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', page, re.S):
        title = re.sub("<[^>]+>", "", html.unescape(m.group(2))).strip()
        link = html.unescape(m.group(1))
        u = re.search(r"[?&]u=a1([A-Za-z0-9_-]+)", link)
        if u:  # Bing redirect wraps the real URL as base64url after 'a1'
            import base64
            try:
                link = base64.urlsafe_b64decode(u.group(1) + "=" * (-len(u.group(1)) % 4)).decode()
            except Exception:
                pass
        if title and not any(d in link for d in ("bing.com", "google.", "search.yahoo", "duckduckgo.com")):
            out.append({"title": title, "url": link})
        if len(out) >= n:
            break
    return out

def read_page(url, limit=6000):
    """Read a public page as text. Refuses non-http(s)."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("only http(s) public pages")
    page = _get(url)
    if page.count("\ufffd") > 50:
        raise ValueError("binary/non-text content")
    page = re.sub(r"(?is)<(script|style|nav|footer|header).*?</\1>", " ", page)
    text = re.sub("<[^>]+>", " ", page)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return text[:limit]

def write_file(name, content):
    os.makedirs(WORKSPACE, exist_ok=True)
    path = os.path.abspath(os.path.join(WORKSPACE, name))
    if not path.startswith(WORKSPACE):
        raise ValueError("path escapes workspace")
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path

def read_file(name):
    path = os.path.abspath(os.path.join(WORKSPACE, name))
    if not path.startswith(WORKSPACE):
        raise ValueError("path escapes workspace")
    with open(path, encoding="utf-8") as f:
        return f.read()

SAFE_CMDS = {"ls", "pwd", "date", "echo", "python3", "cat", "wc", "head", "tail"}
BLOCKED = re.compile(r"(rm\s+-rf|sudo|mkfs|dd\s|shutdown|reboot|:\(\)|curl.*\|\s*sh|wget.*\|\s*sh)")

def run_shell(command, timeout=30):
    """Run an allowlisted read-only-ish command. Anything else needs owner approval."""
    if BLOCKED.search(command):
        raise PermissionError("blocked command pattern")
    head = command.strip().split()[0] if command.strip() else ""
    if head not in SAFE_CMDS:
        raise PermissionError(f"command '{head}' not in allowlist; owner approval required")
    r = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout)
    return (r.stdout + r.stderr)[:4000]

TOOLS = {"web_search": web_search, "read_page": read_page,
         "write_file": write_file, "read_file": read_file, "run_shell": run_shell}
