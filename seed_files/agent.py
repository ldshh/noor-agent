"""Planner + executor + learning loop.
With an LLM configured, the model plans and answers; without one, rule-based
planning still searches, reads, writes files and learns from outcomes."""
import os, json, re, urllib.request
from .memory import Memory
from .tools import TOOLS

def llm_chat(messages):
    base, key, model = (os.getenv("NOOR_LLM_BASE_URL"), os.getenv("NOOR_LLM_API_KEY"),
                        os.getenv("NOOR_LLM_MODEL"))
    if not (base and key and model):
        return None
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions",
        data=json.dumps({"model": model, "messages": messages}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["choices"][0]["message"]["content"]

SEARCH_HINTS = ("ابحث", "search", "أخبار", "news", "ما هو", "what", "كيف", "how", "لماذا", "why")

class NoorAgent:
    def __init__(self, memory=None):
        self.mem = memory or Memory()

    def plan(self, request):
        steps = []
        if any(h in request.lower() for h in SEARCH_HINTS) or "http" in request:
            steps.append({"tool": "web_search", "why": "جمع معلومات حديثة من مصادر عامة"})
            steps.append({"tool": "read_page", "why": "قراءة أفضل المصادر"})
        if any(w in request for w in ("اكتب", "احفظ", "ملف", "write", "save")):
            steps.append({"tool": "write_file", "why": "حفظ النتيجة في ملف"})
        steps.append({"tool": "answer", "why": "صياغة الرد النهائي"})
        return steps

    def run(self, request):
        plan = self.plan(request)
        evidence, used = [], []
        urls = re.findall(r"https?://\S+", request)
        try:
            if any(s["tool"] == "web_search" for s in plan) and not urls:
                results = TOOLS["web_search"](request)
                used.append("web_search")
                for r in results[:3]:
                    try:
                        evidence.append(f"[{r['title']}] {r['url']}\n" +
                                        TOOLS["read_page"](r["url"], 2500))
                        used.append("read_page")
                    except Exception as e:
                        evidence.append(f"[{r['title']}] {r['url']} (تعذرت القراءة: {e})")
            for u in urls[:3]:
                evidence.append(f"[{u}]\n" + TOOLS["read_page"](u, 3000)); used.append("read_page")
            answer = self._answer(request, evidence)
            if any(s["tool"] == "write_file" for s in plan):
                path = TOOLS["write_file"]("result.md", answer); used.append("write_file")
                answer += f"\n\nحُفظت النتيجة في: {path}"
            searched = any(s["tool"] == "web_search" for s in plan)
            success = bool(evidence) if searched else True
            score = 0.8 if evidence else (0.2 if searched else 0.5)
            if searched and not evidence:
                answer = "بحثت لكن ما وصلت لمصادر قابلة للقراءة هسي؛ ما حأخترع نتيجة. جرّب تاني أو اديني رابط مباشر."
        except Exception as e:
            answer, success, score = f"تعذر إكمال المهمة: {e}", False, 0.0
        self._learn(request, plan, answer, success, score, used)
        return {"plan": plan, "answer": answer, "success": success, "score": score}

    def _answer(self, request, evidence):
        lessons = "\n".join(f"- {t}: {l}" for t, l in self.mem.lessons(5))
        out = llm_chat([
            {"role": "system", "content": "أنت وكيل نور. أجب بالعربية بوضوح وصدق، "
             "واستند للأدلة المرفقة، واذكر ما لم يثبت. دروس سابقة:\n" + lessons},
            {"role": "user", "content": request + "\n\nالأدلة:\n" + "\n\n".join(evidence)}])
        if out:
            return out
        if evidence:
            return "ملخص ما وجدته من مصادر عامة:\n\n" + "\n\n".join(
                e[:900] for e in evidence)
        return ("استلمت طلبك: «" + request + "». وضع القواعد بدون نموذج لغة محدود؛ "
                "اربط نموذجًا عبر NOOR_LLM_* لردود كاملة، أو اطلب بحثًا/قراءة/حفظ ملف.")

    def _learn(self, request, plan, answer, success, score, used):
        self.mem.log_task(request, plan, answer, success, score)
        for tool in set(used):
            self.mem.skill_result(tool, success)
        topic = request[:60]
        lesson = ("نجحت خطة " + "،".join(s["tool"] for s in plan) +
                  " لهذا النوع من الطلبات." if success else
                  "فشلت المهمة؛ راجع الأدوات والمصادر قبل تكرار نفس الخطة.")
        self.mem.add_lesson(topic, lesson)
