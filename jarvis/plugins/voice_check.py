"""Second opinion for chat only. Store no audio and never upgrade tool permissions."""
from ..paths import MODELS
import time, threading, numpy as np
MODEL=MODELS/'speaker'/'3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx'
class Check:
    def __init__(self):
        self.lock=threading.Lock()
        self.model=None
        self.clear()
    def clear(self):
        self.ref=None
        self.when=0
    def load(self):
        with self.lock:
            if self.model is None:
                import sherpa_onnx as so
                self.model=so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=str(MODEL),num_threads=1,provider='cpu'))
        return self.model
    def vector(self,x):
        model=self.load()
        with self.lock:
            st=model.create_stream()
            st.accept_waveform(16000,np.asarray(x,dtype=np.float32))
            st.input_finished()
            if not model.is_ready(st):return None
            v=np.asarray(model.compute(st),dtype=np.float32)
            return v/(np.linalg.norm(v)+1.e-9)
    def match(self,x,score,th,why):
        if why not in ('command','wake+command (heard)','wake+command','wake','wake (heard)'):return False
        now=time.monotonic()
        if score>=max(.55,th+.10) and len(x)>=19200:
            ref=self.vector(x)
            if ref is not None:self.ref,self.when=ref,now
            return False
        if why!='command' or self.ref is None or now-self.when>90 or not max(.28,th-.12)<=score<th:return False
        v=self.vector(x)
        if v is None:return False
        sim=float(v@self.ref)
        print(f'[voice-check] follow-up similarity {sim:.3f}',flush=True)
        return sim>=.52
