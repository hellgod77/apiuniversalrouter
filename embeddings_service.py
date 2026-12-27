"""Compatibility adapter: beta embeddings always use the managed LocalAI foundation."""
from typing import Any
class EmbeddingServiceError(RuntimeError):pass
class LocalEmbeddingService:
    MODEL_ID='bge-small-en-v1.5-q8-0'
    DIMENSIONS=384
    CONTRACT='tank17-localai-bge-small-q8-384-cosine-v1'
    _ALIASES={MODEL_ID,'local:bge','bge-small'}
    def __init__(self,base_dir,logger,state_dir=None):self.base_dir=base_dir;self.logger=logger;self.native_localai=None
    def accepts(self,model_id:Any):return str(model_id or '').strip().lower() in self._ALIASES
    def status(self):
        native=self.native_localai;cfg=native.modules.get('embeddings',{}) if native else {}
        return {'model':self.MODEL_ID,'dimensions':384,'runtime':'localai/llama-cpp','installing':cfg.get('status')=='installing','installed':cfg.get('status') in {'ready','installed'},'loaded':bool(cfg.get('healthy')),'install_error':cfg.get('error','')}
    def model_list(self):return [{'id':self.MODEL_ID,'object':'model','created':0,'owned_by':'tank-localai','capabilities':['embeddings'],'embedding_dimensions':384,'embedding_contract':self.CONTRACT,'runtime':'localai/llama-cpp','ready':self.status()['loaded']}]
    def install(self):
        if not self.native_localai:raise EmbeddingServiceError('LocalAI is not initialized yet.')
        native=self.native_localai
        job=native.start_job('Install vector foundation',lambda j:native.install_module('embeddings',j))
        return {**self.status(),'task_id':job['id']}
    def embed(self,payload):
        if not self.native_localai:raise EmbeddingServiceError('LocalAI is not initialized yet.')
        value=payload.get('input')
        if not (isinstance(value,str) and value.strip() or isinstance(value,list) and value and all(isinstance(x,str) and x.strip() for x in value)):raise ValueError('Embedding input must be nonempty text or an array of text.')
        if payload.get('dimensions') not in (None,384):raise ValueError('The BGE foundation has a fixed 384-dimension contract.')
        if not self.accepts(payload.get('model')):raise ValueError('Choose the declared BGE embedding model.')
        return self.native_localai.embed(payload)
