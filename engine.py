"""Motor lingüístico intercambiable: Ollama local o Groq por elección explícita."""
import json
import os
import re
import urllib.request
from collections import deque
from time import perf_counter
from performance import record_call
import groq_backend


DEFAULT_MODEL = 'qwen2.5:7b-instruct-q4_K_M'
ALLOWED_MODELS = {DEFAULT_MODEL, 'gemma4:e4b-it-q4_K_M', 'qwen3.5:4b', 'qwen3.5:9b', 'qwen3.5:9b-q4_K_M'}


def selected_backend():
    backend = os.environ.get('GENNI_BACKEND', '').strip().lower() or 'local'
    if backend not in ('local', 'groq'):
        raise ValueError('GENNI_BACKEND debe ser local o groq.')
    return backend


class LanguageModel:
    def __init__(self):
        # La nube requiere elección explícita al iniciar. Nunca se cambia de proveedor automáticamente.
        self.backend = selected_backend()
        self.performance_history = deque(maxlen=50)
        self.memory_signal_enabled = False
        self.memory_review_requested = False
        if self.backend == 'groq':
            groq_backend.api_key()
            self.model = groq_backend.MODEL
            self.url = groq_backend.URL
            self.keep_alive = None
            return
        self.model = os.environ.get('GENNI_MODEL', '').strip() or DEFAULT_MODEL
        if self.model not in ALLOWED_MODELS:
            raise ValueError('GENNI_MODEL no admitido: usa ' + ', '.join(sorted(ALLOWED_MODELS)) + '.')
        self.url = 'http://localhost:11434/api/chat'
        self.keep_alive = -1 if os.environ.get('GENNI_MANAGED_SESSION') == '1' else '10m'

    def generate(self, messages, *, num_predict=256):
        self.memory_review_requested = False
        if type(num_predict) is not int or not 1 <= num_predict <= 512:
            raise ValueError('Presupuesto de generación inválido.')
        if self.backend == 'groq':
            return self.generate_remote(messages, num_predict)
        payload = {
            'model': self.model, 'messages': messages, 'think': False,
            'stream': True, 'keep_alive': self.keep_alive,
            'options': {'num_ctx': 4096, 'num_predict': num_predict, 'temperature': .7},
        }
        request = urllib.request.Request(self.url, data=json.dumps(payload).encode('utf-8'),
                                         headers={'Content-Type': 'application/json'})
        parts = []
        finished = False
        started = perf_counter()
        first = None
        with urllib.request.urlopen(request, timeout=180) as response:
            for line in response:
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get('error'):
                    raise ValueError(str(chunk['error']))
                content = chunk.get('message', {}).get('content', '')
                if content:
                    if first is None:
                        first = perf_counter() - started
                    print(content, end='', flush=True)
                    parts.append(content)
                if chunk.get('done', False):
                    finished = True
                    record_call(self, chunk, messages, started, first=first, budget=num_predict)
                    if chunk.get('done_reason') == 'length':
                        marker = '\n[Respuesta truncada por el límite de generación.]'
                        print(marker, end='', flush=True)
                        parts.append(marker)
                    break
        print()
        if not finished:
            raise ValueError('Ollama cerró la respuesta antes de completarla.')
        return ''.join(parts)

    def generate_remote(self, messages, num_predict):
        started = perf_counter()
        result = groq_backend.complete(messages, budget=num_predict, temperature=.7)
        content = result['message']['content']
        if self.memory_signal_enabled:
            # Sólo una línea final exacta del modelo solicita revisión; no es una orden de escritura.
            marker = re.search(r'(?:^|\n)\[\[REVISAR_MEMORIA\]\]\s*$', content)
            if marker:
                content = content[:marker.start()].rstrip()
                if not content.strip():
                    raise ValueError('El motor no devolvió una respuesta conversacional.')
                self.memory_review_requested = result['done_reason'] == 'stop'
        # Sin streaming: no reportar un TTFT que no se ha medido.
        record_call(self, result, messages, started, first=None, budget=num_predict)
        print(content, end='', flush=True)
        if result['done_reason'] == 'length':
            marker = '\n[Respuesta truncada por el límite de generación.]'
            print(marker, end='', flush=True)
            content += marker
        print()
        return content
