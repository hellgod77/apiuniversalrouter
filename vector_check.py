"""Interactive local smoke test. No provider requests or changes to existing documents."""
from pathlib import Path
import getpass,os,uuid
import psycopg,httpx

def main():
    key=getpass.getpass("Tank key granted tank-vector-embed (input hidden): ").strip()
    if not key:raise SystemExit("No key supplied")
    query="Local vector test "+uuid.uuid4().hex
    with httpx.Client(base_url="http://127.0.0.1:8768",headers={"Authorization":"Bearer "+key},
                      trust_env=False,timeout=60) as c:
        outputs=[]
        for p in ("/v1","/api/v1"):
            response=c.post(p+"/embeddings",json={"model":"tank-vector-embed","input":query})
            if response.status_code!=200:raise SystemExit(f"{p} HTTP {response.status_code}. Check the key grant and Admin → Vector storage.")
            embedding=response.json()["data"][0]["embedding"]
            if len(embedding)!=384:raise SystemExit("Wrong embedding dimensions")
            outputs.append(embedding)
        if max(abs(x-y) for x,y in zip(*outputs))>0.0001:raise SystemExit("Embedding mismatch")
    with psycopg.connect(Path(os.environ["TANK_VECTOR_DSN_FILE"]).read_text().strip(),connect_timeout=4) as db:
        db.execute("CREATE TEMP TABLE test_vectors(id int, embedding vector(384)) ON COMMIT DROP")
        db.execute("INSERT INTO test_vectors VALUES (1,%s::vector),(2,%s::vector)",(str(outputs[0]),str([-x for x in outputs[0]])))
        if db.execute("SELECT id FROM test_vectors ORDER BY embedding <=> %s::vector LIMIT 1",(str(outputs[1]),)).fetchone()!=(1,):
            raise SystemExit("Similarity check failed")
    print("Passed both embeddings routes, 384 dimensions and pgvector similarity lookup.")
if __name__=="__main__":main()
