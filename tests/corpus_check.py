"""Score the compiler against a corpus file: [{"text", "expected": {when, then, stop}}]."""
import json
import sys

sys.path.insert(0, ".")
from app.compiler import compile_text  # noqa: E402


def norm(c):
    if isinstance(c, dict):
        c = {k: norm(v) for k, v in c.items()}
        if c.get("op") == "is_missing":
            c.pop("value", None)
        if "then" in c and "freeze" not in c["then"]:
            c["then"]["freeze"] = False
        return c
    if isinstance(c, list):
        return [norm(x) for x in c]
    return c


if __name__ == "__main__":
    corpus = json.load(open(sys.argv[1], encoding="utf-8"))
    bad = 0
    for i, item in enumerate(corpus):
        exp = norm(item["expected"])
        try:
            got = compile_text(item["text"])
        except Exception as e:  # noqa: BLE001
            got = {"error": repr(e)}
        if norm(got) != exp:
            bad += 1
            if "-q" not in sys.argv:
                print(f"#{i} {item['text']}\n   got  {json.dumps(got, ensure_ascii=False)}\n   want {json.dumps(exp, ensure_ascii=False)}\n")
    print(f"{len(corpus) - bad}/{len(corpus)} exact")
