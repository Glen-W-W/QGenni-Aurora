"""Ciclo de vida del modelo local; separado de la conversación y de SQLite."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.error
import urllib.request

BASE = 'http://localhost:11434'


def api(path, payload=None, timeout=3):
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    request = urllib.request.Request(BASE + path, data=data,
                                     headers={'Content-Type': 'application/json'})
    # Nunca pasar por un proxy de Internet para gestionar el servidor local.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        result = json.load(response)
    if not isinstance(result, dict) or result.get('error'):
        raise RuntimeError(str(result))
    return result


def ollama_path():
    exe = shutil.which('ollama')
    if exe:
        return exe
    if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
        path = Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'Ollama' / 'ollama.exe'
        if path.is_file():
            return str(path)
    raise RuntimeError('No se encontró Ollama. Instálalo o agrégalo al PATH.')


class ModelSession:
    def __init__(self, model):
        self.model = model
        self.owned_server = None
        self.preload_attempted = False

    def reachable(self):
        try:
            result = api('/api/version', timeout=2)
        except urllib.error.HTTPError:
            raise RuntimeError('El puerto 11434 respondió con un error HTTP; revisa Ollama.')
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            return False
        if not isinstance(result.get('version'), str):
            raise RuntimeError('El puerto 11434 no parece corresponder a Ollama.')
        return True

    def start(self):
        if not self.reachable():
            env = os.environ.copy()
            env.update(OLLAMA_HOST='127.0.0.1:11434')
            self.owned_server = subprocess.Popen(
                [ollama_path(), 'serve'], env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            deadline = time.monotonic() + 30
            while not self.reachable():
                if self.owned_server.poll() is not None:
                    raise RuntimeError('Ollama terminó antes de iniciar. Revisa ollama serve.')
                if time.monotonic() >= deadline:
                    raise RuntimeError('Ollama no inició dentro del plazo de conexión.')
                time.sleep(.3)
        self.preload_attempted = True
        result = api('/api/chat', {'model': self.model, 'messages': [],
                                  'stream': False, 'keep_alive': -1,
                                  'options': {'num_ctx': 4096}}, timeout=240)
        if result.get('done') is not True:
            raise RuntimeError('Ollama no confirmó la precarga del modelo.')
        return result

    def close(self):
        """Descarga solo el modelo elegido; termina el servidor si es nuestro."""
        try:
            if self.preload_attempted:
                self.preload_attempted = False
                result = api('/api/generate', {'model': self.model, 'prompt': '',
                                               'stream': False, 'keep_alive': 0}, timeout=30)
                if result.get('done') is not True:
                    raise RuntimeError('Ollama no confirmó la descarga del modelo.')
        finally:
            process, self.owned_server = self.owned_server, None
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
