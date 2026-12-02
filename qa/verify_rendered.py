#!/usr/bin/env python3
"""Verificación de EJECUCIÓN simulada de macros del bundle 3dwork-klipper.

1. Renderiza el cuerpo de cada macro con el entorno jinja EXACTO de klipper
   (jinja2.Environment('{%', '%}', '{', '}')) y un contexto simulado cuyos
   valores salen del propio bundle (macros_var_globals.cfg).
2. Parsea los comandos que usan parámetros key=value (RESPOND,
   SET_GCODE_VARIABLE, SAVE_VARIABLE) con la lógica real de klipper
   (klippy/gcode.py:_get_extended_params) para comprobar que los parámetros
   llegan válidos y MSG no sale vacío.
"""
import os, re, sys, shlex, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import jinja2
ENV = jinja2.Environment('{%', '%}', '{', '}')

# ---- contexto simulado de klipper -----------------------------------------
class N:
    """Numérico (klippy devuelve floats en GetStatusWrapper)."""
    def __init__(self, v): self.s = str(v)
    def __float__(self): return float(self.s)
    def __int__(self): return int(float(self.s))
    def __str__(self): return self.s
    def __repr__(self): return self.s
    def __gt__(self, o): return float(self) > o
    def __ge__(self, o): return float(self) >= o
    def __lt__(self, o): return float(self) < o
    def __le__(self, o): return float(self) <= o
    def __eq__(self, o): return float(self) == o
    def __ne__(self, o): return float(self) != o
    def __hash__(self): return hash(float(self))
    def __truediv__(self, o): return float(self) / o
    def __rtruediv__(self, o): return o / float(self)
    def __mul__(self, o): return float(self) * o
    def __rmul__(self, o): return o * float(self)
    def __add__(self, o): return float(self) + o
    def __radd__(self, o): return o + float(self)
    def __sub__(self, o): return float(self) - o
    def __rsub__(self, o): return o - float(self)
    def __getattr__(self, k): return wrap('')

class S:
    """Texto (klippy devuelve strings)."""
    def __init__(self, v): self.s = str(v)
    def __float__(self): return float(self.s)
    def __int__(self): return int(self.s)
    def __str__(self): return self.s
    def __repr__(self): return self.s
    def __gt__(self, o): return self.s > str(o)
    def __ge__(self, o): return self.s >= str(o)
    def __lt__(self, o): return self.s < str(o)
    def __le__(self, o): return self.s <= str(o)
    def __eq__(self, o): return self.s == str(o)
    def __ne__(self, o): return self.s != str(o)
    def __hash__(self): return hash(self.s)
    def __getattr__(self, k):
        try:
            float(self.s); return wrap('')
        except (TypeError, ValueError): return wrap('')

def wrap(raw):
    try:
        float(raw)
        return N(raw)
    except (TypeError, ValueError):
        return S(raw)

def parse_vars(path):
    """variable_X: valor de macros_var_globals.cfg → {'X': valor}."""
    out = {}
    for line in open(path, encoding='utf-8'):
        m = re.match(r'\s*variable_([A-Za-z0-9_]+)\s*:\s*(.*?)\s*$', line)
        if not m:
            continue
        name, val = m.group(1), m.group(2)
        val = re.split(r'\s+#', val)[0].strip()   # quitar comentario inline
        if val.startswith(('"', "'")) and val.endswith(('"', "'")) and len(val) > 1:
            val = val[1:-1]
        out[name] = val
    return out

VARS_FILE = os.path.join(ROOT, 'macros', 'macros_var_globals.cfg')
VARS = parse_vars(VARS_FILE) if os.path.exists(VARS_FILE) else {}

