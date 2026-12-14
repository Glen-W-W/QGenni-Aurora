"""Opt-in transport for Groq. No credential files, retries or automatic fallback."""
import json
import os
import re
import urllib.error
import urllib.request

MODEL = 'qwen/qwen3.8-27b'
URL = 'https://api.groq.com/openai/v1/chat/completions'
USER_AGENT = 'QGenni/2.0.1'


def api_key():
    value = os.environ.get('GROQ_API_KEY', '').strip()
    if not re.fullmatch(r'gsk_[A-Za-z0-9]+', value):
        raise ValueError('GROQ_API_KEY ausente o inválida. Configúrala en PowerShell antes de iniciar Genni.')
    return value


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request):
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=60)


def complete(messages, *, budget, temperature, schema=None):
    payload = {'model': MODEL, 'messages': messages, 'max_completion_tokens': budget,
               'temperature': temperature, 'reasoning_effort': 'none', 'stream': False}
    if schema is not None:
        payload.update(reasoning_format='hidden', response_format={'type': 'json_schema',
            'json_schema': {'name': 'genni_result', 'strict': True, 'schema': schema}})
    req = urllib.request.Request(URL, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json; charset=utf-8', 'Accept': 'application/json',
                 'User-Agent': USER_AGENT}, method='POST')
    req.add_unredirected_header('Authorization', 'Bearer ' + api_key())
    try:
        with _open(req) as response:
            result = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        code = exc.code
        # Inspect a bounded error body, never expose raw data or credentials.
        try:
            raw = exc.read(8192).decode('utf-8', errors='replace')
        except (OSError, ValueError):
            raw = ''
        finally:
            exc.close()
        if code == 429:
            raise ValueError('Groq: cuota o límite temporal alcanzado (429). No se reintentará. Puedes reiniciar Genni en modo local.') from None
        if code == 401:
            raise ValueError('Groq: credenciales no aceptadas (401).') from None
        if code == 403:
            if re.search(r'error\s+code\s*:\s*1010\b', raw, re.I):
                raise ValueError('Groq: cliente HTTP rechazado por Cloudflare (403/1010). No se reintentará.') from None
            try:
                error = json.loads(raw).get('error', {})
                error_code = error.get('code')
            except (ValueError, AttributeError, TypeError):
                error_code = None
            if error_code == 'model_permission_denied':
                raise ValueError('Groq: permiso del modelo denegado (403).') from None
            if error_code == 'invalid_api_key':
                raise ValueError('Groq: credenciales no aceptadas (403).') from None
            raise ValueError('Groq: acceso denegado (403); causa no identificada. Revisa permisos o consulta soporte.') from None
        raise ValueError(f'Groq: error HTTP {code}. No se reintentará.') from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError('Groq: conexión fallida o tiempo de espera agotado. No se reintentará.') from None
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError('Groq: respuesta no válida.') from None
    if not isinstance(result, dict) or result.get('error'):
        raise ValueError('Groq: respuesta de error no válida.')
    try:
        choice = result['choices'][0]
        content = choice['message']['content']
        reason = choice['finish_reason']
    except (KeyError, IndexError, TypeError):
        raise ValueError('Groq: respuesta incompleta.') from None
    if not isinstance(content, str) or not content.strip() or reason not in ('stop', 'length'):
        raise ValueError('Groq: no se recibió una respuesta de texto completa.')
    usage = result.get('usage') or {}
    if not isinstance(usage, dict):
        usage = {}
    def ns(key):
        value = usage.get(key)
        return value * 1e9 if type(value) in (int, float) and value >= 0 else None
    details = usage.get('prompt_tokens_details') or {}
    # Common internal representation. Times are normalized to ns (Ollama format).
    return {'message': {'content': content}, 'done': True, 'done_reason': reason,
            'total_duration': ns('total_time'), 'prompt_eval_duration': ns('prompt_time'),
            'eval_duration': ns('completion_time'), 'queue_duration': ns('queue_time'),
            'prompt_eval_count': usage.get('prompt_tokens'), 'eval_count': usage.get('completion_tokens'),
            'prompt_eval_cached_count': details.get('cached_tokens') if isinstance(details, dict) else None}


def structured_completion(engine, payload):
    """Translate only the transport; existing local validators still decide what is saved."""
    if getattr(engine, 'backend', 'local') == 'groq':
        options = payload['options']
        return complete(payload['messages'], budget=options['num_predict'],
                        temperature=options['temperature'], schema=payload['format'])
    request = urllib.request.Request(engine.url, data=json.dumps(payload).encode('utf-8'),
                                    headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.loads(response.read())
