import sys
import requests
import redis
from array import array

OLLAMA = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"
GEN_MODEL = "llama3.1:8b"
INDEX_NAME = "doc_idx"

r = redis.Redis(host="localhost", port=6379, decode_responses=False)

def embed(q: str) -> bytes:
    j = requests.post(f"{OLLAMA}/api/embeddings",
                      json={"model": EMBED_MODEL, "prompt": q}).json()
    return array('f', j["embedding"]).tobytes()

def knn(qvec: bytes, k=5):
    res = r.execute_command(
        "FT.SEARCH", INDEX_NAME,
        f"*=>[KNN {k} @content_vec $BLOB AS score]",
        "PARAMS", "2", "BLOB", qvec,
        "RETURN", "3", "attrs", "doc_path", "score",
        "SORTBY", "score",
        "DIALECT", "2"
    )
    hits = []
    # res layout: [total, key1, [f1,v1,...], key2, [..], ...]
    for i in range(1, len(res), 2):
        fields = dict(zip(res[i+1][::2], res[i+1][1::2]))
        hits.append({
            "doc_path": fields[b"doc_path"].decode(),
            "preview": fields[b"attrs"].decode(errors="ignore"),
        })
    return hits

def generate(prompt: str) -> str:
    s = requests.post(f"{OLLAMA}/api/generate",
                      json={"model": GEN_MODEL, "prompt": prompt, "stream": False}).json()
    return s["response"]

def answer(q: str):
    qv = embed(q)
    ctx = knn(qv, k=6)
    if not ctx:
        print("No results. Did you run ingest and have PDFs in data/docs/?")
        return
    context = "\n\n".join([f"{c['doc_path']} :: {c['preview']}" for c in ctx])
    prompt = f"Use only the CONTEXT to answer. If missing, say so.\n\nCONTEXT:\n{context}\n\nQUESTION: {q}\nAnswer:"
    print(generate(prompt))

if __name__ == "__main__":
    question = " ".join(sys.argv[1:]) or "What contracts expire next quarter?"
    answer(question)
