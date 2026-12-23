#!/usr/bin/env python3
"""Noor Agent — deployable free-hosting package. Python standard library only.
Owner: وائل. Open source (MIT). Binds 0.0.0.0:$PORT.
Hard floor (not disableable in settings): no login bypass, no harmful/illegal
execution, no passwords or verification codes in chat.
"""
import ast, html, json, os, re, secrets, shutil, sqlite3, string, urllib.parse, urllib.request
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
    "converter": ("المحوّل", "تحويل عملات ووحدات (مثال: 100 USD SAR أو 5 km mile)", "local_tools", "100 USD SAR"),
    "gold_price": ("سعر الذهب", "سعر XAU من مصدر عام مع الوقت، أو فشل صريح", "search", "اكتب: سعر الذهب"),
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
    """)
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
    try:
        page = fetch("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query))
        out = []
        for m in re.finditer(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
            link = html.unescape(m.group(1))
            if "uddg=" in link:
                link = urllib.parse.unquote(link.split("uddg=")[1].split("&")[0])
            title = re.sub("<[^>]+>", "", html.unescape(m.group(2))).strip()
            if title and link.startswith("http"):
                out.append({"title": title, "url": link})
            if len(out) >= n: break
        return out
    except Exception:
        return []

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
FX_APPROX = {"USD": 1.0, "SAR": 3.75, "EUR": 0.92, "GBP": 0.79, "AED": 3.6725, "EGP": 48.0, "SDG": 600.0}

def tool_converter(con, text, settings):
    m = re.search(r"([\d\.]+)\s*([A-Za-z]+)\s+(?:to\s+|إلى\s+)?([A-Za-z]+)", text)
    if not m:
        return ("اكتب التحويل مثل: 100 USD SAR أو 5 km mile أو 2 kg lb.", False, [])
    amount, src, dst = float(m.group(1)), m.group(2), m.group(3)
    s, d = src.lower(), dst.lower()
    if s in UNITS and d in UNITS and UNITS[s][0] == UNITS[d][0]:
        result = amount * UNITS[s][1] / UNITS[d][1]
        return (f"{amount:g} {src} = {result:g} {dst}", True, [])
    S, D = src.upper(), dst.upper()
    if S in FX_APPROX and D in FX_APPROX:
        # Live best-effort via Frankfurter (ECB), else labeled approximate offline rates.
        try:
            data = json.loads(fetch(f"https://api.frankfurter.app/latest?amount={amount}&from={S}&to={D}", timeout=10))
            if D in (data.get("rates") or {}):
                return (f"{amount:g} {S} = {data['rates'][D]:g} {D}\n(سعر حي من Frankfurter/ECB بتاريخ {data.get('date','')})",
                        True, [{"title": "Frankfurter", "url": "https://api.frankfurter.app"}])
        except Exception:
            pass
        result = amount / FX_APPROX[S] * FX_APPROX[D]
        return (f"{amount:g} {S} ≈ {result:g} {D}\n(سعر تقريبي غير حي من جدول داخلي، ما تعتمد عليهو في قرار مالي)", True, [])
    return (f"ما بعرف التحويل من {src} إلى {dst}. الوحدات المدعومة: km/mile/m/cm، kg/g/lb/oz، l/ml/gallon، وعملات USD/SAR/EUR/GBP/AED/EGP/SDG.", False, [])

def tool_gold_price(con, text, settings):
    try:
        data = json.loads(fetch("https://api.gold-api.com/price/XAU", timeout=10))
        price = data.get("price")
        if price:
            return (f"سعر الذهب XAU/USD: {price} دولار للأونصة\n(المصدر: gold-api.com، وقت الجلب {now()} UTC. سعر منصة التداول قد يختلف بالسبريد.)",
                    True, [{"title": "gold-api.com", "url": "https://api.gold-api.com/price/XAU"}])
    except Exception:
        pass
    return ("مصدر سعر الذهب العام ما رد هسي، فما حأديك رقم مخترع. جرّب بعد شوية أو شوف منصتك.", False, [])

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
    "converter": tool_converter, "gold_price": tool_gold_price, "datetime_tool": tool_datetime,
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
    if any(w in low for w in ("سعر الذهب", "gold price", "xau")): return "gold_price"
    if any(w in low for w in ("كلمة سر", "باسورد", "password")): return "password_gen"
    if text.startswith(("لخص", "لخّص", "تلخيص")): return "summarize"
    if text.startswith(("ترجم", "ترجمة")): return "translate"
    if text.startswith(("احفظ ملاحظة", "احفظ:", "note:")): return "save_note"
    if low.startswith("json") or text.strip().startswith(("{", "[")): return "json_tool"
    if re.search(r"[\d\.]+\s*[A-Za-z]{1,6}\s+(to\s+|إلى\s+)?[A-Za-z]{1,6}", text) and \
       any(u in low for u in list(UNITS) + [c.lower() for c in FX_APPROX]): return "converter"
    if any(w in low for w in ("الوقت", "التاريخ", "عد تنازلي", "كم باقي")) or re.search(r"\d{4}-\d{2}-\d{2}", text):
        return "datetime_tool"
    if text.startswith(("عد", "عدّ", "نظف", "نظّف")): return "text_tools"
    m = re.search(r"[\d\.\+\-\*/%\(\) ]{3,}", text)
    if m and any(op in m.group(0) for op in "+-*/%") and re.search(r"\d", m.group(0)):
        return "calculator"
    return None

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
    # General question: memory + web search
    settings = get_settings(con)
    facts = [r["text"] for r in con.execute("SELECT text FROM facts ORDER BY id DESC LIMIT 50")
             if any(w in r["text"] for w in text.split() if len(w) > 3)][:3]
    result = execute_tool(con, "web_search", text) if settings.get("search", True) else None
    parts = []
    if facts:
        parts.append("من ذاكرتي: " + " | ".join(facts))
    if result and result["sources"]:
        parts.append(result["answer"]); score, status, sources = 75, "done", result["sources"]
        if settings.get("auto_learn", True):
            con.execute("INSERT INTO lessons(text,source,created_at) VALUES(?,?,?)",
                        (f"بحث عن «{text[:80]}» جاب {len(sources)} مصدر عام.", "task", now())); con.commit()
    elif not settings.get("search", True):
        parts.append("بحث الويب مقفل من إعداداتك يا وائل، فجاوبت من الذاكرة بس. افتح مفتاح «بحث الويب» عشان أبحث.")
        score, status, sources = 40, "partial", []
    else:
        parts.append(result["answer"] if result else "ما لقيت نتائج.")
        parts.append("جرّب أدواتي: «سعر الذهب»، «ترجم: …»، «لخص: …»، «100 USD SAR»، أو علّمني حقيقة في قسم الذاكرة.")
        score, status, sources = 40, "partial", []
    answer = "\n\n".join(parts)
    record_task(con, text, answer, status, score)
    return {"answer": answer, "status": status, "score": score, "sources": sources, "tool": "web_search"}

UI = r"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>وكيل نور — Noor Agent</title>
<style>
:root{--bg:#070d1d;--panel:#101a33;--panel2:#16223f;--gold:#e8c84a;--gold2:#c9a227;--text:#f5edd2;--muted:#a9b4d0;--line:#26355e;--ok:#3ecf8e;--bad:#ff7a7a}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:radial-gradient(1200px 500px at 50% -100px,#1a2a52,var(--bg));color:var(--text);padding-bottom:120px}
header{padding:10px 12px 8px;background:linear-gradient(180deg,#131f3d,#0d1730);border-bottom:2px solid var(--gold2);position:sticky;top:0;z-index:5}
.brand{display:flex;align-items:center;gap:12px;max-width:860px;margin:auto}
.logo{width:38px;height:38px;border-radius:14px;background:linear-gradient(135deg,var(--gold),#8a6d14);display:flex;align-items:center;justify-content:center;font-size:24px;color:#14100a;font-weight:900;flex:none}
h1{margin:0;font-size:17px;white-space:nowrap;color:var(--gold)} .sub{color:var(--muted);font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.status{margin-inline-start:auto;text-align:center;background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:6px 12px;font-size:12px;color:var(--muted)}
.status b{color:var(--ok);font-size:14px}
main{padding:12px 12px 30px;max-width:860px;margin:auto}
section{display:none;animation:fade .18s ease}section.on{display:block}
@keyframes fade{from{opacity:0;transform:translateY(4px)}to{opacity:1}}
.card{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);border-radius:16px;padding:13px;margin:10px 0;white-space:pre-wrap;word-break:break-word;box-shadow:0 4px 18px rgba(0,0,0,.25)}
.card h3{margin:0 0 6px;color:var(--gold);font-size:16px}
textarea,input,select{width:100%;padding:12px;border-radius:12px;border:1px solid var(--line);background:#0a1428;color:#fff;margin:6px 0;font-size:16px}
textarea:focus,input:focus{outline:2px solid var(--gold2)}
button.act{background:linear-gradient(180deg,var(--gold),var(--gold2));color:#14100a;border:0;border-radius:12px;padding:12px 20px;font-weight:800;margin:4px 2px;font-size:15px;cursor:pointer}
button.alt{background:#1d2c52;color:var(--text);border:1px solid var(--gold2);border-radius:12px;padding:9px 13px;margin:4px 2px;cursor:pointer}
button:disabled{opacity:.55}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.small{color:var(--muted);font-size:13px}.badge{display:inline-block;background:#1d2c52;border:1px solid var(--line);border-radius:999px;padding:2px 10px;font-size:12px;color:var(--muted)}
.badge.ok{color:var(--ok);border-color:var(--ok)}.badge.bad{color:var(--bad);border-color:var(--bad)}
a{color:#7db4ff}.switch{width:54px;height:30px;flex:none;accent-color:var(--gold2)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}
.tool textarea{rows:2}.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:10px 0}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:10px;text-align:center}
.stat b{display:block;font-size:20px;color:var(--gold)}.stat span{font-size:12px;color:var(--muted)}
.empty{text-align:center;color:var(--muted);padding:22px 10px}
.filecard{padding:10px 12px;margin:8px 0;white-space:normal}
.filetop{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.filetop b{direction:ltr;unicode-bidi:embed;font-size:15px;word-break:break-all}
.filemeta{color:var(--muted);font-size:12px}
.filebtns{display:flex;gap:6px;margin-top:8px}
.filebtns button,.filebtns a{flex:1}
.filebtns button{width:100%;margin:0;padding:8px 4px;font-size:13px}
nav.tabs{position:fixed;bottom:0;right:0;left:0;background:rgba(10,18,38,.97);border-top:2px solid var(--gold2);display:flex;z-index:10;padding-bottom:env(safe-area-inset-bottom)}
nav.tabs button{flex:1;background:none;border:0;color:var(--muted);padding:10px 2px 8px;font-size:12px;cursor:pointer}
nav.tabs button .ic{display:block;font-size:20px;margin-bottom:2px}
nav.tabs button.on{color:var(--gold);font-weight:800}
#toast{position:fixed;bottom:96px;right:50%;transform:translateX(50%) translateY(20px);background:#1d2c52;color:var(--text);border:1px solid var(--gold2);border-radius:12px;padding:10px 18px;opacity:0;pointer-events:none;transition:.25s;z-index:20;max-width:92vw;text-align:center}
#toast.show{opacity:1;transform:translateX(50%)}
.spin{display:inline-block;width:16px;height:16px;border:3px solid var(--line);border-top-color:var(--gold);border-radius:50%;animation:sp .7s linear infinite;vertical-align:-3px}
@keyframes sp{to{transform:rotate(360deg)}}
@media(max-width:520px){.stats{grid-template-columns:repeat(2,1fr)}h1{font-size:18px}}
</style></head><body>
<header><div class="brand"><div class="logo">ن</div>
<div><h1>وكيل نور — Noor Agent</h1><div class="sub">مفتوح المصدر · تعلم دائم · الحدود بيدك من الإعدادات</div></div>
<div class="status"><b id="st-online">● شغال</b><br><span id="st-counts">…</span></div></div></header>
<main>
<section id="chat" class="on">
<div class="stats" id="dash"></div>
<textarea id="task" rows="3" placeholder="اكتب طلبك يا وائل… مثال: سعر الذهب · ترجم: صباح الخير · 100 USD SAR · لخص: … · احسب 125*8"></textarea>
<button class="act" id="runbtn" onclick="runTask()">نفّذ</button><div id="out"></div>
<h3>سجل المهام</h3><input id="taskq" placeholder="ابحث في المهام…" oninput="render()"><div id="tasks"></div></section>
<section id="tools"><div class="card">دي أدواتي الحقيقية. كل أداة بتشتغل فعليًا، وبتتسجل في السجل، وعدد مرات استخدامها ونجاحها ظاهر. المفتاح المقفول من إعداداتك بيوقف أداته.</div>
<div class="grid" id="toolgrid"></div><h3>سجل تنفيذ الأدوات</h3><div id="toollog"></div></section>
<section id="memory">
<input id="fact" placeholder="علّم الوكيل حقيقة جديدة…"><button class="act" onclick="addFact()">علّمه</button>
<input id="memq" placeholder="ابحث في الذاكرة (حقائق، دروس، ملاحظات)…" oninput="render()">
<h3>الحقائق</h3><div id="facts"></div><h3>الدروس</h3><div id="lessons"></div>
<h3>الملاحظات</h3><div id="notes"></div></section>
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
<section id="settings"><div id="setlist"></div>
<div class="card">الحد الثابت الما بيتلغي من الإعدادات: لا تجاوز تسجيل دخول، لا تنفيذ ضار أو غير قانوني، ولا كلمات سر أو رموز تحقق في المحادثة. غير كده المفاتيح كلها بيدك تفتحها وتقفلها.</div>
<h3>سجل تغييرات الإعدادات</h3><div id="setlog"></div></section>
</main>
<nav class="tabs">
<button data-t="chat" class="on"><span class="ic">💬</span>المحادثة</button>
<button data-t="tools"><span class="ic">🧰</span>الأدوات</button>
<button data-t="memory"><span class="ic">🧠</span>الذاكرة</button>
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
                    "file_log": rows("SELECT * FROM file_log ORDER BY id DESC LIMIT 50")})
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
