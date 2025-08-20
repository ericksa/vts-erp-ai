# scripts/query.py
import sys, requests, redis, json, time
from array import array

def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


INDEX_NAME = "doc_idx"
OLLAMA = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"   # `ollama pull nomic-embed-text`
GEN_MODEL = "qwen2.5:32b-instruct-q4_K_M"  # or any chat model

r = redis.Redis(host="localhost", port=6379, decode_responses=False)

def embed(text:str) -> bytes:
    log(f"Embedding question with {EMBED_MODEL}")
    res = requests.post(f"{OLLAMA}/api/embeddings",
                        json={"model": EMBED_MODEL, "prompt": text})
    res.raise_for_status()
    log("Got embedding")
    return array('f', res.json()["embedding"]).tobytes()

def knn(vec:bytes, k=5):
    log(f"KNN search in Redis index '{INDEX_NAME}'")
    # FT.SEARCH doc_idx "*=>[KNN k @content_vec $vec]" ... DIALECT 2
    cmd = [
        "FT.SEARCH", INDEX_NAME, f"*=>[KNN {k} @content_vec $vec]",
        "PARAMS", "2", "vec", vec,
        "SORTBY", "__score",
        "RETURN", "2", "attrs", "doc_path",
        "DIALECT", "2",
        "LIMIT", "0", str(k),
    ]
    res = r.execute_command(*cmd)
    hits = []
    i = 1
    while i < len(res):
        _docid = res[i]; i += 1
        fields = res[i]; i += 1
        attrs = fields[b"attrs"].decode("utf-8", "ignore")
        path = fields[b"doc_path"].decode("utf-8", "ignore")
        hits.append((path, attrs))
    return hits

def answer(question:str):
    qvec = embed(question)
    ctx = knn(qvec, k=6)
    for i, (p, _a) in enumerate(ctx, start=1):
        log(f"context[{i}]: {p}")
    context = "\n\n".join(f"[{i+1}] {a}" for i, (_p,a) in enumerate(ctx))
    payload = {
        "model": GEN_MODEL,
        "messages": [
            {"role":"system","content":"Answer using only the supplied context. If missing, say so."},
            {"role":"user","content": f"Question: {question}\n\nContext:\n{context}"}
        ]
    }

    # Show the exact prompt text sent to the model
    print("\n----- BEGIN PROMPT -----\n" + payload["messages"][1]["content"] + "\n----- END PROMPT -----\n", flush=True)

    log(f"Asking {GEN_MODEL}")
    payload["stream"] = True
    with requests.post(f"{OLLAMA}/api/chat", json=payload, stream=True) as res:
        res.raise_for_status()
        for line in res.iter_lines(decode_unicode=True):
            if not line:
                continue
            try:
                data = json.loads(line)
            except Exception:
                continue
            if data.get("message") and data["message"].get("content"):
                print(data["message"]["content"], end="", flush=True)
            if data.get("done"):
                print()  # newline after stream
                break

if __name__ == "__main__":
    answer(" ".join(sys.argv[1:]) or "What is FAR Part 31?")