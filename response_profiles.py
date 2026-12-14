"""Presupuesto conversacional por turno; no forma parte de la identidad."""
from contextvars import ContextVar

PROFILES = {
    'fast': ('Rápido', 'Hasta 96 tokens'),
    'auto': ('Equilibrado', 'Presupuesto adaptativo original'),
    'detail': ('Detallado', 'Hasta 512 tokens'),
}
_current = ContextVar('genni_response_profile', default='auto')


def set_profile(value):
    if not isinstance(value, str) or value not in PROFILES:
        raise ValueError('Perfil de respuesta inválido.')
    _current.set(value)


def current_profile():
    return _current.get()


def token_budget(original, mode, profile):
    if profile == 'fast':
        return min(original, 96)
    if profile == 'detail' and mode in {'conversacion', 'analisis'}:
        # No alargar saludos, listas simples o elecciones breves.
        return min(512, original * 2)
    return original
