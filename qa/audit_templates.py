#!/usr/bin/env python3
"""Auditoría de plantillas del bundle de macros 3dwork-klipper.

Replica el mecanismo exacto de klippy:
  - jinja2.Environment('{%', '%}', '{', '}')  (klippy/extras/gcode_macro.py)
  - env.from_string(cuerpo de la opción 'gcode:')  (compilación al cargar)
Cualquier macro cuyo cuerpo no compile = fallo de carga en klippy.
"""
import os, re, sys, glob
import jinja2

ENV = jinja2.Environment('{%', '%}', '{', '}')

SECTION_RE = re.compile(r'^\s*\[([^\]]+)\]\s*$')

def split_macros(text):
    """[(nombre, linea_inicio_gcode, cuerpo_gcode)] por cada [gcode_macro X]."""
    lines = text.splitlines()
    macros = {}   # name -> {'start': n, 'body': [...], 'gcode_line': n|None}
    order = []
    current = None
    in_gcode = False
    for n, line in enumerate(lines, 1):
        m = SECTION_RE.match(line)
        if m:
            current = m.group(1).strip()
            if current.startswith('gcode_macro'):
                current = current.split(None, 1)[1]
                macros[current] = {'gcode_line': None, 'body': []}
                order.append(current)
                in_gcode = False
            else:
                current = None
            continue
        if current is None:
            continue
        rec = macros.get(current)
        if re.match(r'^gcode\s*:', line) and rec['gcode_line'] is None:
            rec['gcode_line'] = n
            rest = line.split(':', 1)[1].strip()
            if rest:
                rec['body'].append(rest)
            in_gcode = True
            continue
        if rec['gcode_line'] is not None and in_gcode:
            # línea indentada (o vacía) = parte del gcode multi-línea
            if (line.startswith((' ', '\t')) or not line.strip()) and not SECTION_RE.match(line):
                rec['body'].append(line)
                continue
            in_gcode = False
    out = []
    for name in order:
        rec = macros[name]
        if rec['body']:
            out.append((name, rec['gcode_line'] or 0, '\n'.join(rec['body'])))
    return out

def main():
    base = sys.argv[1] if len(sys.argv) > 1 else '.'
    files = sorted(glob.glob(os.path.join(base, 'macros', '*.cfg')))
    total = 0
    broken = []
    for f in files:
        text = open(f, encoding='utf-8').read()
        for name, gcode_line, body in split_macros(text):
            total += 1
            try:
                ENV.from_string(body)
            except jinja2.exceptions.TemplateSyntaxError as e:
                body_lines = body.splitlines()
                bad = body_lines[e.lineno - 1] if e.lineno and e.lineno <= len(body_lines) else '?'
                abs_line = gcode_line + (e.lineno or 1)
                broken.append((f, name, abs_line, e.message, bad))
            except Exception as e:
                broken.append((f, name, gcode_line, str(e), '?'))
    print(f"macros auditados: {total}")
    if broken:
        print(f"MACROS CON ERROR DE PLANTILLA: {len(broken)}")
        for f, name, sl, msg, bad in broken:
            print(f"  {f} [{name}] línea {sl}: {msg}\n      → {bad.strip()}")
        return 1
    print("OK: todas las plantillas compilan como en klippy")
    return 0

sys.exit(main())