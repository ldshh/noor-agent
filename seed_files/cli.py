"""CLI: python3 -m noor_agent.cli "طلبك" | --memory | --lessons"""
import sys, json
from .agent import NoorAgent

def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    agent = NoorAgent()
    if argv == ["--memory"]:
        print(json.dumps(agent.mem.stats(), ensure_ascii=False, indent=2)); return
    if argv == ["--lessons"]:
        for t, l in agent.mem.lessons():
            print(f"- [{t}] {l}")
        return
    if not argv:
        print('الاستخدام: python3 -m noor_agent.cli "طلبك"'); return
    out = agent.run(" ".join(argv))
    print("الخطة:", " ← ".join(s["tool"] for s in out["plan"]))
    print(out["answer"])

if __name__ == "__main__":
    main()
