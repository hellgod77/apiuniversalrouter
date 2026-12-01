"""Read-only discovery for the selected account. Tokens stay on their configured host."""
import asyncio
from urllib.parse import urlsplit
import httpx
from fastapi import HTTPException

TASKS={'text-generation':'chat','image-text-to-text':'chat','text-to-image':'images.generate',
       'image-to-image':'images.edit','text-to-video':'video.generate','video-to-video':'video.edit',
       'text-to-speech':'audio.speech','automatic-speech-recognition':'audio.transcribe','feature-extraction':'embeddings'}

def hf_rows(secret):
    from huggingface_hub import HfApi
    api=HfApi(token=secret or False)
    return [{'id':m.id,'capability':cap} for task,cap in TASKS.items()
            for m in api.list_models(pipeline_tag=task,inference_provider='all',limit=200)]

async def discover(account,secret):
    slug=account['provider_slug']
    custom=str(account['config'].get('base_url') or '').rstrip('/')
    if slug=='huggingface' and not custom:
        return {'items':await asyncio.to_thread(hf_rows,secret)}
    base=custom or account['base_url'].rstrip('/')
    url=base+'/models'
    if not custom:
        url={'replicate':base+'/v1/models','wavespeed':base+'/api/v3/models',
             'imagerouter':'https://api.imagerouter.io/v3/models','venice':base+'/api/v1/models'}.get(slug,url)
    if urlsplit(url).scheme not in ('http','https'):raise HTTPException(422,'Enter the upstream API base URL.')
    origin=urlsplit(url)
    items=[]
    seen=set()
    visited=set()
    async with httpx.AsyncClient(timeout=30,trust_env=False,follow_redirects=False) as client:
        while url and url not in visited and len(items)<5000 and len(visited)<50:
            visited.add(url)
            response=await client.get(url,headers={'Authorization':'Bearer '+secret} if secret else {})
            if not response.is_success:raise HTTPException(response.status_code,'Model discovery returned HTTP '+str(response.status_code)+'. Check this connection and key.')
            body=response.json()
            rows=body if isinstance(body,list) else body.get('data',body.get('results',body.get('models')))
            if not isinstance(rows,list):raise ValueError('Expected an upstream model list.')
            for row in rows:
                if not isinstance(row,dict):continue
                ident=row.get('id') or row.get('model_id') or row.get('name')
                if slug=='replicate' and row.get('owner') and row.get('name'):ident=row['owner']+'/'+row['name']
                if not isinstance(ident,str) or ident in seen:continue
                seen.add(ident)
                caps=TASKS.get(row.get('pipeline_tag') or row.get('type'))
                items.append({'id':ident,'capability':caps or ''})
            url=body.get('next') if isinstance(body,dict) else None
            if url and (not isinstance(url,str) or urlsplit(url)[:2]!=origin[:2]):url=None
    return {'items':items,'partial':bool(url)}
