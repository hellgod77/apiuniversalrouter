"""v15.36 / v17 beta.4: real selections, CPU/GPU gating, no discovery downloads."""
import importlib.util
import json
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from test_local_audio_receipts import fixture, recording


@pytest.fixture
def whisper(monkeypatch,tmp_path):
    calls=[]; hardware={"gpu":False}
    class Model:
        def __init__(self,name,**kwargs):calls.append((name,kwargs))
        def transcribe(self,path,**kwargs):
            segment=types.SimpleNamespace(id=0,start=0,end=1,text=" requested model worked ")
            return iter([segment]),types.SimpleNamespace(language="en",duration=1)
    fw=types.ModuleType('faster_whisper');fw.WhisperModel=Model
    utils=types.ModuleType('faster_whisper.utils');utils.available_models=lambda:['tiny.en','small.en','large-v3']
    cached=tmp_path/'small.en';cached.mkdir();(cached/'model.bin').write_bytes(b'test')
    def download(name,local_files_only=False):
        assert local_files_only, 'Model discovery must not download weights'
        return str(cached if name=='small.en' else tmp_path/name)
    utils.download_model=download
    ct=types.ModuleType('ctranslate2')
    ct.get_cuda_device_count=lambda:1 if hardware['gpu'] else 0
    ct.get_supported_compute_types=lambda device:{'float16','int8_float16'} if device=='cuda' else {'int8','float32'}
    monkeypatch.setitem(sys.modules,'faster_whisper',fw);monkeypatch.setitem(sys.modules,'faster_whisper.utils',utils);monkeypatch.setitem(sys.modules,'ctranslate2',ct)
    monkeypatch.setenv('TANK_WHISPER_MODEL','small.en');monkeypatch.setenv('TANK_WHISPER_DEVICE','cpu');monkeypatch.setenv('TANK_WHISPER_COMPUTE_TYPE','int8')
    path=Path(__file__).resolve().parents[1]/'services/whisper_service.py'
    spec=importlib.util.spec_from_file_location('test_whisper_service',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    with TestClient(module.app) as client:yield module,client,calls,hardware


def test_whisper_catalog_is_download_free_and_has_installed_status(whisper):
    _,client,calls,_=whisper
    value=client.get('/v1/audio/capabilities').json()
    assert not value['hardware']['nvidia_available']
    assert {m['id'] for m in value['models']}=={'tiny.en','small.en','large-v3'}
    assert next(m for m in value['models'] if m['id']=='small.en')['installed']
    assert not next(m for m in value['models'] if m['id']=='tiny.en')['installed']
    assert not calls


def test_whisper_selected_model_and_gpu_are_actually_used(whisper):
    _,client,calls,hardware=whisper
    def send(**fields):return client.post('/v1/audio/transcriptions',data=fields,files={'file':('test.wav',recording(),'audio/wav')})
    assert send(model='tiny.en',device='cpu').status_code==200
    assert calls[-1]==('tiny.en',{'device':'cpu','compute_type':'int8'})
    assert send(model='large-v3',device='cuda').status_code==422
    assert len(calls)==1
    hardware['gpu']=True
    assert send(model='large-v3',device='cuda',compute_type='float16').status_code==200
    assert calls[-1]==('large-v3',{'device':'cuda','compute_type':'float16'})
    assert send(model='large-v3',device='cuda',compute_type='float16').status_code==200
    assert len(calls)==2
    assert send(model='../../not-a-model',device='cpu').status_code==422
    assert send(model='tiny.en',device='cpu',compute_type='float16').status_code==422


def test_dropdown_defaults_and_request_overrides_reach_whisper(fixture):
    audio,client,_=fixture
    saved={'whisper_model':'tiny.en','whisper_device':'cpu','whisper_compute_type':'int8'}
    assert client.put('/api/local-audio/settings',json=saved).status_code==200
    backend=AsyncMock(return_value=httpx.Response(200,json={'text':'ok'}))
    with patch.object(audio.gateway,'upstream',backend):
        response=client.post('/whisper/v1/audio/transcriptions',data={'model':'faster-whisper','device':'default'},files={'file':('test.wav',recording())})
        assert response.status_code==200
        assert backend.call_args.kwargs['data']['model']=='tiny.en'
        assert backend.call_args.kwargs['data']['device']=='cpu'
        response=client.post('/api/local-audio/transcribe',data={'model':'faster-whisper','whisper_model':'large-v3','device':'cuda','compute_type':'float16'},files={'file':('test.wav',recording())})
        payload=backend.call_args.kwargs['data']
        assert payload['model']=='large-v3' and payload['device']=='cuda' and payload['compute_type']=='float16'
        assert 'whisper_model' not in payload


def test_speech_processor_rejects_unavailable_gpu_before_inference(fixture):
    audio,client,_=fixture
    with patch.object(audio,'device_options',return_value={'pocket_nvidia_available':False}),patch.object(audio,'call') as worker:
        response=client.post('/pockettts/v1/audio/speech',json={'input':'Test','voice':'alba','response_format':'wav','device':'cuda'})
    assert response.status_code==422
    worker.assert_not_called()
    with patch.object(audio,'device_options',return_value={'pocket_nvidia_available':True}),patch.object(audio,'call') as worker:
        def speak(job,on_progress=None):
            assert job['device']=='cuda';Path(job['output_path']).write_bytes(recording());return {'sample_rate':16000}
        worker.side_effect=speak
        assert client.post('/pockettts/v1/audio/speech',json={'input':'Test','voice':'alba','response_format':'wav','device':'cuda'}).status_code==200


def test_private_options_keep_json_advanced_and_expose_real_capabilities(fixture):
    audio,client,_=fixture
    capabilities={'models':[{'id':'tiny.en','installed':False}], 'hardware':{'nvidia_available':False},'defaults':{'model':'small.en'}}
    with patch.object(audio.gateway,'whisper_options',AsyncMock(return_value=capabilities)):
        response=client.get('/api/local-audio/options')
    assert response.status_code==200 and response.json()['whisper']['models'][0]['id']=='tiny.en'
    assert client.get('/api/local-audio/options',headers={'authorization':''}).status_code==401
    assert client.put('/api/local-audio/settings',json={'tts_device':'magic'}).status_code==422


def test_pocket_worker_moves_model_before_building_voice_state(monkeypatch,tmp_path):
    import local_audio_worker as worker
    steps=[]
    class Audio:
        def detach(self):return self
        def cpu(self):steps.append('audio-cpu');return self
        def tolist(self):return [0.0]*32
    class FakeModel:
        sample_rate=16000
        @staticmethod
        def load_model(**kwargs):steps.append('load');return FakeModel()
        def to(self,device):steps.append('to-'+device);return self
        def get_state_for_audio_prompt(self,voice):steps.append('voice-state');return {}
        def generate_audio(self,voice,text):return Audio()
    torch=types.ModuleType('torch');torch.cuda=types.SimpleNamespace(is_available=lambda:True);torch.set_num_threads=lambda n:None
    pocket=types.ModuleType('pocket_tts');pocket.TTSModel=FakeModel
    monkeypatch.setitem(sys.modules,'torch',torch);monkeypatch.setitem(sys.modules,'pocket_tts',pocket)
    monkeypatch.setattr(worker,'TTS',{});monkeypatch.setattr(worker,'VOICES',{})
    result=worker.run({'operation':'speech','engine':'pocket','device':'cuda','voice':'alba','text':'test','output_path':str(tmp_path/'audio.wav')})
    assert result['engine']=='pocket'
    assert steps[:3]==['load','to-cuda','voice-state'] and 'audio-cpu' in steps
