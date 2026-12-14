"""Telemetría local en memoria. No conserva contenido de conversaciones."""
from collections import deque
from time import perf_counter


def seconds(result, key):
    value = result.get(key)
    return value / 1e9 if type(value) in (int, float) and value >= 0 else None


def record_call(engine, result, messages, started, *, first=None, operation='chat', budget=None):
    history = getattr(engine, 'performance_history', None)
    if history is None:
        return None
    rate_time = seconds(result, 'eval_duration')
    output = result.get('eval_count')
    item = {
        'operacion': operation, 'modelo': engine.model,
        'proveedor': getattr(engine, 'backend', 'local'), 'cola_s': seconds(result, 'queue_duration'),
        'caracteres_entrada': sum(len(m.get('content', '')) for m in messages),
        'mensajes': len(messages), 'max_salida': budget,
        'llamada_s': perf_counter() - started,
        'primer_fragmento_s': first,
        'ollama_s': seconds(result, 'total_duration'),
        'carga_s': seconds(result, 'load_duration'),
        'contexto_s': seconds(result, 'prompt_eval_duration'),
        'generacion_s': rate_time,
        'tokens_entrada': result.get('prompt_eval_count'),
        'tokens_cache': result.get('prompt_eval_cached_count'),
        'tokens_salida': output,
        'tokens_s': output / rate_time if type(output) is int and rate_time else None,
        'fin': result.get('done_reason'),
    }
    history.append(item)
    return item


def show(history, limit=1):
    if not history:
        return '[Sin métricas de generación en esta sesión.]'
    def fmt(value, unit=''):
        if value is None:
            return 'no informado'
        return (f'{value:.3f}' if isinstance(value, float) else str(value)) + unit
    blocks = []
    for item in reversed(list(history)[-limit:]):
        blocks.append('\n'.join([
            f"[{item['operacion']} | {item['modelo']} | contexto {item.get('perfil_contexto', 'estructurado')}]",
            f"Preparación local: {fmt(item.get('preparacion_s'), ' s')} | guardado: {fmt(item.get('guardado_s'), ' s')}",
            f"Llamada: {fmt(item['llamada_s'], ' s')} | primer fragmento: {fmt(item['primer_fragmento_s'], ' s')}",
            f"{'Groq' if item.get('proveedor') == 'groq' else 'Ollama'}: {fmt(item['ollama_s'], ' s')} | carga: {fmt(item['carga_s'], ' s')} | cola: {fmt(item.get('cola_s'), ' s')}",
            f"Evaluación de entrada: {fmt(item['contexto_s'], ' s')} | generación: {fmt(item['generacion_s'], ' s')}",
            f"Entrada: {fmt(item['tokens_entrada'])} tokens | caché: {fmt(item['tokens_cache'])} tokens | {item['caracteres_entrada']} caracteres",
            f"Salida: {fmt(item['tokens_salida'])} tokens | {fmt(item['tokens_s'], ' t/s')} | límite: {fmt(item['max_salida'])} | fin: {fmt(item['fin'])}",
            f"Turno del núcleo: {fmt(item.get('turno_s'), ' s')}",
        ]))
    return '\n\n'.join(blocks)
