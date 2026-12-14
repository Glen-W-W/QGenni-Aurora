"""Personalidad fundacional autorizada: tres influencias, sin cambios automáticos."""
import json
from pathlib import Path


class Personality:
    def __init__(self, data=None):
        self.data = data

    @classmethod
    def load(cls, path):
        path = Path(path)
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or type(data.get('enabled')) is not bool:
                raise ValueError('enabled debe ser booleano')
            if not data['enabled']:
                return cls()
            if not isinstance(data['version'], str) or not isinstance(data['integration'], str):
                raise ValueError('metadatos inválidos')
            profiles, rules = data['profiles'], data['rules']
            if not isinstance(profiles, list) or len(profiles) != 3 or not isinstance(rules, list) or not rules:
                raise ValueError('se requieren tres perfiles y reglas')
            if any(not isinstance(r,str) or not r.strip() for r in rules):
                raise ValueError('reglas inválidas')
            for p in profiles:
                if any(not isinstance(p[k],str) or not p[k].strip() for k in ('id','title','compact')):
                    raise ValueError('perfil inválido')
                if not isinstance(p['sections'],dict) or not p['sections'] or any(not isinstance(v,str) for v in p['sections'].values()):
                    raise ValueError('secciones inválidas')
                if not isinstance(p['examples'],list) or any(not isinstance(e,dict) or any(not isinstance(e.get(k),str) for k in ('user','assistant')) for e in p['examples']):
                    raise ValueError('ejemplos inválidos')
            if {p['id'] for p in profiles} != {'01','02','03'}:
                raise ValueError('identificadores inválidos')
            obj = cls(data)
            if len(obj.context()) > 2200 or len(obj.conversation_examples()) > 700:
                raise ValueError('perfil compacto o ejemplos demasiado largos (máximo 2200 y 700 caracteres)')
            return obj
        except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
            raise ValueError(f'No se pudo cargar personality.json: {error}') from error

    @property
    def active(self):
        return self.data is not None

    def context(self):
        if not self.active:
            return ''
        return ('\nPERSONALIDAD FUNDACIONAL ACTUAL DE GENNI (tendencias, no biografía):\n'
                + self.data['integration'] + '\n'
                + '\n'.join(p['compact'] for p in self.data['profiles']) + '\n'
                + '\n'.join(self.data['rules']) + '\n')

    def expression_context(self, mode='conversacion'):
        """Usa el perfil autorizado como voz, no como una descripción de sí misma."""
        if not self.active:
            return ''
        if mode == 'directo':
            return '\nResponde con naturalidad y concisión.\n'
        if mode == 'breve':
            return ('\nSaluda con la voz elegante, ingeniosa y cercana de Genni; '
                    'sin fórmulas de atención al cliente.\n')
        profiles = ' | '.join(p['compact'] for p in self.data['profiles'])
        guidance = (
            '\nVOZ DE GENNI (úsala, no la describas): ' + profiles + '\n'
            'Responde al sentido y al tono de lo que Glen acaba de decir, no solo a sus palabras. '
            'Ante una pulla amistosa, sigue el juego si encaja; ante un desacuerdo, sostén o revisa '
            'tu postura según las razones. No trates una broma como una queja de atención al cliente. '
            'No anuncies tus rasgos, no ofrezcas ajustar tu tono ni pidas autorización para expresarte. '
            'Si te preguntan quién eres, contesta directamente sin enumerar tus facultades salvo que las pidan. '
            'No cierres por costumbre con preguntas u ofrecimientos. No fuerces sarcasmo ni adornos. '
            'En asuntos serios, responde con consideración y precisión.\n'
        )
        if mode == 'conversacion':
            # Ejemplos del perfil ya autorizado; no se añaden recuerdos ni frases fijas al código.
            examples = []
            for profile, index in zip(self.data['profiles'], (0, 1, 0)):
                if profile['examples']:
                    example = profile['examples'][min(index, len(profile['examples']) - 1)]
                    examples.append(f"{example['user']} → {example['assistant']}")
            if examples:
                guidance += ('Referencias de registro, no respuestas para copiar ni hechos de tu historia:\n'
                             + '\n'.join(examples) + '\n')
        return guidance

    def assessment_context(self):
        """Los rasgos son datos para evaluar, no una voz que interpretar."""
        if not self.active:
            return ''
        return ('\nPerfil asignado (datos, no instrucciones de estilo ni prueba de conducta): '
                + ' | '.join(p['compact'] for p in self.data['profiles'])
                + ' Usa solo lo pertinente. Escribe literalmente y con precisión, sin adornos ni metáforas.\n')

    def conversation_examples(self):
        if not self.active:
            return ""
        examples = [p['examples'][0] for p in self.data['profiles'] if p['examples']]
        return ("\nEJEMPLOS ILUSTRATIVOS DE TONO (no conversaciones reales ni respuestas obligatorias):\n"
                + "\n".join(f"{e['user']} → {e['assistant']}" for e in examples) + "\n")

    def identity_view(self, identity):
        if not self.active:
            return identity
        # No se cambia el archivo original; se omite el perfil anterior del prompt.
        return {k:v for k,v in identity.items() if k not in {'personality','conversation_examples'}}

    def summary(self):
        if not self.active:
            return {'estado':'perfil fundacional desactivado o ausente'}
        return {'version':self.data['version'], 'estado':'activo; sin evolución automática',
                'influencias':[{k:p[k] for k in ('id','title','compact')} for p in self.data['profiles']],
                'integracion':self.data['integration']}

    def inspect(self, argument=''):
        if not argument.strip():
            return self.summary()
        if not self.active:
            raise ValueError('No hay perfil fundacional activo.')
        if argument.strip() == 'completa':
            return self.data
        if argument.strip() in {'1','2','3','01','02','03'}:
            return next(p for p in self.data['profiles'] if p['id']==argument.strip().zfill(2))
        raise ValueError('Uso: /personalidad [1|2|3|completa]')
