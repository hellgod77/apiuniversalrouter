"""Side-effect free Python expression tools. Never evaluate arbitrary Python or import user modules."""
import ast,json
from fastapi import HTTPException
import httpx

def evaluate(source, value):
    if not isinstance(source,str) or not 1<=len(source)<=2000:raise ValueError("Enter a short Python expression.")
    try:tree=ast.parse(source.strip(), mode="eval")
    except (SyntaxError,ValueError,RecursionError):raise ValueError("Enter a valid expression, for example text.strip()")
    if sum(1 for _ in ast.walk(tree))>80:raise ValueError("Keep the expression under 80 nodes.")
    def visit(node):
        if isinstance(node,ast.Name) and node.id=="text":return value
        if isinstance(node,ast.Constant) and type(node.value) in (str,int):return node.value
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Add):
            s=str(visit(node.left))+str(visit(node.right))
            if len(s)<=16000:return s
        if isinstance(node,ast.Call) and not node.keywords:
            f=node.func
            if isinstance(f,ast.Name) and f.id in ("len","str") and len(node.args)==1:
                arg=str(visit(node.args[0]))
                return len(arg) if f.id=="len" else arg
            if isinstance(f,ast.Attribute) and f.attr in ("strip","upper","lower","title","capitalize") and not node.args:
                return getattr(str(visit(f.value)),f.attr)()[:16000]
        raise ValueError("Allowed Python expressions use text, strings, +, len, str, strip, title, capitalize, lower and upper.")
    return str(visit(tree.body))[:16000]

async def run(app,request,source,model,text):
    if not isinstance(text,str) or len(text)>12000:raise ValueError("Provide up to 12000 characters of text.")
    prompt=evaluate(source,text)
    if not model:return prompt
    token=request.headers.get("authorization") or "Bearer "+request.headers.get("x-api-key","")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://router") as client:
        reply=await client.post("/v1/chat/completions",headers={"authorization":token},
            json={"model":model,"messages":[{"role":"user","content":prompt}],"stream":False})
    if not reply.is_success:raise HTTPException(reply.status_code,"The selected model did not accept this tool call.")
    return reply.json()["choices"][0]["message"]["content"]