def parse_language_msgs(path, language='es'):
    """SET_GCODE_VARIABLE ... VARIABLE=msg_x VALUE='"texto"' del bloque de idioma."""
    out = {}
    in_lang = False
    for line in open(path, encoding='utf-8'):
        m_lang = re.search(r"\{%\s*(?:if|elif) enabled_language == \"([a-z]+)\"\s*%\}", line)
        if m_lang:
            in_lang = m_lang.group(1) == language
            continue
        if re.search(r"\{%\s*(elif|endif)", line):
            in_lang = False
            continue
        if not in_lang:
            continue
        m = re.search(r'VARIABLE=(\S+)\s+VALUE="\'"([^"\']*)[\'"]"\s*$', line)
        if m is None:
            m = re.search(r"VARIABLE=(\S+)\s+VALUE='(\"[^\"]*\")'\s*$", line)
        if m and m.group(1).startswith('msg_'):
            out[m.group(1)] = m.group(2).strip('"')
    return out

VARS.update(parse_language_msgs(VARS_FILE, 'es') if os.path.exists(VARS_FILE) else {})

class Child:
    def __init__(self, key): self.key = key
    def __getitem__(self, k): return self._get(k)
    def __getattr__(self, k): return self._get(k)
    def _get(self, k):
        if self.key == 'gcode_macro GLOBAL_VARS':
            if k in SPECIAL:
                return SPECIAL[k]
            return wrap(VARS.get(k, ''))
        if self.key == 'gcode_macro LANGUAGE_GLOBAL_VARS':
            if k in SPECIAL:
                return SPECIAL[k]
            return wrap(VARS.get('msg_' + k, VARS.get(k, '')))
        if self.key == 'toolhead':
            if k == 'axis_maximum':
                return {'x': wrap('250'), 'y': wrap('250'), 'z': wrap('250')}
            if k == 'homed_axes':
                return wrap('xyz')
            if k == 'position':
                return [wrap('0'), wrap('0'), wrap('0'), wrap('0')]
        if self.key == 'gcode_macro ' + CURRENT_MACRO:
            if k in SPECIAL:
                return SPECIAL[k]
        return wrap('')

SPECIAL = {
    'axis_maximum': {'x': wrap('250'), 'y': wrap('250'), 'z': wrap('250')},
    'pause_next_layer': {'enable': wrap(False), 'call': wrap('PAUSE')},
    'pause_at_layer': {'enable': wrap(False), 'layer': wrap(0), 'call': wrap('PAUSE')},
    'items': lambda: [],
}
CURRENT_MACRO = None

class MockPrinter:
    def __getitem__(self, k): return Child(k)
    def __getattr__(self, k):
        if k == 'configfile':
            return CF()
        if k == 'save_variables':
            return SV()
        if k in ('toolhead', 'heater_bed', 'extruder', 'print_stats', 'pause_resume',
                 'fan', 'webhooks', 'probe', 'bed_mesh', 'bltouch', 'idle_timeout'):
            return Child(k)
        return wrap('')

class CF:
    settings = {'extruder': {'max_extrude_only_distance': 50}}
    config = {'bltouch': {'z_offset': 0.2}, 'bed_mesh': None, 'probe': None}

class SV:
    variables = {
        'build_sheet installed': 'build_sheet Test',
        'build_sheet Test': {'name': 'Test', 'offset': 0.1},
        'build_sheet Other': {'name': 'Other', 'offset': -0.1},
    }

class Params(dict):
    PRINT_MIN = '0,0'
    PRINT_MAX = '250,250'
    def __getattr__(self, k):
        if k in ('PRINT_MIN', 'PRINT_MAX'):
            return getattr(Params, k)
        return ''

def printer_context(macro=None):
    global CURRENT_MACRO
    CURRENT_MACRO = (macro or '').upper()
    ctx = {
        'printer': MockPrinter(),
        'params': Params(),
        'action_respond_info': lambda msg='': '',
        'action_emergency_stop': lambda msg='': '',
        'action_raise_error': lambda msg='': (_ for _ in ()).throw(ValueError(msg)),
        'action_call_remote_method': lambda *a, **k: '',
    }
    if macro:
        seg = re.search(r'\[gcode_macro ' + macro + r'\](.*?)(?=\n\[|\Z)', open(CURRENT_FILE, encoding='utf-8').read(), re.S)
        if seg:
            for name, val in re.findall(r'\s*variable_([A-Za-z0-9_]+)\s*:\s*(.+)', seg.group(1)):
                v = val.strip()
                if v.startswith(('"', "'")) and v.endswith(('"', "'")) and len(v) > 1:
                    v = v[1:-1]
                ctx[name] = wrap(v)
    return ctx

