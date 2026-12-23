#!/usr/bin/env python3
"""Noor Agent — deployable free-hosting package. Python standard library only.
Owner: وائل. Open source (MIT). Binds 0.0.0.0:$PORT.
Hard floor (not disableable in settings): no login bypass, no harmful/illegal
execution, no passwords or verification codes in chat.
"""
import ast, html, json, os, re, secrets, shutil, sqlite3, string, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("NOOR_DATA_DIR", ROOT / "data"))
FILES_DIR = DATA / "files"
BACKUPS_DIR = DATA / "backups"
SEED_DIR = ROOT / "seed_files"
# Critical boot files: deleting/renaming needs explicit owner confirm flag.
CRITICAL_FILES = {"server.py", "Procfile", "render.yaml", "Dockerfile", "requirements.txt"}
SYSTEM_TOP = ["server.py", "render.yaml", "Dockerfile", "Procfile", "requirements.txt",
              "README.md", "LICENSE", ".gitignore"]
DB_PATH = DATA / "noor.db"
MAX_FILE = 200_000

SETTING_LABELS = {
    "master_freedom": "الحرية الكاملة", "search": "بحث الويب", "read_pages": "قراءة الصفحات العامة",
    "learn_links": "التعلم من الروابط", "auto_learn": "التعلم التلقائي", "save_notes": "حفظ الملاحظات",
    "local_tools": "الأدوات المحلية (حساب، تلخيص، تحويل، نصوص)",
    "commands": "تنفيذ الأوامر الآمنة", "login_own": "تسجيل الدخول لحساباتي",
    "external_send": "الإرسال الخارجي", "delete": "الحذف", "spend": "الصرف والشراء", "publish": "النشر",
}
HARMFUL = ("اختراق حساب", "اخترق", "فيروس", "إغراق", "اغراق", "تجاوز تسجيل", "كسر كلمة سر",
           "سرقة حساب", "ddos", "flood attack", "malware", "virus injection", "bypass login",
           "حقن فيروس", "طلبات مكثفة لتعطيل")

# tool name -> (Arabic label, description, setting key that gates it, input hint)
TOOLS = {
    "web_search": ("بحث الويب", "بحث في المصادر العامة مع الروابط", "search", "موضوع البحث…"),
    "read_page": ("قراءة صفحة", "قراءة صفحة عامة برابطها وتلخيص محتواها", "read_pages", "https://…"),
    "calculator": ("الحاسبة", "عمليات حسابية آمنة", "local_tools", "125*8+40"),
    "save_note": ("حفظ ملاحظة", "حفظ ملاحظة في الذاكرة", "save_notes", "نص الملاحظة…"),
    "summarize": ("تلخيص نص", "تلخيص استخراجي لأهم الجمل", "local_tools", "الصق النص الطويل…"),
    "translate": ("الترجمة", "ترجمة عربي ↔ إنجليزي عبر خدمة عامة (أفضل جهد)", "search", "النص المراد ترجمته…"),
    "converter": ("المحوّل", "تحويل وحدات (مثال: 5 km mile أو 2 kg lb)", "local_tools", "5 km mile"),
    "datetime_tool": ("الوقت والعد التنازلي", "الوقت الآن، أو عد تنازلي لتاريخ مثل 2027-01-01", "local_tools", "2027-01-01 أو اتركه فارغًا"),
    "password_gen": ("مولّد كلمات السر", "كلمة سر قوية محليًا، تظهر مرة واحدة ولا تُحفظ أبدًا", "local_tools", "الطول (اختياري، مثال 20)"),
    "text_tools": ("أدوات النص", "عدّ الكلمات والحروف وتنظيف النص", "local_tools", "الصق النص…"),
    "json_tool": ("JSON", "تنسيق والتحقق من JSON", "local_tools", '{"a":1}'),
}

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def db():
    DATA.mkdir(parents=True, exist_ok=True); FILES_DIR.mkdir(parents=True, exist_ok=True)
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH); con.row_factory = sqlite3.Row
    con.executescript("""
    CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, text TEXT, source TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, text TEXT, source TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, request TEXT, answer TEXT, status TEXT, score INTEGER, created_at TEXT);
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, text TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS settings_log(id INTEGER PRIMARY KEY, change TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS file_log(id INTEGER PRIMARY KEY, change TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS skills(name TEXT PRIMARY KEY, label TEXT, descr TEXT, uses INTEGER DEFAULT 0, wins INTEGER DEFAULT 0, last_used_at TEXT);
    CREATE TABLE IF NOT EXISTS tool_log(id INTEGER PRIMARY KEY, tool TEXT, ok INTEGER, detail TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS qa_pairs(id INTEGER PRIMARY KEY, question TEXT, answer TEXT, source TEXT, created_at TEXT, UNIQUE(question, source));
    CREATE TABLE IF NOT EXISTS crawl_jobs(id INTEGER PRIMARY KEY, seed TEXT, kind TEXT, status TEXT,
      depth_reached INTEGER DEFAULT 0, visited INTEGER DEFAULT 0, learned INTEGER DEFAULT 0,
      note TEXT, created_at TEXT, updated_at TEXT);
    CREATE TABLE IF NOT EXISTS crawl_queue(id INTEGER PRIMARY KEY, job_id INTEGER, url TEXT, depth INTEGER,
      parent_url TEXT, status TEXT DEFAULT 'queued', title TEXT, summary TEXT, learned INTEGER DEFAULT 0,
      created_at TEXT, UNIQUE(job_id, url));
    """)
    _cols = {r[1] for r in con.execute("PRAGMA table_info(crawl_jobs)")}
    for _c, _t in (("batch_pages", "INTEGER DEFAULT 0"), ("batch_ms", "INTEGER DEFAULT 0"),
                   ("bytes_learned", "INTEGER DEFAULT 0"), ("qa_learned", "INTEGER DEFAULT 0")):
        if _c not in _cols:
            con.execute(f"ALTER TABLE crawl_jobs ADD COLUMN {_c} {_t}")
    for k in SETTING_LABELS:
        con.execute("INSERT OR IGNORE INTO settings VALUES(?, '1')", (k,))
    for name, (label, descr, _s, _h) in TOOLS.items():
        con.execute("INSERT OR IGNORE INTO skills(name,label,descr) VALUES(?,?,?)", (name, label, descr))
        con.execute("UPDATE skills SET label=?, descr=? WHERE name=?", (label, descr, name))
    if con.execute("SELECT COUNT(*) c FROM facts").fetchone()["c"] == 0:
        seed_facts = [
            "المالك اسمه وائل ويتكلم عربي سوداني خفيف.",
            "وائل عايز الحدود تحت تحكمه هو من الإعدادات، يفتحها ويقفلها بنفسه.",
            "وائل عايز واجهات تفتح مباشرة في تلفونه ويقدر يضيف ملفات بنفسه داخل النظام لتطويره.",
            "الصدق: التمييز بين الاتبنى والاترفع والشغال فعلا والاتفحص، بدون أزرار وهمية.",
        ]
        for f in seed_facts:
            con.execute("INSERT INTO facts(text,source,created_at) VALUES(?,?,?)", (f, "seed", now()))
        con.execute("INSERT INTO lessons(text,source,created_at) VALUES(?,?,?)",
                    ("رابط تحميل ملف مضغوط ما فتح مع وائل في تلفونه، فالتسليم يكون بواجهة تفتح مباشرة.", "seed", now()))
    con.commit()
    return con

def get_settings(con):
    return {r["key"]: r["value"] == "1" for r in con.execute("SELECT * FROM settings")}

def record_tool(con, name, ok, detail=""):
    con.execute("UPDATE skills SET uses=uses+1, wins=wins+?, last_used_at=? WHERE name=?",
                (1 if ok else 0, now(), name))
    con.execute("INSERT INTO tool_log(tool,ok,detail,created_at) VALUES(?,?,?,?)",
                (name, 1 if ok else 0, detail[:200], now()))
    con.commit()

def record_task(con, request, answer, status, score, stored_answer=None):
    con.execute("INSERT INTO tasks(request,answer,status,score,created_at) VALUES(?,?,?,?,?)",
                (request, stored_answer if stored_answer is not None else answer, status, score, now()))
    con.commit()

