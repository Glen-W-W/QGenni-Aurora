"""Adaptador de transporte para main.py; no cambia ninguna regla del núcleo."""
import builtins
import json
import os
import sys
import traceback
from contextlib import redirect_stdout, redirect_stderr
from response_profiles import set_profile


def run():
    wire = sys.stdout
    incoming = sys.stdin

    def emit(kind, **fields):
        wire.write(json.dumps({'kind': kind, **fields}, ensure_ascii=True) + '\n')
        wire.flush()

    def emit_safe(kind, **fields):
        try:
            emit(kind, **fields)
        except (OSError, ValueError):
            pass  # La ventana pudo cerrarse: liberar el motor de todas formas.

    class Output:
        encoding = 'utf-8'

        def write(self, value):
            if value:
                emit('output', text=value)
            return len(value)

        def flush(self):
            pass

        def isatty(self):
            return False

    def receive(prompt=''):
        # Cada línea JSON transporta un turno completo, incluso con saltos
        # de línea escapados. El núcleo recibe el texto original en input().
        emit('ready', prompt=prompt)
        line = incoming.readline()
        if not line:
            return '/exit'
        message = json.loads(line)
        value = message['text']
        if not isinstance(value, str):
            raise ValueError('Se esperaba un mensaje de texto.')
        set_profile(message.get('profile', 'auto'))
        return value

    original_input = builtins.input
    status = 0
    session = None
    try:
        builtins.input = receive
        with redirect_stdout(Output()), redirect_stderr(Output()):
            if os.environ.get('GENNI_MANAGED_SESSION') == '1':
                from engine import LanguageModel
                from model_session import ModelSession
                engine = LanguageModel()
                if engine.backend == 'local':
                    session = ModelSession(engine.model)
                    emit('warming')
                    session.start()
            from main import main
            main()
    except Exception:
        status = 1
        emit_safe('error', text=traceback.format_exc())
    finally:
        builtins.input = original_input
        if session is not None:
            emit_safe('unloading')
            try:
                session.close()
            except Exception as exc:
                status = 1
                emit_safe('lifecycle_error', text=f'No se pudo confirmar la descarga del motor: {exc}')
        emit_safe('stopped', code=status)
    return status


if __name__ == '__main__':
    raise SystemExit(run())