# ---- parser real de klipper ------------------------------------------------
def parse_params(rawparams):
    """Réplica de klippy/gcode.py:_get_extended_params."""
    s = shlex.shlex(rawparams, posix=True)
    s.whitespace_split = True
    s.commenters = '#;'
    eparams = [earg.split('=', 1) for earg in s]
    return {k.upper(): v for k, v in eparams}

# ---- extraer macros -------------------------------------------------------
SECTION_RE = re.compile(r'^\s*\[([^\]]+)\]\s*$')
def get_gcode_body(path, macro):
    lines = open(path, encoding='utf-8').read().splitlines()
    rec = None; in_gcode = False
    for line in lines:
        m = SECTION_RE.match(line)
        if m:
            if rec is not None:
                return '\n'.join(rec)
            sec = m.group(1).strip()
            rec = [] if sec == f'gcode_macro {macro}' else None
            continue
        if rec is None:
            continue
        if re.match(r'^gcode\s*:', line):
            rest = line.split(':', 1)[1].strip()
            if rest:
                rec.append(rest)
            in_gcode = True
            continue
        if in_gcode and (line.startswith((' ', '\t')) or not line.strip()) and not SECTION_RE.match(line):
            rec.append(line)
    return '\n'.join(rec or [])

KEYVALUE_CMDS = ('RESPOND', 'SET_GCODE_VARIABLE', 'SAVE_VARIABLE')

def check(path, macro):
    import signal
    global CURRENT_FILE
    CURRENT_FILE = path
    body = get_gcode_body(path, macro)
    if not body.strip():
        return 0
    issues = 0
    def _timeout(signum, frame):
        raise TimeoutError('posible bucle infinito con el mock')
    old = signal.signal(signal.SIGALRM, _timeout)
    signal.setitimer(signal.ITIMER_REAL, 5)
    try:
        out = ENV.from_string(body).render(**printer_context(macro))
    except Exception as e:
        print(f"[{macro}] FALLO AL RENDERIZAR: {e}")
        return 1
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    for n, line in enumerate(out.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split(' ', 1)
        cmd = parts[0].upper()
        raw = parts[1] if len(parts) > 1 else ''
        if cmd not in KEYVALUE_CMDS:
            continue
        try:
            params = parse_params(raw)
        except ValueError as e:
            print(f"[{macro}] línea {n}: NO PARSEA ({line[:90]}): {e}")
            issues += 1
            continue
        if cmd == 'RESPOND':
            msg = params.get('MSG')
            if msg is None:
                print(f"[{macro}] línea {n}: RESPOND sin MSG ({line[:90]})")
                issues += 1
            elif not msg.strip():
                print(f"[{macro}] línea {n}: RESPOND con MSG vacío")
                issues += 1
    return issues

def main():
    import glob
    args = sys.argv[1:]
    total = 0
    n_macros = 0
    if not args:
        for f in sorted(glob.glob(os.path.join(ROOT, 'macros', '*.cfg'))):
            for name in re.findall(r'\[gcode_macro\s+([A-Za-z0-9_]+)\]', open(f, encoding='utf-8').read()):
                total += check(f, name); n_macros += 1
    else:
        i = 0
        while i < len(args):
            f = args[i]
            for m in args[i + 1:]:
                if m.endswith('.cfg'):
                    break
                total += check(f, m); n_macros += 1; i += 1
            i += 1
    if total:
        print(f"TOTAL PROBLEMAS: {total} (de {n_macros} macros)")
        return 1
    print(f"OK: {n_macros} macros renderizados y parseados con el parser real de klipper")
    return 0

if __name__ == '__main__':
    sys.exit(main())