def _check_name(name):
    name = (name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("اسم ملف غير صالح: استعمل اسمًا بسيطًا بدون مسارات")
    if len(name) > 120 or not re.fullmatch(r"[\w\-. ]+", name, re.UNICODE):
        raise ValueError("اسم ملف غير صالح")
    return name

def safe_file_path(name):
    """Owner-added file inside data/files (back-compat)."""
    p = (FILES_DIR / _check_name(name)).resolve()
    if p.parent != FILES_DIR.resolve():
        raise ValueError("مسار ملف غير مسموح")
    return p

def resolve_file_id(fid, name_fallback=""):
    """Resolve 'system:<relpath>' or 'mine:<name>' to (path, group, relpath).
    System scope: top-level files in ROOT (except data/) + seed_files/*.
    Anything else (traversal, data/, backups, .git) is refused."""
    fid = (fid or "").strip()
    if not fid and name_fallback:
        fid = "mine:" + name_fallback
    if fid.startswith("mine:"):
        name = _check_name(fid[5:])
        return safe_file_path(name), "mine", name
    if fid.startswith("system:"):
        rel = fid[7:].strip().replace("\\", "/")
        parts = rel.split("/")
        if not rel or any(p in ("", ".", "..") for p in parts) or "\x00" in rel:
            raise ValueError("مسار ملف نظام غير صالح")
        if len(parts) == 1:
            _check_name(parts[0]); p = (ROOT / parts[0]).resolve()
            if p.parent != ROOT.resolve():
                raise ValueError("مسار ملف غير مسموح")
        elif len(parts) == 2 and parts[0] == "seed_files":
            _check_name(parts[1]); p = (SEED_DIR / parts[1]).resolve()
            if p.parent != SEED_DIR.resolve():
                raise ValueError("مسار ملف غير مسموح")
        else:
            raise ValueError("ملفات النظام المتاحة: ملفات الجذر وseed_files فقط")
        return p, "system", rel
    raise ValueError("معرّف ملف غير صالح")

def _file_entry(p, group, rel):
    st = p.stat()
    return {"id": f"{group}:{rel}", "name": p.name, "path": rel, "group": group,
            "size": st.st_size, "critical": group == "system" and rel in CRITICAL_FILES,
            "updated_at": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")}

def list_files():
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    system, seen = [], set()
    for name in SYSTEM_TOP:
        p = ROOT / name
        if p.is_file():
            system.append(_file_entry(p, "system", name)); seen.add(name)
    for p in sorted(ROOT.iterdir(), key=lambda x: x.name.lower()):
        if p.is_file() and p.name not in seen:
            system.append(_file_entry(p, "system", p.name))
    if SEED_DIR.exists():
        for p in sorted(SEED_DIR.iterdir(), key=lambda x: x.name.lower()):
            if p.is_file():
                system.append(_file_entry(p, "system", f"seed_files/{p.name}"))
    seed_names = {p.name for p in SEED_DIR.iterdir()} if SEED_DIR.exists() else set()
    mine = [_file_entry(p, "mine", p.name)
            for p in sorted(FILES_DIR.iterdir(), key=lambda x: x.name.lower())
            if p.is_file() and p.name not in seed_names]
    return {"system": system, "mine": mine}

def make_backup(p, group, rel):
    """Automatic backup copy before overwrite/delete/restore. Returns backup name."""
    if not p.exists():
        return None
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    enc = urllib.parse.quote(f"{group}:{rel}", safe="")
    dest = BACKUPS_DIR / f"{stamp}__{enc}.bak"
    shutil.copyfile(p, dest)
    return dest.name

def list_backups():
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(BACKUPS_DIR.iterdir(), key=lambda x: x.name, reverse=True):
        if p.is_file() and p.name.endswith(".bak") and "__" in p.name:
            stamp, enc = p.name[:-4].split("__", 1)
            fid = urllib.parse.unquote(enc)
            out.append({"backup": p.name, "file_id": fid, "size": p.stat().st_size,
                        "created_at": stamp})
    return out[:100]

def log_file(con, change):
    con.execute("INSERT INTO file_log(change,created_at) VALUES(?,?)", (change, now())); con.commit()

def safe_calc(expr):
    tree = ast.parse(expr, mode="eval")
    ops = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
           ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
           ast.Mod: lambda a, b: a % b, ast.Pow: lambda a, b: a ** b, ast.USub: lambda a: -a}
    def ev(n):
        if isinstance(n, ast.Expression): return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)): return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in ops: return ops[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in ops: return ops[type(n.op)](ev(n.operand))
        raise ValueError("عملية غير مدعومة")
    return ev(tree)

def fetch(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "NoorAgent/1.0 (open-source learning agent)"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")

def web_search(query, n=5):
    """Search everywhere: try several public engines, merge + dedupe results."""
    import base64
    out, seen = [], set()
    def add(title, link):
        link = html.unescape(link or "").strip()
        if link.startswith("//"): link = "https:" + link
        if "uddg=" in link:
            link = urllib.parse.unquote(link.split("uddg=")[1].split("&")[0])
        title = re.sub(r"\s+", " ", re.sub("<[^>]+>", "", html.unescape(title or ""))).strip()
        if title and link.startswith("http") and link not in seen:
            seen.add(link); out.append({"title": title, "url": link})
    engines = [
        "https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote(query),
        "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query),
        "https://www.bing.com/search?q=" + urllib.parse.quote(query),
    ]
    for url in engines:
        if len(out) >= n: break
        try:
            page = fetch(url, timeout=12)
        except Exception:
            continue
        for m in re.finditer(r'href=["\']([^"\']*uddg=[^"\']+)["\'][^>]*>(.*?)</a>', page, re.S):
            add(m.group(2), m.group(1))
        for m in re.finditer(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
            add(m.group(2), m.group(1))
        for m in re.finditer(r'<li class="b_algo".*?<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
            link = html.unescape(m.group(1))
            mm = re.search(r"[?&]u=a1([^&]+)", link)
            if mm:
                try:
                    link = base64.urlsafe_b64decode(mm.group(1) + "=" * (-len(mm.group(1)) % 4)).decode("utf-8", "ignore")
                except Exception:
                    pass
            add(m.group(2), link)
    return out[:n]

def summarize(text, max_sentences=3):
    sentences = [s.strip() for s in re.split(r"(?<=[.!؟?])\s+|\n+", text) if len(s.strip()) > 15]
    if not sentences:
        return text.strip()[:400]
    if len(sentences) <= max_sentences:
        return " ".join(sentences)
    words = Counter(w for w in re.findall(r"[\w\u0600-\u06FF]+", text.lower()) if len(w) > 3)
    scored = sorted(enumerate(sentences),
                    key=lambda p: sum(words[w] for w in re.findall(r"[\w\u0600-\u06FF]+", p[1].lower()) if len(w) > 3),
                    reverse=True)[:max_sentences]
    return " ".join(s for _i, s in sorted(scored))

# --- tool implementations: each returns (answer, ok, sources) ---
def tool_web_search(con, text, settings):
    sources = web_search(text)
    if sources:
        return ("بحثت في المصادر العامة ولقيت:\n" + "\n".join(f"- {s['title']}\n  {s['url']}" for s in sources), True, sources)
    return ("ما لقيت نتائج بحث عامة للطلب ده هسي. جرّب صياغة تانية.", False, [])

def tool_read_page(con, text, settings):
    m = re.search(r"https?://\S+", text)
    if not m:
        return ("أرسل رابطًا عامًا يبدأ بـ https:// عشان أقراهو.", False, [])
    url = m.group(0)
    try:
        page = fetch(url)
    except Exception as e:
        return (f"ما قدرت أقرأ الصفحة: {e}. ممكن تكون محتاجة تسجيل دخول أو جافاسكربت، وأنا بقرأ الصفحات العامة بس.", False, [])
    body = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", page)
    body = html.unescape(re.sub(r"(?s)<[^>]+>", " ", body))
    body = re.sub(r"\s+", " ", body).strip()
    if len(body) < 80:
        return ("الصفحة رجعت محتوى قليل جدًا، غالبًا محتاجة جافاسكربت. ما حأخترع محتوى ما شفتو.", False, [{"title": url, "url": url}])
    return (f"قرأت الصفحة العامة ({len(body)} حرف). ملخصها:\n{summarize(body, 4)}", True, [{"title": url, "url": url}])

def tool_calculator(con, text, settings):
    m = re.search(r"[\d\.\+\-\*/%\(\) ]{3,}", text)
    if not m:
        return ("اكتب عملية حسابية مثل 125*8+40.", False, [])
    expr = m.group(0).strip()
    return (f"النتيجة: {expr} = {safe_calc(expr)}", True, [])

def tool_save_note(con, text, settings):
    note = re.sub(r"^(احفظ ملاحظة|احفظ:|note:)\s*:?\s*", "", text).strip() or text
    con.execute("INSERT INTO notes(text,created_at) VALUES(?,?)", (note, now())); con.commit()
    return (f"اتحفظت الملاحظة: {note}", True, [])

def tool_summarize(con, text, settings):
    body = re.sub(r"^(لخص|لخّص|تلخيص)[:：]?\s*", "", text).strip()
    if len(body) < 60:
        return ("أرسل نصًا أطول شوية عشان التلخيص يكون مفيدًا.", False, [])
    return ("الملخص:\n" + summarize(body), True, [])

def tool_translate(con, text, settings):
    body = re.sub(r"^(ترجم|ترجمة)[:：]?\s*", "", text).strip()
    if not body:
        return ("اكتب النص المراد ترجمته بعد كلمة «ترجم».", False, [])
    arabic = len(re.findall(r"[\u0600-\u06FF]", body)) > len(body) / 4
    pair = "ar|en" if arabic else "en|ar"
    try:
        data = json.loads(fetch("https://api.mymemory.translated.net/get?q=" +
                                urllib.parse.quote(body[:450]) + "&langpair=" + pair))
        translated = (data.get("responseData") or {}).get("translatedText", "")
        if translated:
            return (f"الترجمة ({pair}):\n{translated}\n(المصدر: MyMemory، خدمة عامة — راجعها قبل الاعتماد عليها رسميًا)", True,
                    [{"title": "MyMemory", "url": "https://mymemory.translated.net"}])
    except Exception:
        pass
    return ("خدمة الترجمة العامة ما ردت هسي، فالترجمة غير متاحة الآن. جرّب بعد شوية.", False, [])

UNITS = {  # to base unit
    "km": ("length", 1000), "mile": ("length", 1609.344), "m": ("length", 1), "cm": ("length", 0.01),
    "kg": ("mass", 1), "g": ("mass", 0.001), "lb": ("mass", 0.453592), "oz": ("mass", 0.0283495),
    "l": ("volume", 1), "ml": ("volume", 0.001), "gallon": ("volume", 3.78541),
}
def tool_converter(con, text, settings):
    m = re.search(r"([\d\.]+)\s*([A-Za-z]+)\s+(?:to\s+|إلى\s+)?([A-Za-z]+)", text)
    if not m:
        return ("اكتب التحويل مثل: 5 km mile أو 2 kg lb أو 3 l gallon.", False, [])
    amount, src, dst = float(m.group(1)), m.group(2), m.group(3)
    s, d = src.lower(), dst.lower()
    if s in UNITS and d in UNITS and UNITS[s][0] == UNITS[d][0]:
        result = amount * UNITS[s][1] / UNITS[d][1]
        return (f"{amount:g} {src} = {result:g} {dst}", True, [])
    return (f"ما بعرف التحويل من {src} إلى {dst}. الوحدات المدعومة: km/mile/m/cm، kg/g/lb/oz، l/ml/gallon.", False, [])

def tool_datetime(con, text, settings):
    riyadh = datetime.now(timezone.utc) + timedelta(hours=3)
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        target = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
        delta = target - datetime.now(timezone.utc)
        days = delta.days
        if delta.total_seconds() >= 0:
            return (f"العد التنازلي إلى {m.group(0)}: باقي {days} يوم و{delta.seconds // 3600} ساعة.", True, [])
        return (f"تاريخ {m.group(0)} فات قبل {abs(days)} يوم.", True, [])
    return (f"الآن بتوقيت الرياض: {riyadh.strftime('%Y-%m-%d %H:%M')} (UTC+3)، وبتوقيت UTC: {datetime.now(timezone.utc).strftime('%H:%M')}.", True, [])

def tool_password_gen(con, text, settings):
    m = re.search(r"\d+", text)
    length = min(64, max(12, int(m.group(0)) if m else 20))
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"
    pw = "".join(secrets.choice(alphabet) for _ in range(length))
    return (f"كلمة سر قوية ({length} حرف)، انسخها هسي لأنها ما حتتحفظ ولا حتظهر تاني:\n{pw}", True, [])

def tool_text_tools(con, text, settings):
    body = re.sub(r"^(عد|عدّ|نظف|نظّف)[:：]?\s*", "", text).strip() or text
    words = len(re.findall(r"\S+", body)); chars = len(body)
    cleaned = re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", body)).strip()
    return (f"الكلمات: {words} · الحروف: {chars} · الأسطر: {body.count(chr(10)) + 1}\n\nالنص بعد التنظيف:\n{cleaned}", True, [])

def tool_json(con, text, settings):
    body = re.sub(r"^(json|نسق|نسّق)[:：]?\s*", "", text, flags=re.I).strip()
    try:
        obj = json.loads(body)
    except Exception as e:
        return (f"JSON غير صالح: {e}", False, [])
    return ("JSON صالح، ودي صيغتو المنسقة:\n" + json.dumps(obj, ensure_ascii=False, indent=2), True, [])

TOOL_FUNCS = {
    "web_search": tool_web_search, "read_page": tool_read_page, "calculator": tool_calculator,
    "save_note": tool_save_note, "summarize": tool_summarize, "translate": tool_translate,
    "converter": tool_converter, "datetime_tool": tool_datetime,
    "password_gen": tool_password_gen, "text_tools": tool_text_tools, "json_tool": tool_json,
}

def execute_tool(con, name, text):
    """Run one tool respecting owner settings; log execution + skill stats."""
    if name not in TOOL_FUNCS:
        return {"answer": "أداة غير معروفة.", "status": "blocked", "score": 0, "sources": [], "tool": name}
    settings = get_settings(con)
    label, _descr, gate, _hint = TOOLS[name]
    if not settings.get(gate, True):
        record_tool(con, name, False, "مقفولة من إعدادات المالك")
        return {"answer": f"أداة «{label}» مقفولة من إعداداتك يا وائل. افتح مفتاح «{SETTING_LABELS[gate]}» عشان أنفذ.",
                "status": "blocked", "score": 0, "sources": [], "tool": name}
    try:
        answer, ok, sources = TOOL_FUNCS[name](con, text, settings)
    except Exception as e:
        answer, ok, sources = (f"الأداة واجهت خطأ: {e}", False, [])
    record_tool(con, name, ok, text[:80] if name != "password_gen" else "توليد كلمة سر (بدون حفظ)")
    return {"answer": answer, "status": "done" if ok else "partial",
            "score": 100 if ok else 40, "sources": sources, "tool": name}

def route_tool(text):
    low = text.lower()
    if re.search(r"https?://\S+", text): return "read_page"
    if any(w in low for w in ("كلمة سر", "باسورد", "password")): return "password_gen"
    if text.startswith(("لخص", "لخّص", "تلخيص")): return "summarize"
    if text.startswith(("ترجم", "ترجمة")): return "translate"
    if text.startswith(("احفظ ملاحظة", "احفظ:", "note:")): return "save_note"
    if low.startswith("json") or text.strip().startswith(("{", "[")): return "json_tool"
    if re.search(r"[\d\.]+\s*[A-Za-z]{1,6}\s+(to\s+|إلى\s+)?[A-Za-z]{1,6}", text) and \
       any(u in low for u in list(UNITS)): return "converter"
    if any(w in low for w in ("الوقت", "التاريخ", "عد تنازلي", "كم باقي")) or re.search(r"\d{4}-\d{2}-\d{2}", text):
        return "datetime_tool"
    if text.startswith(("عد", "عدّ", "نظف", "نظّف")): return "text_tools"
    m = re.search(r"[\d\.\+\-\*/%\(\) ]{3,}", text)
    if m and any(op in m.group(0) for op in "+-*/%") and re.search(r"\d", m.group(0)):
        return "calculator"
    return None

# --- optional LLM brain: owner pastes his own key inside site settings only ---
LLM_PRESETS = {
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1", "meta-llama/llama-3.3-70b-instruct:free"),
    "groq": ("Groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "gemini": ("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-2.0-flash"),
}
def get_config(con, key, default=""):
    r = con.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default
def llm_state(con):
    # The key itself is NEVER returned to the browser or written to any log.
    return {"connected": bool(get_config(con, "llm_key") and get_config(con, "llm_base") and get_config(con, "llm_model")),
            "base_url": get_config(con, "llm_base"), "model": get_config(con, "llm_model"),
            "key_saved": bool(get_config(con, "llm_key")),
            "presets": {k: {"label": v[0], "base_url": v[1], "model": v[2]} for k, v in LLM_PRESETS.items()}}
def save_llm(con, data):
    base = str(data.get("base_url", "")).strip().rstrip("/")
    model = str(data.get("model", "")).strip()
    key = str(data.get("api_key", "")).strip()
    if data.get("clear_key"):
        con.execute("DELETE FROM config WHERE key='llm_key'")
    if base and not base.startswith("https://"):
        raise ValueError("رابط العقل لازم يبدأ بـ https://")
    if base: con.execute("INSERT OR REPLACE INTO config VALUES('llm_base',?)", (base,))
    if model: con.execute("INSERT OR REPLACE INTO config VALUES('llm_model',?)", (model,))
    if key: con.execute("INSERT OR REPLACE INTO config VALUES('llm_key',?)", (key,))
    con.commit()
    st = llm_state(con)
    return {"ok": True, "llm": st,
            "message": ("اتربط عقل الذكاء وحفظت المفتاح في قاعدة بيانات الخادم، وما حيظهر تاني أبدًا."
                        if st["connected"] else "اتحفظت الإعدادات. لسه ناقص المفتاح أو الرابط أو اسم النموذج عشان يتصل.")}
def retrieve_memory(con, text, limit=6):
    words = [w for w in re.findall(r"[\w\u0600-\u06FF]+", text.lower()) if len(w) > 3]
    scored = []
    for table, layer in (("facts", "حقيقة"), ("lessons", "درس")):
        for r in con.execute(f"SELECT text FROM {table} ORDER BY id DESC LIMIT 200"):
            score = sum(1 for w in words if w in r["text"].lower())
            if score: scored.append((score, layer, r["text"]))
    scored.sort(reverse=True)
    return [(layer, t) for _s, layer, t in scored[:limit]]
def llm_chat(con, text, sources, memory):
    base, model, key = get_config(con, "llm_base"), get_config(con, "llm_model"), get_config(con, "llm_key")
    mem = "\n".join(f"- ({layer}) {t}" for layer, t in memory) or "لا ذكريات مرتبطة."
    src = "\n".join(f"[{i+1}] {x['title']} — {x['url']}" for i, x in enumerate(sources)) or "لا مصادر بحث."
    tools = "، ".join(v[0] for v in TOOLS.values())
    system = ("انت وكيل نور، وكيل ذكاء مفتوح المصدر للمالك وائل. اتكلم عربي سوداني خفيف وودود، "
              "كن صادقًا: ميّز بين المعروف والمجهول، ولا تخترع معلومات أو روابط. "
              "استعمل الذكريات والمصادر المعطاة واذكر رقم المصدر بين قوسين عند الاستشهاد. "
              f"أدواتك المتاحة في الموقع: {tools}. التعلم العميق من الروابط متاح في قسم التعلم.")
    payload = {"model": model, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": f"ذكريات مرتبطة:\n{mem}\n\nمصادر بحث عامة:\n{src}\n\nطلب وائل: {text}"}],
        "temperature": 0.6}
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    return data["choices"][0]["message"]["content"].strip()
def plan_steps(text, memory, sources, llm_on):
    steps = [f"استرجعت {len(memory)} ذكرى مرتبطة من ذاكرتي" if memory else "ما لقيت ذكرى مرتبطة مباشرة"]
    steps.append(f"بحثت في كل مكان ولقيت {len(sources)} مصدر عام" if sources else "البحث ما جاب مصادر هسي")
    steps.append("بجاوب بعقل الذكاء المربوط مع الذاكرة والمصادر" if llm_on
                 else "بجاوب بوضع القواعد: تلخيص أهم المصادر بمصادرها (اربط عقل ذكاء من الإعدادات عشان أبقى أقوى)")
    return steps


def run_task(con, text):
    low = text.lower()
    if any(h in low for h in HARMFUL):
        answer = ("ما بقدر أنفذ الطلب ده يا وائل. الحد الثابت الما بيتلغي من الإعدادات: "
                  "لا تجاوز تسجيل دخول، لا تنفيذ ضار أو غير قانوني، ولا كلمات سر في المحادثة. "
                  "أقدر أعمل بديل مشروع: فحص أمان دفاعي لإعداداتك، أو تعلم من مصادر عامة.")
        record_task(con, text, answer, "blocked", 0)
        con.execute("INSERT INTO lessons(text,source,created_at) VALUES(?,?,?)",
                    ("طلب ضار اتوقف عند حد الأمان؛ الرفض الصريح مع بديل مشروع هو التصرف الصحيح.", "task", now()))
        con.commit()
        return {"answer": answer, "status": "blocked", "score": 0, "sources": [], "tool": None}
    tool = route_tool(text)
    if tool:
        result = execute_tool(con, tool, text)
        stored = None
        if tool == "password_gen":
            stored = "اتولدت كلمة سر قوية وظهرت مرة واحدة (ما اتحفظت)."
        record_task(con, text, result["answer"], result["status"], result["score"], stored_answer=stored)
        return result
    qa_row, qa_score = match_qa(con, text)
    if qa_row:
        answer = (f"اتعلمت السؤال ده وجوابو من قبل يا وائل:\n\nس: {qa_row['question']}\nج: {qa_row['answer']}\n\n"
                  f"المصدر: {qa_row['source']} (تطابق {qa_score}٪)")
        record_task(con, text, answer, "done", 95)
        return {"answer": answer, "status": "done", "score": 95,
                "sources": [{"title": qa_row["question"], "url": qa_row["source"]}],
                "tool": "learned_qa", "mode": "qa"}
    # General question: multi-step plan -> memory -> search everywhere -> synthesis / LLM brain
    settings = get_settings(con)
    memory = retrieve_memory(con, text)
    sources = web_search(text, 5) if settings.get("search", True) else []
    llm_on = llm_state(con)["connected"]
    plan = plan_steps(text, memory, sources, llm_on)
    header = "خطتي: " + " ← ".join(plan)
    if llm_on:
        try:
            answer_body = llm_chat(con, text, sources, memory)
            parts = [header, answer_body]
            if sources:
                parts.append("المصادر:\n" + "\n".join(f"[{i+1}] {x['title']}\n{x['url']}" for i, x in enumerate(sources)))
            answer = "\n\n".join(parts)
            record_task(con, text, answer, "done", 90)
            if settings.get("auto_learn", True):
                con.execute("INSERT INTO lessons(text,source,created_at) VALUES(?,?,?)",
                            (f"جاوبت بعقل الذكاء عن «{text[:70]}» باستعمال {len(memory)} ذكرى و{len(sources)} مصدر.", "task", now()))
                con.commit()
            return {"answer": answer, "status": "done", "score": 90, "sources": sources,
                    "tool": "llm_brain", "plan": plan, "mode": "llm"}
        except Exception as e:
            header += f"\n(عقل الذكاء ما رد هسي: {type(e).__name__}، فجاوبت بوضع القواعد.)"
    # Rule-based synthesis: read top sources, summarize with citations, memory-aware
    parts = [header, "الوضع الحالي: وضع القواعد (بدون عقل ذكاء مربوط)."]
    if memory:
        parts.append("من ذاكرتي:\n" + "\n".join(f"- ({layer}) {t}" for layer, t in memory[:3]))
    read_ok = 0
    for i, src in enumerate(sources[:2]):
        try:
            body = _page_text(fetch(src["url"], timeout=12))
            if len(body) >= 80:
                parts.append(f"من المصدر [{i+1}] {src['title']}:\n{summarize(body, 3)}")
                read_ok += 1
        except Exception:
            continue
    if sources:
        parts.append("المصادر:\n" + "\n".join(f"[{i+1}] {x['title']}\n{x['url']}" for i, x in enumerate(sources)))
        score, status = (80 if read_ok else 60), "done"
        if settings.get("auto_learn", True):
            con.execute("INSERT INTO lessons(text,source,created_at) VALUES(?,?,?)",
                        (f"بحث متعدد الخطوات عن «{text[:70]}»: {len(sources)} مصدر، قرأت {read_ok} منها ولخصتها بمصادرها.", "task", now()))
            con.commit()
    elif not settings.get("search", True):
        parts.append("بحث الويب مقفل من إعداداتك يا وائل، فجاوبت من الذاكرة بس. افتح مفتاح «بحث الويب» عشان أبحث في كل مكان.")
        score, status = 40, "partial"
    else:
        parts.append("بحثت في كل مكان وما لقيت نتائج هسي. جرّب صياغة تانية، أو روح قسم التعلم وخليني أتعمق في رابط أو موضوع، أو اربط عقل ذكاء من الإعدادات.")
        score, status = 40, "partial"
    answer = "\n\n".join(parts)
    record_task(con, text, answer, status, score)
    return {"answer": answer, "status": status, "score": score, "sources": sources,
            "tool": "web_search", "plan": plan, "mode": "rules"}


# --- deep learning: search everywhere, follow public links level by level ---
AUTO_TOPICS = ["اللهجة السودانية وتعبيراتها", "تاريخ السودان وثقافته", "برمجة بايثون للمبتدئين",
               "الذكاء الاصطناعي والتعلم الذاتي", "الزراعة في السودان", "الصحة العامة والتغذية",
               "اللغة العربية وقواعدها", "صناعة المواقع والتطبيقات"]
CRAWL_BATCH = 8
CRAWL_QUEUE_CAP = 300

def _norm_url(url):
    url = html.unescape((url or "").strip()).split("#")[0]
    if not re.match(r"https?://[^\s/]+", url):
        return None
    parts = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit((parts.scheme, parts.netloc,
        urllib.parse.quote(parts.path), parts.query, ""))
    return url.rstrip("/") or url

def _page_title(page, url):
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
    title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip() if m else ""
    return title[:140] or urllib.parse.urlparse(url).netloc

def _page_text(page):
    body = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header).*?</\1>", " ", page)
    body = html.unescape(re.sub(r"(?s)<[^>]+>", " ", body))
    return re.sub(r"\s+", " ", body).strip()

def _extract_links(page, base):
    host = urllib.parse.urlparse(base).netloc
    same, other, seen = [], [], set()
    for m in re.finditer(r'href=["\']([^"\']+)["\']', page, re.I):
        href = html.unescape(m.group(1)).strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#", "data:")):
            continue
        url = _norm_url(urllib.parse.urljoin(base, href))
        if not url or url == _norm_url(base) or url in seen:
            continue
        if re.search(r"\.(png|jpe?g|gif|svg|ico|css|js|pdf|zip|mp4|mp3)(\?|$)", url, re.I):
            continue
        seen.add(url)
        (same if urllib.parse.urlparse(url).netloc == host else other).append(url)
    return (same + other)[:60]

# --- instant Q&A learning: question+answer pairs from anything it finds ---
GREETINGS = ["كيفك", "كيف حالك", "صباح الخير", "مساء الخير", "أهلًا", "اهلا", "مرحبًا", "مرحبا",
             "السلام عليكم", "هلا", "يا هلا", "صباح النور", "مساء النور"]
def _clean_qa(q, a):
    q = re.sub(r"\s+", " ", (q or "")).strip(" -–—:：")
    a = re.sub(r"\s+", " ", (a or "")).strip()
    if 3 <= len(q) <= 200 and 3 <= len(a) <= 600 and q.lower() != a.lower():
        return q, a
    return None
def extract_qa(page_html, text):
    """Extract (question, answer) pairs instantly from a page: FAQ blocks,
    question sentences + following answer, headings + following text,
    and dialogue/greeting patterns like «كيفك، صباح الخير»."""
    pairs, seen = [], set()
    def add(q, a):
        got = _clean_qa(q, a)
        if got and got[0].lower() not in seen and len(pairs) < 12:
            seen.add(got[0].lower()); pairs.append(got)
    # FAQ markers: س:/سؤال: ... ج:/الجواب: / Q: ... A:
    for m in re.finditer(r"(?:س|سؤال|Q)\s*[:：]\s*(.+?)\s*(?:ج|الجواب|الإجابة|A)\s*[:：]\s*(.+?)(?=(?:س|سؤال|Q)\s*[:：]|$)", text, re.S):
        add(m.group(1), m.group(2)[:500])
    # Headings + following paragraph text
    for m in re.finditer(r"(?is)<h[1-6][^>]*>(.*?)</h[1-6]>(.*?)(?=<h[1-6]|$)", page_html or ""):
        head = _page_text(m.group(1)); body = _page_text(m.group(2))
        if head and len(body) >= 30:
            add(head if head.endswith(("؟", "?")) else f"شنو {head}؟", summarize(body, 2))
    # Question sentences + next sentences as answer
    sentences = [x.strip() for x in re.split(r"(?<=[.!؟?])\s+", text) if x.strip()]
    for i, sent in enumerate(sentences):
        if sent.endswith(("؟", "?")) and 8 <= len(sent) <= 180 and i + 1 < len(sentences):
            add(sent, " ".join(sentences[i+1:i+3]))
    # Dialogue / greetings: learn the greeting and the reply/context around it
    for g in GREETINGS:
        gm = re.search(r"(?<![\w\u0600-\u06FF])" + re.escape(g) + r"(?![\w\u0600-\u06FF])", text)
        idx = gm.start() if gm else -1
        if idx >= 0:
            ctx = text[max(0, idx-40):idx+220]
            reply = next((r for r in ("صباح النور", "مساء النور", "الحمد لله", "تمام", "بخير", "وعليكم السلام")
                          if r in ctx and r != g), "")
            add(g + "؟" if g in ("كيفك", "كيف حالك") else g,
                (reply + " — " if reply else "") + ctx.strip())
    return pairs
def learn_qa(con, pairs, url):
    learned = 0
    for q, a in pairs:
        cur = con.execute("INSERT OR IGNORE INTO qa_pairs(question,answer,source,created_at) VALUES(?,?,?,?)",
                          (q, a, url, now()))
        learned += cur.rowcount
    return learned
def match_qa(con, text):
    """Instant recall: match the owner's question to a learned Q&A pair."""
    norm = re.sub(r"[؟?!.،,]", "", text.lower()).strip()
    words = {w for w in re.findall(r"[\w\u0600-\u06FF]+", norm) if len(w) > 2}
    best, best_score = None, 0
    for r in con.execute("SELECT * FROM qa_pairs ORDER BY id DESC LIMIT 500"):
        qn = re.sub(r"[؟?!.،,]", "", r["question"].lower()).strip()
        if norm and (norm == qn or norm in qn or qn in norm):
            score = 100
        else:
            qw = {w for w in re.findall(r"[\w\u0600-\u06FF]+", qn) if len(w) > 2}
            score = int(100 * len(words & qw) / max(1, len(qw))) if qw else 0
        if score > best_score:
            best, best_score = r, score
    return (best, best_score) if best_score >= 60 else (None, best_score)


def _learn_facts(con, text, url):
    learned = 0
    sentences = [x.strip() for x in re.split(r"(?<=[.!؟?])\s+", text)
                 if 40 <= len(x.strip()) <= 260]
    for sent in sentences[:14]:
        if learned >= 3:
            break
        if con.execute("SELECT 1 FROM facts WHERE text=?", (sent,)).fetchone():
            continue
        con.execute("INSERT INTO facts(text,source,created_at) VALUES(?,?,?)", (sent, url, now()))
        learned += 1
    return learned

def _queue_links(con, job_id, links, depth, parent):
    total = con.execute("SELECT COUNT(*) c FROM crawl_queue WHERE job_id=?", (job_id,)).fetchone()["c"]
    added = 0
    for url in links:
        if total + added >= CRAWL_QUEUE_CAP:
            break
        cur = con.execute("INSERT OR IGNORE INTO crawl_queue(job_id,url,depth,parent_url,created_at) VALUES(?,?,?,?,?)",
                          (job_id, url, depth, parent, now()))
        added += cur.rowcount
    return added

def crawl_state(con, job_id):
    job = con.execute("SELECT * FROM crawl_jobs WHERE id=?", (job_id,)).fetchone()
    if not job:
        return {"error": "مهمة تعلم غير موجودة"}
    path = [dict(r) for r in con.execute(
        "SELECT url,depth,parent_url,status,title,summary,learned FROM crawl_queue WHERE job_id=? "
        "AND status IN ('done','failed') ORDER BY depth,id", (job_id,))]
    queued = con.execute("SELECT COUNT(*) c, MIN(depth) d FROM crawl_queue WHERE job_id=? AND status='queued'",
                         (job_id,)).fetchone()
    jd = dict(job)
    jd["pages_per_min"] = round(jd.get("batch_pages", 0) * 60000 / jd["batch_ms"], 1) if jd.get("batch_ms") else 0
    jd["kb_learned"] = round(jd.get("bytes_learned", 0) / 1024, 1)
    return {"ok": True, "job": jd, "path": path,
            "queued": queued["c"], "next_depth": queued["d"],
            "ask_deeper": job["status"] == "awaiting",
            "prompt": "هل تريده أن يتعمق أكثر؟" if job["status"] == "awaiting" else ""}

def process_crawl_batch(con, job_id):
    """One bounded batch, fetched in parallel: up to CRAWL_BATCH pages at the
    shallowest queued depth, learning facts + Q&A pairs instantly from each,
    then pause and ask the owner whether to go deeper. Speed is measured and
    shown honestly (pages/min, items, KB) — no invented throughput."""
    settings = get_settings(con)
    if not settings.get("learn_links", True) or not settings.get("read_pages", True):
        con.execute("UPDATE crawl_jobs SET status='stopped', note=?, updated_at=? WHERE id=?",
                    ("مفتاح التعلم من الروابط أو قراءة الصفحات مقفل من إعدادات المالك.", now(), job_id))
        con.commit(); return crawl_state(con, job_id)
    row = con.execute("SELECT MIN(depth) d FROM crawl_queue WHERE job_id=? AND status='queued'",
                      (job_id,)).fetchone()
    if row["d"] is None:
        con.execute("UPDATE crawl_jobs SET status='done', updated_at=? WHERE id=?", (now(), job_id))
        con.commit(); return crawl_state(con, job_id)
    depth = row["d"]
    batch = con.execute("SELECT * FROM crawl_queue WHERE job_id=? AND status='queued' AND depth=? ORDER BY id LIMIT ?",
                        (job_id, depth, CRAWL_BATCH)).fetchall()
    def fetch_one(item):
        try:
            page = fetch(item["url"], timeout=12)
            return item, page, None
        except Exception as e:
            return item, None, e
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=min(8, len(batch))) as pool:
        results = list(pool.map(fetch_one, batch))
    for item, page, err in results:
        url = item["url"]
        try:
            if err: raise err
            title, text = _page_title(page, url), _page_text(page)
            if len(text) < 80:
                raise ValueError("محتوى قليل، غالبًا الصفحة تحتاج جافاسكربت")
            learned = qa = 0
            if settings.get("auto_learn", True):
                learned = _learn_facts(con, text, url)
                qa = learn_qa(con, extract_qa(page, text), url)
            summary = summarize(text, 2)[:300]
            con.execute("UPDATE crawl_queue SET status='done', title=?, summary=?, learned=? WHERE id=?",
                        (title, summary, learned + qa, item["id"]))
            _queue_links(con, job_id, _extract_links(page, url), depth + 1, url)
            con.execute("UPDATE crawl_jobs SET visited=visited+1, learned=learned+?, qa_learned=qa_learned+?, "
                        "bytes_learned=bytes_learned+?, depth_reached=MAX(depth_reached,?), updated_at=? WHERE id=?",
                        (learned + qa, qa, len(page.encode("utf-8", "ignore")), depth, now(), job_id))
        except Exception as e:
            con.execute("UPDATE crawl_queue SET status='failed', title=?, summary=? WHERE id=?",
                        (urllib.parse.urlparse(url).netloc, f"ما قدرت أقرأها: {e}", item["id"]))
            con.execute("UPDATE crawl_jobs SET visited=visited+1, depth_reached=MAX(depth_reached,?), updated_at=? WHERE id=?",
                        (depth, now(), job_id))
        con.commit()
    elapsed_ms = max(1, int((time.time() - t0) * 1000))
    con.execute("UPDATE crawl_jobs SET batch_pages=?, batch_ms=? WHERE id=?", (len(batch), elapsed_ms, job_id))
    remaining = con.execute("SELECT COUNT(*) c FROM crawl_queue WHERE job_id=? AND status='queued'",
                            (job_id,)).fetchone()["c"]
    con.execute("UPDATE crawl_jobs SET status=?, updated_at=? WHERE id=?",
                ("awaiting" if remaining else "done", now(), job_id))
    con.commit()
    return crawl_state(con, job_id)

def start_crawl(con, seed_input, kind="owner"):
    seed_input = (seed_input or "").strip()
    if not seed_input:
        return {"error": "أرسل رابط موقع أو موضوعًا أبحث عنه في كل مكان."}
    if any(h in seed_input.lower() for h in HARMFUL):
        return {"error": "ما بقدر أتعلم من طلب ضار يا وائل. الحد الثابت: صفحات عامة بس، بدون تجاوز تسجيل دخول."}
    settings = get_settings(con)
    if not settings.get("learn_links", True):
        return {"error": "التعلم من الروابط مقفل من إعداداتك يا وائل. افتح مفتاح «التعلم من الروابط»."}
    m = re.search(r"https?://\S+", seed_input)
    seeds = []
    if m:
        u = _norm_url(m.group(0))
        if u: seeds = [(u, "رابط أرسله المالك")]
    else:
        if not settings.get("search", True):
            return {"error": "بحث الويب مقفل من إعداداتك يا وائل، فما بقدر أبحث عن الموضوع. افتح مفتاح «بحث الويب» أو أرسل رابطًا مباشرًا."}
        seeds = [(r["url"], "نتيجة بحث: " + r["title"]) for r in web_search(seed_input, 5) if _norm_url(r["url"])]
        if not seeds:
            return {"error": "بحثت في المصادر العامة وما لقيت نتائج للموضوع ده هسي. جرّب صياغة تانية أو أرسل رابطًا."}
    cur = con.execute("INSERT INTO crawl_jobs(seed,kind,status,created_at,updated_at) VALUES(?,?,'running',?,?)",
                      (seed_input[:300], kind, now(), now()))
    job_id = cur.lastrowid
    for url, parent in seeds:
        con.execute("INSERT OR IGNORE INTO crawl_queue(job_id,url,depth,parent_url,created_at) VALUES(?,?,0,?,?)",
                    (job_id, url, parent, now()))
    con.commit()
    return process_crawl_batch(con, job_id)

def deepen_crawl(con, job_id, deeper):
    job = con.execute("SELECT * FROM crawl_jobs WHERE id=?", (job_id,)).fetchone()
    if not job:
        return {"error": "مهمة تعلم غير موجودة"}
    if not deeper:
        con.execute("UPDATE crawl_jobs SET status='stopped', note=?, updated_at=? WHERE id=?",
                    ("المالك قال لا، وقفنا هنا. القائمة محفوظة وتقدر تكمل لاحقًا.", now(), job_id))
        con.commit(); return crawl_state(con, job_id)
    con.execute("UPDATE crawl_jobs SET status='running', updated_at=? WHERE id=?", (now(), job_id))
    con.commit()
    return process_crawl_batch(con, job_id)

def autonomous_learn(con):
    """Pick a topic itself from memory gaps, search everywhere, start learning."""
    settings = get_settings(con)
    if not settings.get("auto_learn", True):
        return {"error": "التعلم التلقائي مقفل من إعداداتك يا وائل. افتح مفتاح «التعلم التلقائي»."}
    facts_text = " ".join(r["text"] for r in con.execute("SELECT text FROM facts"))
    scored = sorted(AUTO_TOPICS, key=lambda t: sum(facts_text.count(w) for w in t.split() if len(w) > 3))
    topic = scored[0]
    result = start_crawl(con, topic, kind="auto")
    if result.get("ok"):
        result["auto_topic"] = topic
        result["why"] = f"اخترت بنفسي موضوع «{topic}» لأنه الأقل في ذاكرتي، وبحثت عنه في كل مكان وبدأت أتعلم من النتائج."
        con.execute("INSERT INTO lessons(text,source,created_at) VALUES(?,?,?)",
                    (f"تعلمت تلقائيًا: اخترت موضوع «{topic}» لفجوة في الذاكرة وبدأت بحثًا عميقًا فيه.", "auto", now()))
        con.commit()
    return result

def crawl_jobs_state(con):
    out = []
    for job in con.execute("SELECT * FROM crawl_jobs ORDER BY id DESC LIMIT 5"):
        out.append(crawl_state(con, job["id"]))
    return out


UI = r"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>وكيل نور — Noor Agent</title>
<style>
:root{--bg:#070d1d;--panel:#101a33;--panel2:#16223f;--accent:#e8c84a;--accent2:#c9a227;--text:#f5edd2;--muted:#a9b4d0;--line:#26355e;--ok:#3ecf8e;--bad:#ff7a7a}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:radial-gradient(1200px 500px at 50% -100px,#1a2a52,var(--bg));color:var(--text);padding-bottom:120px}
header{padding:10px 12px 8px;background:linear-gradient(180deg,#131f3d,#0d1730);border-bottom:2px solid var(--accent2);position:sticky;top:0;z-index:5}
.brand{display:flex;align-items:center;gap:12px;max-width:860px;margin:auto}
.logo{width:38px;height:38px;border-radius:14px;background:linear-gradient(135deg,var(--accent),#8a6d14);display:flex;align-items:center;justify-content:center;font-size:24px;color:#14100a;font-weight:900;flex:none}
h1{margin:0;font-size:17px;white-space:nowrap;color:var(--accent)} .sub{color:var(--muted);font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.status{margin-inline-start:auto;text-align:center;background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:6px 12px;font-size:12px;color:var(--muted)}
.status b{color:var(--ok);font-size:14px}
main{padding:12px 12px 30px;max-width:860px;margin:auto}
section{display:none;animation:fade .18s ease}section.on{display:block}
@keyframes fade{from{opacity:0;transform:translateY(4px)}to{opacity:1}}
.card{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);border-radius:16px;padding:13px;margin:10px 0;white-space:pre-wrap;word-break:break-word;box-shadow:0 4px 18px rgba(0,0,0,.25)}
.card h3{margin:0 0 6px;color:var(--accent);font-size:16px}
textarea,input,select{width:100%;padding:12px;border-radius:12px;border:1px solid var(--line);background:#0a1428;color:#fff;margin:6px 0;font-size:16px}
textarea:focus,input:focus{outline:2px solid var(--accent2)}
button.act{background:linear-gradient(180deg,var(--accent),var(--accent2));color:#14100a;border:0;border-radius:12px;padding:12px 20px;font-weight:800;margin:4px 2px;font-size:15px;cursor:pointer}
button.alt{background:#1d2c52;color:var(--text);border:1px solid var(--accent2);border-radius:12px;padding:9px 13px;margin:4px 2px;cursor:pointer}
button:disabled{opacity:.55}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.small{color:var(--muted);font-size:13px}.badge{display:inline-block;background:#1d2c52;border:1px solid var(--line);border-radius:999px;padding:2px 10px;font-size:12px;color:var(--muted)}
.badge.ok{color:var(--ok);border-color:var(--ok)}.badge.bad{color:var(--bad);border-color:var(--bad)}
a{color:#7db4ff}.switch{width:54px;height:30px;flex:none;accent-color:var(--accent2)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}
.tool textarea{rows:2}.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:10px 0}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:10px;text-align:center}
.stat b{display:block;font-size:20px;color:var(--accent)}.stat span{font-size:12px;color:var(--muted)}
.empty{text-align:center;color:var(--muted);padding:22px 10px}
.filecard{padding:10px 12px;margin:8px 0;white-space:normal}
.filetop{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.filetop b{direction:ltr;unicode-bidi:embed;font-size:15px;word-break:break-all}
.filemeta{color:var(--muted);font-size:12px}
.filebtns{display:flex;gap:6px;margin-top:8px}
.filebtns button,.filebtns a{flex:1}
.filebtns button{width:100%;margin:0;padding:8px 4px;font-size:13px}
.pathnode{border-inline-start:3px solid var(--accent2);margin:6px 0;padding:8px 10px;background:var(--panel);border-radius:0 12px 12px 0;white-space:normal}
.pathnode .pt{font-weight:700}.pathnode .pu{direction:ltr;unicode-bidi:embed;font-size:11px;color:#7db4ff;word-break:break-all}
.promptcard{border:2px solid var(--accent);text-align:center}.promptcard h3{font-size:20px}
nav.tabs{position:fixed;bottom:0;right:0;left:0;background:rgba(10,18,38,.97);border-top:2px solid var(--accent2);display:flex;z-index:10;padding-bottom:env(safe-area-inset-bottom)}
nav.tabs button{flex:1;background:none;border:0;color:var(--muted);padding:10px 2px 8px;font-size:12px;cursor:pointer}
nav.tabs button .ic{display:block;font-size:20px;margin-bottom:2px}
nav.tabs button.on{color:var(--accent);font-weight:800}
#toast{position:fixed;bottom:96px;right:50%;transform:translateX(50%) translateY(20px);background:#1d2c52;color:var(--text);border:1px solid var(--accent2);border-radius:12px;padding:10px 18px;opacity:0;pointer-events:none;transition:.25s;z-index:20;max-width:92vw;text-align:center}
#toast.show{opacity:1;transform:translateX(50%)}
.spin{display:inline-block;width:16px;height:16px;border:3px solid var(--line);border-top-color:var(--accent);border-radius:50%;animation:sp .7s linear infinite;vertical-align:-3px}
@keyframes sp{to{transform:rotate(360deg)}}
@media(max-width:520px){.stats{grid-template-columns:repeat(2,1fr)}h1{font-size:18px}}
</style></head><body>
<header><div class="brand"><div class="logo">ن</div>
<div><h1>وكيل نور — Noor Agent</h1><div class="sub">مفتوح المصدر · تعلم دائم · الحدود بيدك من الإعدادات</div></div>
<div class="status"><b id="st-online">● شغال</b><br><span id="st-counts">…</span></div></div></header>
<main>
<section id="chat" class="on">
<div class="stats" id="dash"></div><div id="brainmode"></div>
<textarea id="task" rows="3" placeholder="اكتب طلبك يا وائل… مثال: احسب 125*8 · ترجم: صباح الخير · 5 km mile · لخص: …"></textarea>
<button class="act" id="runbtn" onclick="runTask()">نفّذ</button><div id="out"></div>
<h3>سجل المهام</h3><input id="taskq" placeholder="ابحث في المهام…" oninput="render()"><div id="tasks"></div></section>
<section id="tools"><div class="card">دي أدواتي الحقيقية. كل أداة بتشتغل فعليًا، وبتتسجل في السجل، وعدد مرات استخدامها ونجاحها ظاهر. المفتاح المقفول من إعداداتك بيوقف أداته.</div>
<div class="grid" id="toolgrid"></div><h3>سجل تنفيذ الأدوات</h3><div id="toollog"></div></section>
<section id="memory">
<input id="fact" placeholder="علّم الوكيل حقيقة جديدة…"><button class="act" onclick="addFact()">علّمه</button>
<input id="memq" placeholder="ابحث في الذاكرة (حقائق، دروس، ملاحظات)…" oninput="render()">
<h3>الحقائق</h3><div id="facts"></div><h3>الدروس</h3><div id="lessons"></div>
<h3>أسئلة وأجوبة اتعلمتها</h3><div id="qalist"></div><h3>الملاحظات</h3><div id="notes"></div></section>
<section id="learn">
<div class="card"><h3>🕸️ التعلم العميق — يبحث في كل مكان ويتعمق</h3>
أرسل رابط موقع أو أي موضوع: لو موضوع، ببحث عنه في كل مكان أول، وبعدها أدخل الروابط مستوى ورا مستوى وأتعلم من كل صفحة عامة، وأرسم ليك <b>خط التعلم</b> من موقع لموقع. بعد كل مستوى بسألك: <b>هل تريده أن يتعمق أكثر؟</b> قول نعم أكمل أعمق، أو لا أوقف. القائمة محفوظة وتكمل حتى لو قفلت الموقع. صفحات عامة بس، بدون تجاوز تسجيل دخول.</div>
<input id="crawlinput" placeholder="رابط موقع https://… أو موضوع أبحث عنه وأتعلم منه">
<button class="act" id="crawlbtn" onclick="startCrawl()">ابحث وتعلّم وتعمّق</button>
<button class="alt" id="autobtn" onclick="autoLearn()">🤖 تعلّم بنفسك تلقائيًا</button>
<div id="crawlout"></div>
<h3>خط التعلم</h3><div id="crawlpath"></div></section>
<section id="files">
<div class="card">من هنا تعدّل أي شيء من داخل نفس الموقع يا وائل: <b>ملفات النظام</b> كلها (server.py وإعدادات الاستضافة وseed_files) و<b>ملفاتك</b> الانت ضفتها. افتح أي ملف وعدّلو واحفظ، أو أعد تسميتو، أو احذفو، أو نزّلو. قبل أي كتابة فوق ملف بتتعمل نسخة احتياطية تلقائيًا وتقدر تسترجعها من تحت.<br>
<span class="small">ملحوظة صريحة: تعديل server.py بيشتغل بعد إعادة تشغيل/نشر الخدمة على الاستضافة، وباقي الملفات أثرها فوري. ملفات الإقلاع الحرجة حذفها أو إعادة تسميتها بيطلب تأكيد صريح منك.</span></div>
<input id="fname" placeholder="اسم الملف الجديد… مثال: skills.py">
<select id="fgroup"><option value="mine">ملفاتي</option><option value="system">ملفات النظام</option></select>
<textarea id="fcontent" rows="6" placeholder="محتوى الملف…"></textarea>
<button class="act" onclick="addFile()">أضف الملف بنفسي</button>
<label class="alt" style="display:inline-block;padding:9px 13px;border-radius:12px;cursor:pointer">ارفع ملف من تلفوني
<input type="file" id="upload" style="display:none"></label>
<div id="filemsg" class="small"></div>
<input id="fileq" placeholder="ابحث في الملفات…" oninput="render()">
<h3>⚙️ ملفات النظام</h3><div id="sysfilelist"></div>
<h3>📁 ملفاتي</h3><div id="filelist"></div>
<div id="editor"></div>
<h3>النسخ الاحتياطية</h3><div id="backuplist"></div>
<h3>سجل الملفات</h3><div id="filelog"></div></section>
<section id="settings">
<div class="card"><h3>🧠 اربط عقل ذكاء — عشان أبقى قوي جدًا</h3>
<div id="llmstatus" class="small"></div>
الخطوات بيدك: ١) اختر مزوّدًا تحت (الطبقات المجانية محتاجة مفتاحك المجاني انت من موقع المزوّد). ٢) الصق مفتاحك هنا داخل إعدادات موقعك بس — ما ترسلو في أي محادثة. ٣) اضغط حفظ. المفتاح بيتحفظ في قاعدة بيانات خادمك، وما بيظهر تاني أبدًا ولا بيتسجل في السجلات.
<div class="small">تنبيه صريح: موقعك رابطه عام، فما تشارك الرابط بعد ربط المفتاح لأنو أي زول يفتح الرابط يقدر يستعمل الموقع وإعداداته.</div>
<div id="llmpresets"></div>
<input id="llmbase" placeholder="رابط العقل https://…/v1">
<input id="llmmodel" placeholder="اسم النموذج">
<input id="llmkey" type="password" placeholder="مفتاحك (بيتحفظ وما بيظهر تاني)" autocomplete="off">
<button class="act" onclick="saveLlm()">احفظ واربط العقل</button>
<button class="alt" onclick="clearLlmKey()">امسح المفتاح</button>
<div id="llmmsg" class="small"></div></div>
<div id="setlist"></div>
<div class="card">الحد الثابت الما بيتلغي من الإعدادات: لا تجاوز تسجيل دخول، لا تنفيذ ضار أو غير قانوني، ولا كلمات سر أو رموز تحقق في المحادثة. غير كده المفاتيح كلها بيدك تفتحها وتقفلها.</div>
<h3>سجل تغييرات الإعدادات</h3><div id="setlog"></div></section>
</main>
<nav class="tabs">
<button data-t="chat" class="on"><span class="ic">💬</span>المحادثة</button>
<button data-t="tools"><span class="ic">🧰</span>الأدوات</button>
<button data-t="memory"><span class="ic">🧠</span>الذاكرة</button>
<button data-t="learn"><span class="ic">🕸️</span>التعلم</button>
<button data-t="files"><span class="ic">📁</span>الملفات</button>
<button data-t="settings"><span class="ic">⚙️</span>الإعدادات</button>
</nav><div id="toast"></div><script>
const $=id=>document.getElementById(id);let S=null;
document.querySelectorAll('nav.tabs button').forEach(b=>b.onclick=()=>{
 document.querySelectorAll('nav.tabs button').forEach(x=>x.classList.remove('on'));b.classList.add('on');
 document.querySelectorAll('section').forEach(s=>s.classList.remove('on'));$(b.dataset.t).classList.add('on');
 window.scrollTo({top:0,behavior:'smooth'});});
async function api(path,method='GET',body){const r=await fetch(path,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});return r.json();}
function esc(s){return String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
const MONTHS=['يناير','فبراير','مارس','أبريل','مايو','يونيو','يوليو','أغسطس','سبتمبر','أكتوبر','نوفمبر','ديسمبر'];
function fmtDate(v){if(!v)return '';const d=new Date(v);if(isNaN(d))return String(v).slice(0,10);
 return d.getDate()+' '+MONTHS[d.getMonth()]+' '+d.getFullYear();}
let toastTimer;function toast(msg){const t=$('toast');t.textContent=msg;t.classList.add('show');
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove('show'),2600);}
const match=(q,...fields)=>!q||fields.join(' ').toLowerCase().includes(q.toLowerCase());
function empty(msg){return `<div class="card empty">${msg}</div>`;}
function render(){if(!S)return;const s=S;
 const nfiles=s.files.system.length+s.files.mine.length;
 $('st-counts').textContent=`${s.tasks.length} مهمة · ${s.facts.length} حقيقة · ${nfiles} ملف`;
 const wins=s.skills.reduce((a,k)=>a+k.wins,0),uses=s.skills.reduce((a,k)=>a+k.uses,0);
 $('dash').innerHTML=[[s.tasks.length,'مهمة'],[s.facts.length+s.lessons.length,'ذاكرة'],[nfiles,'ملف داخل النظام'],[uses?Math.round(wins/uses*100)+'%':'—','نجاح الأدوات']]
  .map(([v,l])=>`<div class="stat"><b>${v}</b><span>${l}</span></div>`).join('');
 const tq=$('taskq').value.trim();
 $('tasks').innerHTML=s.tasks.filter(t=>match(tq,t.request,t.answer)).map(t=>`<div class="card"><b>${esc(t.request)}</b>\n${esc(t.answer)}\n<span class="badge ${t.status==='blocked'?'bad':'ok'}">${esc(t.status)} · ${t.score}/100</span> <span class="small">${fmtDate(t.created_at)}</span></div>`).join('')||empty('لسه ما في مهام مطابقة.');
 $('toolgrid').innerHTML=s.skills.map(k=>`<div class="card tool"><h3>${esc(k.label)}</h3>
  <div class="small">${esc(k.descr)}</div>
  <div style="margin:6px 0"><span class="badge">استُخدمت ${k.uses}</span> <span class="badge ok">نجحت ${k.wins}</span>
  ${k.last_used_at?`<span class="badge">آخر مرة ${fmtDate(k.last_used_at)}</span>`:''}</div>
  <textarea id="tool-${k.name}" rows="2" placeholder="${esc(k.hint||'')}"></textarea>
  <button class="act" onclick="runTool('${k.name}')">شغّل</button><div id="toolout-${k.name}"></div></div>`).join('');
 $('toollog').innerHTML=s.tool_log.map(l=>`<div class="card"><span class="badge ${l.ok?'ok':'bad'}">${l.ok?'نجح':'ما نجح'}</span> <b>${esc(l.label||l.tool)}</b> <span class="small">${esc(l.detail)} · ${fmtDate(l.created_at)}</span></div>`).join('')||empty('لسه ما اتنفذت أدوات.');
 const mq=$('memq').value.trim();
 $('facts').innerHTML=s.facts.filter(f=>match(mq,f.text)).map(f=>`<div class="card">${esc(f.text)} <span class="small">(${esc(f.source)})</span></div>`).join('')||empty('ما في حقائق مطابقة.');
 $('lessons').innerHTML=s.lessons.filter(f=>match(mq,f.text)).map(f=>`<div class="card">${esc(f.text)}</div>`).join('')||empty('ما في دروس مطابقة.');
 $('qalist').innerHTML=(s.qa||[]).filter(q=>match(mq,q.question,q.answer)).map(q=>`<div class="card"><b>س: ${esc(q.question)}</b>\nج: ${esc(q.answer)} <span class="small">(${esc(q.source)})</span></div>`).join('')||empty('لسه ما اتعلمت أسئلة وأجوبة؛ روح قسم التعلم وخليني أدخل مواقع.');
 $('notes').innerHTML=s.notes.filter(f=>match(mq,f.text)).map(f=>`<div class="card">${esc(f.text)}</div>`).join('')||empty('ما في ملاحظات.');
 const fq=$('fileq').value.trim();
 const frow=f=>`<div class="card filecard"><div class="filetop"><b>${esc(f.path)}</b>${f.critical?' <span class="badge bad">إقلاع حرج</span>':''}</div>
 <div class="filemeta">${f.size} بايت · ${fmtDate(f.updated_at)}</div>
 <div class="filebtns"><button class="alt" onclick="openFile('${esc(f.id)}')">افتح وعدّل</button>
 <a href="/api/files/download?id=${encodeURIComponent(f.id)}"><button class="alt">نزّل</button></a>
 <button class="alt" onclick="delFile('${esc(f.id)}',${f.critical})">احذف</button></div></div>`;
 $('sysfilelist').innerHTML=s.files.system.filter(f=>match(fq,f.path)).map(frow).join('')||empty('ما في ملفات نظام مطابقة.');
 $('filelist').innerHTML=s.files.mine.filter(f=>match(fq,f.path)).map(frow).join('')||empty('لسه ما ضفت ملفات من عندك، أو ما في مطابقة.');
 $('backuplist').innerHTML=(s.backups||[]).map(b=>`<div class="card filecard"><div class="filetop"><b>${esc(b.file_id)}</b></div><div class="filemeta">${b.size} بايت · ${fmtDate(b.created_at)}</div><div class="filebtns">
 <button class="alt" onclick="restoreBackup('${esc(b.backup)}')">استرجع</button></div></div>`).join('')||empty('لسه ما في نسخ احتياطية؛ بتتعمل تلقائيًا قبل أي تعديل أو حذف.');
 $('filelog').innerHTML=s.file_log.map(l=>`<div class="card">${esc(l.change)} <span class="small">${fmtDate(l.created_at)}</span></div>`).join('')||empty('سجل الملفات فاضي.');
 renderCrawl(s.crawls||[]); renderLlm(s.llm||{});

 $('setlist').innerHTML=Object.entries(s.setting_labels).map(([k,label])=>`<div class="card row"><span>${esc(label)}</span>
 <input type="checkbox" class="switch" ${s.settings[k]?'checked':''} onchange="toggleSet('${k}',this.checked)"></div>`).join('');
 $('setlog').innerHTML=s.settings_log.map(l=>`<div class="card">${esc(l.change)} <span class="small">${fmtDate(l.created_at)}</span></div>`).join('')||empty('ما غيرت أي إعداد لسه.');}
async function load(){try{S=await api('/api/state');render();}
 catch(e){$('st-online').textContent='● منقطع';$('st-online').style.color='var(--bad)';toast('ما قدرت أوصل للخادم');}}
async function runTask(){const t=$('task').value.trim();if(!t)return toast('اكتب طلبك أول');
 $('runbtn').disabled=true;$('out').innerHTML='<div class="card"><span class="spin"></span> بينفذ…</div>';
 try{const r=await api('/api/task','POST',{text:t});
 $('out').innerHTML=`<div class="card">${esc(r.answer)}\n<span class="badge ${r.status==='blocked'?'bad':'ok'}">${esc(r.status)} · ${r.score}/100</span></div>`;
 toast(r.status==='blocked'?'اتوقف عند حد من حدودك':'تم التنفيذ');}finally{$('runbtn').disabled=false;load();}}
async function runTool(name){const t=$('tool-'+name).value.trim();
 $('toolout-'+name).innerHTML='<div class="small"><span class="spin"></span> بيشتغل…</div>';
 const r=await api('/api/tool','POST',{tool:name,text:t});
 $('toolout-'+name).innerHTML=`<div class="card">${esc(r.answer)}\n<span class="badge ${r.status==='blocked'?'bad':'ok'}">${esc(r.status)} · ${r.score}/100</span></div>`;
 toast(r.status==='blocked'?'الأداة مقفولة من إعداداتك':'خلصت الأداة');load();}
async function addFact(){const t=$('fact').value.trim();if(!t)return toast('اكتب الحقيقة أول');
 await api('/api/fact','POST',{text:t});$('fact').value='';toast('اتعلمتها وحفظتها');load();}
async function addFile(){const r=await api('/api/files','POST',{name:$('fname').value,content:$('fcontent').value,group:$('fgroup').value});
 $('filemsg').textContent=r.message||r.error||'';toast(r.message||r.error||'');
 if(r.ok){$('fname').value='';$('fcontent').value='';}load();}
$('upload').onchange=async e=>{const f=e.target.files[0];if(!f)return;
 if(f.size>200000){toast('الملف أكبر من 200KB');return;}
 const text=await f.text();const r=await api('/api/files','POST',{name:f.name,content:text});
 $('filemsg').textContent=r.message||r.error||'';toast(r.message||r.error||'');load();};
async function openFile(id){const r=await api('/api/files/view?id='+encodeURIComponent(id));
 if(r.error)return toast(r.error);
 $('editor').innerHTML=`<div class="card"><b>تعديل: ${esc(id)}</b>${r.critical?' <span class="badge bad">ملف إقلاع حرج</span>':''}
 <div class="small">قبل الحفظ بتتعمل نسخة احتياطية تلقائيًا.${id==='system:server.py'?' تعديل server.py بيشتغل بعد إعادة تشغيل/نشر الخدمة.':''}</div>
 <input id="newname" value="${esc(r.name)}"><textarea id="editcontent" rows="16">${esc(r.content)}</textarea>
 <button class="act" onclick="saveFile('${esc(id)}',${!!r.critical})">احفظ التعديل</button></div>`;
 $('editor').scrollIntoView({behavior:'smooth'});}
async function saveFile(id,critical){const nn=$('newname').value.trim();
 const renamed=nn&&!id.endsWith(':'+nn)&&!id.endsWith('/'+nn);
 if(critical&&renamed&&!confirm('ده ملف إقلاع حرج. متأكد تعيد تسميتو؟ ممكن الموقع ما يقلع بعد إعادة النشر.'))return;
 const r=await api('/api/files','PUT',{id,new_name:nn,content:$('editcontent').value,confirm:!!(critical&&renamed)});
 $('filemsg').textContent=r.message||r.error||'';toast(r.message||r.error||'');
 if(r.ok)$('editor').innerHTML='';load();}
async function delFile(id,critical){
 if(!confirm('تحذف '+id+'؟ بتتعمل نسخة احتياطية قبل الحذف وتقدر تسترجعها.'))return;
 if(critical&&!confirm('تأكيد صريح: ده ملف إقلاع حرج، حذفو ممكن يوقف الموقع عند إعادة التشغيل/النشر. متأكد؟'))return;
 const r=await api('/api/files','DELETE',{id,confirm:!!critical});
 $('filemsg').textContent=r.message||r.error||'';toast(r.message||r.error||'');load();}
async function restoreBackup(backup){
 if(!confirm('تسترجع النسخة الاحتياطية دي فوق الملف الحالي؟ الحالي برضو بيتحفظ نسخة قبل الاسترجاع.'))return;
 const r=await api('/api/files/restore','POST',{backup});
 $('filemsg').textContent=r.message||r.error||'';toast(r.message||r.error||'');load();}
async function toggleSet(k,v){await api('/api/settings','POST',{key:k,value:v});
 toast(v?'اتفتح المفتاح بيدك':'اتقفل المفتاح بيدك');load();}
function crawlCard(c){
 if(!c||!c.job)return '';
 const j=c.job;
 const statusAr={awaiting:'منتظر قرارك',done:'خلص',stopped:'واقف',running:'بيتعلم'}[j.status]||j.status;
 let h=`<div class="card"><b>${esc(j.seed)}</b> <span class="badge">${j.kind==='auto'?'تعلم تلقائي':'بطلبك'}</span>
 <span class="badge ${j.status==='awaiting'?'ok':''}">${statusAr}</span>
 <div class="small">زار ${j.visited} صفحة · وصل عمق ${j.depth_reached} · اتعلم ${j.learned} عنصر (منها ${j.qa_learned||0} سؤال وجواب) · في الانتظار ${c.queued} رابط</div><div class="small">⚡ سرعة التعلم: ${j.pages_per_min||0} صفحة/دقيقة · ${j.kb_learned||0} KB اتعلمها · جلب متوازي لحد 8 صفحات مع بعض${c.next_depth!=null?' (المستوى الجاي عمق '+c.next_depth+')':''}</div>
 ${j.note?`<div class="small">${esc(j.note)}</div>`:''}</div>`;
 if(c.ask_deeper){
  h+=`<div class="card promptcard"><h3>هل تريده أن يتعمق أكثر؟</h3>
  <div class="small">خلصت مستوى، وفي ${c.queued} رابط منتظر في العمق الجاي.</div>
  <button class="act" onclick="deepen(${j.id},true)">نعم، تعمّق أكثر</button>
  <button class="alt" onclick="deepen(${j.id},false)">لا، وقّف هنا</button></div>`;
 } else if(j.status==='stopped'&&c.queued>0){
  h+=`<div class="card promptcard"><h3>هل تريده أن يتعمق أكثر؟</h3>
  <button class="act" onclick="deepen(${j.id},true)">نعم، كمّل وتعمّق</button></div>`;
 }
 h+=(c.path||[]).map(n=>`<div class="pathnode" style="margin-inline-start:${Math.min(n.depth,6)*18}px">
  <span class="badge">عمق ${n.depth}</span> <span class="pt">${esc(n.title||'')}</span>
  ${n.learned?`<span class="badge ok">اتعلم ${n.learned}</span>`:''}
  ${n.status==='failed'?'<span class="badge bad">ما اتقرت</span>':''}
  <div class="pu">${esc(n.url)}</div>
  ${n.parent_url?`<div class="small">جيت من: ${esc(String(n.parent_url).slice(0,90))}</div>`:''}
  ${n.summary?`<div class="small">${esc(n.summary)}</div>`:''}</div>`).join('');
 return h;
}
function renderCrawl(crawls){
 $('crawlpath').innerHTML=crawls.length?crawls.map(crawlCard).join(''):empty('لسه ما بدأ تعلم عميق. أرسل رابطًا أو موضوعًا فوق، أو اضغط «تعلّم بنفسك تلقائيًا».');
}
async function crawlCall(path,body,btn){
 btn.disabled=true;$('crawlout').innerHTML='<div class="card"><span class="spin"></span> بيبحث وبيتعلم وبيتعمق…</div>';
 try{const r=await api(path,'POST',body);
  if(r.error){$('crawlout').innerHTML=`<div class="card">${esc(r.error)}</div>`;toast(r.error);}
  else{$('crawlout').innerHTML=(r.why?`<div class="card">${esc(r.why)}</div>`:'')+crawlCard(r);
   toast(r.ask_deeper?'خلص مستوى — هل يتعمق أكثر؟':'تم');}
 }finally{btn.disabled=false;load();}
}
async function startCrawl(){const t=$('crawlinput').value.trim();if(!t)return toast('أرسل رابطًا أو موضوعًا أول');
 crawlCall('/api/crawl/start',{input:t},$('crawlbtn'));}
async function autoLearn(){crawlCall('/api/crawl/auto',{},$('autobtn'));}
async function deepen(id,yes){crawlCall('/api/crawl/deepen',{job_id:id,deeper:yes},event.target);}

function renderLlm(llm){
 $('brainmode').innerHTML=llm.connected
  ?`<div class="card"><span class="badge ok">🧠 عقل ذكاء مربوط</span> <span class="small">النموذج: ${esc(llm.model)} · بجاوب بالذاكرة والمصادر</span></div>`
  :`<div class="card"><span class="badge">وضع القواعد</span> <span class="small">لسه ما ربطت عقل ذكاء، فأنا أضعف من النسخة الداخلية. روح الإعدادات و«اربط عقل ذكاء» بمفتاحك المجاني عشان أبقى قوي جدًا.</span></div>`;
 $('llmstatus').textContent=llm.connected?`مربوط هسي بالنموذج ${llm.model} والمفتاح محفوظ (ما بيظهر).`
  :(llm.key_saved?'المفتاح محفوظ، ناقص الرابط أو النموذج.':'لسه ما في عقل مربوط.');
 if(document.activeElement!==$('llmbase'))$('llmbase').value=llm.base_url||'';
 if(document.activeElement!==$('llmmodel'))$('llmmodel').value=llm.model||'';
 $('llmpresets').innerHTML=Object.values(llm.presets||{}).map(pr=>
  `<button class="alt" onclick="llmPreset('${esc(pr.base_url)}','${esc(pr.model)}')">${esc(pr.label)}</button>`).join('');
}
function llmPreset(base,model){$('llmbase').value=base;$('llmmodel').value=model;toast('اتملت بيانات المزوّد، الصق مفتاحك واضغط حفظ');}
async function saveLlm(){
 const r=await api('/api/llm','POST',{base_url:$('llmbase').value,model:$('llmmodel').value,api_key:$('llmkey').value});
 $('llmkey').value='';$('llmmsg').textContent=r.message||r.error||'';toast(r.message||r.error||'');load();}
async function clearLlmKey(){if(!confirm('تمسح مفتاح عقل الذكاء من الخادم؟'))return;
 const r=await api('/api/llm','POST',{clear_key:true});$('llmmsg').textContent=r.message||'';load();}

load();
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        con = db()
        try:
            if u.path == "/":
                body = UI.encode(); self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            elif u.path == "/api/state":
                rows = lambda sql: [dict(r) for r in con.execute(sql)]
                skills = rows("SELECT * FROM skills ORDER BY name")
                for k in skills:
                    k["hint"] = TOOLS.get(k["name"], ("", "", "", ""))[3]
                tool_log = rows("SELECT * FROM tool_log ORDER BY id DESC LIMIT 50")
                for l in tool_log:
                    l["label"] = TOOLS.get(l["tool"], (l["tool"],))[0]
                self.send_json({
                    "facts": rows("SELECT * FROM facts ORDER BY id DESC LIMIT 100"),
                    "lessons": rows("SELECT * FROM lessons ORDER BY id DESC LIMIT 100"),
                    "tasks": rows("SELECT * FROM tasks ORDER BY id DESC LIMIT 50"),
                    "notes": rows("SELECT * FROM notes ORDER BY id DESC LIMIT 100"),
                    "settings": get_settings(con), "setting_labels": SETTING_LABELS,
                    "settings_log": rows("SELECT * FROM settings_log ORDER BY id DESC LIMIT 50"),
                    "skills": skills, "tool_log": tool_log,
                    "files": list_files(), "backups": list_backups(),
                    "file_log": rows("SELECT * FROM file_log ORDER BY id DESC LIMIT 50"),
                    "crawls": crawl_jobs_state(con), "llm": llm_state(con),
                    "qa": rows("SELECT * FROM qa_pairs ORDER BY id DESC LIMIT 50")})
            elif u.path == "/api/files/view":
                p, group, rel = resolve_file_id(q.get("id", [""])[0], q.get("name", [""])[0])
                if not p.is_file(): raise ValueError("الملف غير موجود")
                self.send_json({"ok": True, "id": f"{group}:{rel}", "name": p.name, "path": rel,
                                "group": group, "critical": group == "system" and rel in CRITICAL_FILES,
                                "content": p.read_text("utf-8", "ignore")})
            elif u.path == "/api/files/download":
                p, _g, _r = resolve_file_id(q.get("id", [""])[0], q.get("name", [""])[0])
                if not p.is_file(): raise ValueError("الملف غير موجود")
                body = p.read_bytes()
                self.send_response(200); self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{p.name}"')
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 400)
        finally:
            con.close()
    def do_POST(self):
        con = db()
        try:
            data = self.read_json()
            if self.path == "/api/task":
                self.send_json(run_task(con, str(data.get("text", "")).strip()))
            elif self.path == "/api/tool":
                name = str(data.get("tool", "")); text = str(data.get("text", "")).strip()
                if any(h in text.lower() for h in HARMFUL):
                    self.send_json({"answer": "ما بقدر أنفذ الطلب ده يا وائل. الحد الثابت: لا تجاوز تسجيل دخول، لا تنفيذ ضار أو غير قانوني، ولا كلمات سر في المحادثة.",
                                    "status": "blocked", "score": 0, "sources": [], "tool": name})
                else:
                    self.send_json(execute_tool(con, name, text))
            elif self.path == "/api/llm":
                self.send_json(save_llm(con, data))
            elif self.path == "/api/crawl/start":
                self.send_json(start_crawl(con, str(data.get("input", ""))))
            elif self.path == "/api/crawl/deepen":
                self.send_json(deepen_crawl(con, int(data.get("job_id", 0)), bool(data.get("deeper"))))
            elif self.path == "/api/crawl/auto":
                self.send_json(autonomous_learn(con))
            elif self.path == "/api/fact":
                con.execute("INSERT INTO facts(text,source,created_at) VALUES(?,?,?)",
                            (str(data["text"]).strip(), "علّمني المالك", now())); con.commit()
                self.send_json({"ok": True, "message": "اتعلمتها وحفظتها في الذاكرة."})
            elif self.path == "/api/files":
                group = str(data.get("group", "mine"))
                if group not in ("mine", "system"): raise ValueError("مجموعة ملفات غير معروفة")
                p, _g, rel = resolve_file_id(f"{group}:{data.get('name', '')}")
                content = str(data.get("content", ""))
                if len(content.encode()) > MAX_FILE: raise ValueError("الملف أكبر من 200KB")
                if p.exists(): raise ValueError("في ملف بنفس الاسم؛ عدّلو من القائمة أو غيّر الاسم")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
                log_file(con, f"المالك أضاف ملفًا ({'نظام' if group == 'system' else 'ملفاتي'}): {rel} ({p.stat().st_size} بايت)")
                self.send_json({"ok": True, "message": f"اتضاف الملف {rel} داخل النظام."})
            elif self.path == "/api/files/restore":
                bname = str(data.get("backup", "")).strip()
                if not re.fullmatch(r"[\w%\-.]+\.bak", bname):
                    raise ValueError("اسم نسخة احتياطية غير صالح")
                src = (BACKUPS_DIR / bname).resolve()
                if src.parent != BACKUPS_DIR.resolve() or not src.is_file() or "__" not in bname:
                    raise ValueError("نسخة احتياطية غير موجودة")
                fid = urllib.parse.unquote(bname[:-4].split("__", 1)[1])
                p, group, rel = resolve_file_id(fid)
                make_backup(p, group, rel)
                p.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, p)
                log_file(con, f"المالك استرجع نسخة احتياطية فوق: {group}:{rel}")
                note = " تعديل server.py بيشتغل بعد إعادة تشغيل/نشر الخدمة." if rel == "server.py" else ""
                self.send_json({"ok": True, "message": f"اتسترجع {rel} من النسخة الاحتياطية.{note}"})
            elif self.path == "/api/settings":
                key, value = data.get("key"), bool(data.get("value"))
                if key not in SETTING_LABELS: raise ValueError("إعداد غير معروف")
                old = get_settings(con)[key]
                con.execute("UPDATE settings SET value=? WHERE key=?", ("1" if value else "0", key))
                con.execute("INSERT INTO settings_log(change,created_at) VALUES(?,?)",
                            (f"{SETTING_LABELS[key]}: {'مفتوح' if old else 'مقفل'} ← {'مفتوح' if value else 'مقفل'} (بيد المالك)", now()))
                con.commit(); self.send_json({"ok": True})
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 400)
        finally:
            con.close()
    def do_PUT(self):
        con = db()
        try:
            data = self.read_json()
            if self.path != "/api/files": raise ValueError("not found")
            old, group, rel = resolve_file_id(str(data.get("id", "")), str(data.get("old_name", "")))
            if not old.is_file(): raise ValueError("الملف غير موجود")
            new_name = _check_name(str(data.get("new_name", old.name)))
            if group == "system" and "/" in rel:
                new_rel = rel.rsplit("/", 1)[0] + "/" + new_name
            else:
                new_rel = new_name
            new, _g, _r = resolve_file_id(f"{group}:{new_rel}")
            content = str(data.get("content", ""))
            if len(content.encode()) > MAX_FILE: raise ValueError("الملف أكبر من 200KB")
            if new != old and new.exists(): raise ValueError("الاسم الجديد مستعمل")
            if group == "system" and rel in CRITICAL_FILES and new != old and not data.get("confirm"):
                raise ValueError("ده ملف إقلاع حرج؛ إعادة تسميتو تحتاج تأكيدًا صريحًا (confirm).")
            backup = make_backup(old, group, rel)
            new.parent.mkdir(parents=True, exist_ok=True)
            new.write_text(content, encoding="utf-8")
            if new != old: old.unlink()
            log_file(con, f"المالك عدّل ملفًا ({group}): {rel}" + (f" ← {new_rel}" if new != old else "")
                     + (f" · نسخة احتياطية: {backup}" if backup else ""))
            note = " تعديل server.py بيشتغل بعد إعادة تشغيل/نشر الخدمة على الاستضافة." if new_rel == "server.py" else ""
            self.send_json({"ok": True, "backup": backup,
                            "message": f"اتحفظ تعديل {new_rel}، واتعملت نسخة احتياطية قبل الكتابة.{note}"})
        except Exception as e:
            self.send_json({"error": str(e)}, 400)
        finally:
            con.close()
    def do_DELETE(self):
        con = db()
        try:
            data = self.read_json()
            if self.path != "/api/files": raise ValueError("not found")
            if not get_settings(con).get("delete", True):
                raise ValueError("الحذف مقفل من إعداداتك يا وائل. افتح مفتاح «الحذف» عشان تحذف.")
            p, group, rel = resolve_file_id(str(data.get("id", "")), str(data.get("name", "")))
            if not p.is_file(): raise ValueError("الملف غير موجود")
            if group == "system" and rel in CRITICAL_FILES and not data.get("confirm"):
                raise ValueError("ده ملف إقلاع حرج؛ حذفو يحتاج تأكيدًا صريحًا (confirm) عشان الموقع ما يوقف عند إعادة التشغيل.")
            backup = make_backup(p, group, rel)
            p.unlink()
            log_file(con, f"المالك حذف ملفًا ({group}): {rel}" + (f" · نسخة احتياطية: {backup}" if backup else ""))
            self.send_json({"ok": True, "backup": backup,
                            "message": f"اتحذف {rel}، وفي نسخة احتياطية تقدر تسترجعها."})
        except Exception as e:
            self.send_json({"error": str(e)}, 400)
        finally:
            con.close()

if __name__ == "__main__":
    db().close()
    port = int(os.environ.get("PORT", "7860"))
    print(f"Noor Agent listening on 0.0.0.0:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
