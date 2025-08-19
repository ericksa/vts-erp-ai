import os, glob
import fitz  # PyMuPDF
import requests
import redis
from array import array

DOC_DIR = "data/docs"
INDEX_NAME = "doc_idx"
INDEX_PREFIX = "vts:doc:"
EMBED_MODEL = "nomic-embed-text"
OLLAMA = "http://localhost:11434"

r = redis.Redis(host="localhost", port=6379, decode_responses=False)

def ensure_index():
    try:
        # HNSW "6" = number of following args: TYPE,FLOAT32,DIM,768,DISTANCE_METRIC,COSINE
        r.execute_command(
            "FT.CREATE", INDEX_NAME,
            "ON", "HASH",
            "PREFIX", "1", INDEX_PREFIX,
            "SCHEMA",
            "content_vec", "VECTOR", "HNSW", "6",
                "TYPE", "FLOAT32",
                "DIM", "768",
                "DISTANCE_METRIC", "COSINE",
            "attrs", "TEXT",
            "doc_path", "TEXT"
        )
    except redis.ResponseError as e:
        if b"Index already exists" in bytes(str(e), "utf-8"):
            return
        raise

def embed(text: str) -> bytes:
    resp = requests.post(f"{OLLAMA}/api/embeddings",
                         json={"model": EMBED_MODEL, "prompt": text})
    resp.raise_for_status()
    vec = resp.json()["embedding"]
    return array('f', vec).tobytes()

def chunks_from_pdf(path):
    doc = fitz.open(path)
    size = 1200
    for page in doc:
        txt = page.get_text()
        for i in range(0, len(txt), size):
            yield txt[i:i+size]
    doc.close()

def store_chunk(doc_path, i, text, vec):
    key = f"{INDEX_PREFIX}{os.path.basename(doc_path)}:{i}"
    r.hset(key, mapping={
        b"attrs": text[:500].encode("utf-8", errors="ignore"),
        b"doc_path": doc_path.encode("utf-8", errors="ignore"),
        b"content_vec": vec
    })

def ingest_all():
    ensure_index()
    pdfs = glob.glob(f"{DOC_DIR}/**/*.pdf", recursive=True)
    if not pdfs:
        print("no PDFs in data/docs")
        return
    for path in pdfs:
        for i, chunk in enumerate(chunks_from_pdf(path)):
            chunk = chunk.strip()
            if not chunk:
                continue
            v = embed(chunk)
            store_chunk(path, i, chunk, v)
    print("ingest complete")

if __name__ == "__main__":
    ingest_all()
