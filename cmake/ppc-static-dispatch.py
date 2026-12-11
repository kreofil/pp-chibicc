#!/usr/bin/env python3
"""Freeze resolved all-closed PPC tables in an explicitly closed LLVM program.

Inputs must be raw ppchibicc LLVM translation units with v2 dispatch metadata.
The closed-program contract includes every PPC registration module. Native C
inputs are linked later under an explicit interface without PPC registrations.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("ppc_dispatch_report", Path(__file__).with_name("ppc-dispatch-report.py"))
dispatch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatch)
state_spec = importlib.util.spec_from_file_location("ppc_static_state", Path(__file__).with_name("ppc-static-state.py"))
state = importlib.util.module_from_spec(state_spec)
state_spec.loader.exec_module(state)
closure_spec = importlib.util.spec_from_file_location("ppc_close_types", Path(__file__).with_name("ppc-close-types.py"))
type_closure = importlib.util.module_from_spec(closure_spec)
closure_spec.loader.exec_module(type_closure)

NAME = r'@(?:"(?:\\[0-9A-Fa-f]{2}|[^"\\])*"|[-a-zA-Z$._0-9]+)'
TOKENS = re.compile(NAME + r'|"(?:\\[0-9A-Fa-f]{2}|[^"\\])*"|;[^\n]*')
LOCAL = re.compile(r'%[-a-zA-Z$._0-9]+')
FUNCTION = re.compile(r'^define ([^\n]+) \{\n(.*?)^\}\n', re.M | re.S)
ENTRY = re.compile(r'\{ i32, ptr, ptr \} \{ i32 (\d+), ptr ('+NAME+r'), ptr null \}')
ROLES = {"allocate": ("ctors", 201), "release": ("dtors", 201),
         "handler": ("ctors", 301), "default": ("ctors", 301), "check": ("ctors", 351),
         "stub": ("ctors", 361)}
# Known runtime APIs need no project-specific external C declaration.
C_FUNCTIONS = set("""abort exit _Exit _exit atexit __assert_fail __errno_location
malloc calloc realloc reallocarray free aligned_alloc posix_memalign
memcpy memmove memset memcmp memchr strlen strnlen strcmp strncmp strcpy strncpy
strcat strncat strchr strrchr strstr strdup strndup atoi atol atoll strtol strtoul
strtoll strtoull strtod strtof strtold abs labs llabs
printf fprintf sprintf snprintf vprintf vfprintf vsprintf vsnprintf dprintf vdprintf
puts putchar fputs fputc getchar fgets fgetc fwrite fread fflush fopen fclose
fseek ftell rewind feof ferror clearerr perror remove rename qsort bsearch
time clock clock_gettime gettimeofday rand srand read write close open lseek
getenv setenv unsetenv isatty getpid sleep usleep nanosleep
tcgetattr tcsetattr select system
sqrt sqrtf sqrtl sin cos tan exp log pow fabs fabsf fabsl floor ceil fmod
""".split())
C_DATA = {"stdin", "stdout", "stderr", "environ"}
TARGET = 'x86_64-pc-linux-gnu'
LAYOUT = 'e-m:e-p270:32:32-p271:32:32-p272:64:64-i64:64-f80:128-n8:16:32:64-S128'
CLOSED_OBJECT_HEADER = b'; ppchibicc closed-program object v1\n'


def symbol(token):
    return dispatch.unescape(token[2:-1]) if token.startswith('@"') else token[1:]


def quoted(name):
    return '@"' + ''.join('\\%02X' % byte for byte in name.encode('utf-8')) + '"'


def globals_in(text):
    return [symbol(m[0]) for m in TOKENS.finditer(text) if m[0].startswith('@')]


def code(line):
    for match in TOKENS.finditer(line):
        if match[0].startswith(';'):
            return line[:match.start()]
    return line


def functions(text):
    result = {}
    for match in FUNCTION.finditer(text):
        name = globals_in(match[1])[0]
        if name in result:
            raise ValueError("duplicate function definition " + name)
        result[name] = dict(header=match[1], body=match[2], span=match.span())
    return result


def metadata(text):
    root = re.search(r'^!ppchibicc\.dispatch = !\{([^\n]*)\}$', text, re.M)
    if not root:
        raise ValueError("dispatch metadata root is missing")
    nodes = dict(re.findall(r'^!(\d+) = !\{([^\n]*)\}$', text, re.M))
    return [(ident, dispatch.fields(nodes[ident])) for ident in re.findall(r'!(\d+)', root[1])]


def initializers(text):
    arrays = {}
    for kind in ("ctors", "dtors"):
        match = re.search(r'^@llvm\.global_'+kind+r' = appending global \[(\d+) x \{ i32, ptr, ptr \}\] \[([^\n]*)\]$', text, re.M)
        if not match:
            if re.search(r'^@llvm\.global_'+kind+r'\b', text, re.M):
                raise ValueError("unsupported initializer array " + kind)
            arrays[kind] = []
            continue
        entries = list(ENTRY.finditer(match[2]))
        if len(entries) != int(match[1]) or ENTRY.sub('', match[2]).strip(' ,'):
            raise ValueError("unsupported initializer entries " + kind)
        arrays[kind] = [(int(entry[1]), symbol(entry[2]), entry[0]) for entry in entries]
    return arrays


def audit_runtime(text, families, opaque_runtime):
    fns = functions(text)
    arrays = initializers(text)
    owners = {}
    for family in families:
        expected = Counter(allocate=1, release=1,
            handler=sum(h["coordinates"] is not None for h in family["handlers"]),
            default=int(any(h["coordinates"] is None for h in family["handlers"])),
            check=int(not any(h["coordinates"] is None for h in family["handlers"])))
        actual = Counter(r["role"] for r in family["runtime"])
        if any(r['symbol'] in opaque_runtime for r in family['runtime']):
            expected['stub'] = expected.pop('check')
        if actual != +expected:
            raise ValueError("incomplete runtime description for " + family["name"])
        targets = {h["symbol"] for h in family["handlers"]}
        for runtime in family["runtime"]:
            name, role = runtime["symbol"], runtime["role"]
            if name in owners or name not in fns or role not in ROLES:
                raise ValueError("invalid runtime function " + str(name))
            fn = fns[name]
            if not re.fullmatch(r'internal void '+NAME+r'\(\)', fn["header"]):
                raise ValueError("runtime function is not an internal void function: " + name)
            kind, priority = ROLES[role]
            occurrences = [(k, p) for k, entries in arrays.items() for p, n, _ in entries if n == name]
            if occurrences != [(kind, priority)]:
                raise ValueError("runtime initializer priority/ownership mismatch: " + name)
            allowed_calls = {"allocate": {"calloc", "dprintf", "abort"}, "release": {"free"},
                             "check": {"dprintf", "abort"}, "handler": set(), "default": set(), "stub": set()}[role]
            extra = opaque_runtime.get(name, {})
            if role == 'stub' and not extra.get('fallback'):
                raise ValueError('opaque fallback description is missing: '+name)
            for line in fn["body"].splitlines():
                refs = set(globals_in(line))
                allowed = targets | {family["table"]} | allowed_calls
                allowed |= set(extra.get('bindings', []))
                if role == 'stub':
                    allowed.add(extra['fallback'])
                if role in ("allocate", "check"):
                    allowed |= {ref for ref in refs if ref.startswith('.L..')}
                if not refs <= allowed:
                    raise ValueError("unaccounted runtime side effect: " + name)
                if re.search(r'\bcall\b', code(line)) and (not refs or globals_in(line)[0] not in allowed_calls):
                    raise ValueError("unexpected call in runtime function: " + name)
            owners[name] = family["name"]
    return owners


def audit_reads(body, tables):
    # Reject stores and escapes of either the table cell address or its data
    # pointer. Loading a handler from a table slot ends address propagation.
    instructions = [code(line).strip() for line in body.splitlines()]
    tainted = set()
    roots = set()
    for line in instructions:
        refs = set(globals_in(line)) & tables
        if refs:
            match = re.fullmatch(r'(%[-a-zA-Z$._0-9]+) = load ptr, ptr ('+NAME+r'), align \d+', line)
            if not match or refs != {symbol(match[2])}:
                raise ValueError("dispatch table address is written or escapes: " + ', '.join(sorted(refs)))
            tainted.add(match[1])
            roots.add(line)
    allowed = {"getelementptr", "ptrtoint", "inttoptr", "bitcast", "add", "sub", "mul",
               "shl", "lshr", "ashr", "and", "or", "xor", "select", "phi"}
    progress = True
    while progress:
        progress = False
        for line in instructions:
            assignment = re.match(r'(%[-a-zA-Z$._0-9]+) = (\w+)\b(.*)', line)
            if not assignment or assignment[2] not in allowed:
                continue
            if set(LOCAL.findall(assignment[3])) & tainted and assignment[1] not in tainted:
                tainted.add(assignment[1])
                progress = True
    for line in instructions:
        if line in roots:
            continue
        assignment = re.match(r'(%[-a-zA-Z$._0-9]+) = (.*)', line)
        rhs = assignment[2] if assignment else line
        used = set(LOCAL.findall(rhs)) & tainted
        if not used:
            continue
        op = rhs.split()[0]
        if assignment and op in allowed:
            continue
        if assignment and re.fullmatch(r'load ptr, ptr %[-a-zA-Z$._0-9]+, align \d+', rhs):
            continue
        raise ValueError("dispatch table data is written, observed or escapes: " + line)


def audit_uses(text, tables, removed):
    fns = functions(text)
    outside = text
    for name, fn in sorted(fns.items(), key=lambda item: item[1]["span"][0], reverse=True):
        if name not in removed:
            audit_reads(fn["body"], tables)
            if set(globals_in(fn["body"])) & set(removed):
                raise ValueError("runtime initializer is called outside startup: " + name)
        start, end = fn["span"]
        outside = outside[:start] + outside[end:]
    for line in outside.splitlines():
        refs = set(globals_in(line))
        if not refs & (tables | set(removed)) or line.startswith('!'):
            continue
        if not refs & tables and (line.startswith('@llvm.global_ctors =') or line.startswith('@llvm.global_dtors =')):
            continue
        if re.fullmatch('('+NAME+r') = common global \[8 x i8\] zeroinitializer, align 8', line):
            if globals_in(line)[0] in tables and len(refs) == 1:
                continue
        raise ValueError("unaccounted global reference to dispatch state: " + line[:160])


def c_interface(functions, data):
    functions, data = set(functions), set(data)
    for name in functions | data:
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', name) or name.startswith('__ppc_'):
            raise ValueError('invalid or reserved external C symbol: '+name)
    if functions & (data | C_DATA) or data & C_FUNCTIONS:
        raise ValueError('external C function/data declarations conflict')
    return functions, data


def check_externals(text, c_functions=(), c_data=()):
    c_functions, c_data = c_interface(c_functions, c_data)
    externals = []
    for line in text.splitlines():
        if line.startswith('declare '):
            refs = globals_in(line)
            if not refs:
                raise ValueError("unsupported external declaration")
            name = refs[0]
            if name in c_data:
                raise ValueError('external C data declared as a function in LLVM: '+name)
            if name not in C_FUNCTIONS | c_functions and not name.startswith('llvm.'):
                raise ValueError("external function is outside the supported closed-program runtime: " + name+
                                 "; provide a user LLVM module or declare --closed-c-function="+name+
                                 " for a plain-C library without PPC registrations")
            externals.append(name)
        elif re.match('^'+NAME+r' = (?:external|extern_weak) ', line):
            name = globals_in(line)[0]
            if name in c_functions:
                raise ValueError('external C function declared as data in LLVM: '+name)
            if name not in C_DATA | c_data:
                raise ValueError("external data requires a user LLVM module or --closed-c-data="+name)
            externals.append(name)
    return sorted(set(externals))


def check_completeness(report):
    """Prove coverage independently of the static-table size limit.

    A sparse set of registered coordinates is enough: enumerate only the first
    few gaps in sorted flat indices, never the Cartesian product of the axes.
    Open/opaque or otherwise untrusted descriptions keep their runtime checks.
    """
    checked = []
    for family in report['functions']:
        status = family['status']
        if not family['axes'] or family['excluded_units']:
            continue
        if status not in ('resolved', 'incomplete', 'limited'):
            continue
        # A limited report has exactly one issue when its only obstacle is
        # enumeration size. Other issues prevent a completeness proof.
        if status == 'limited' and len(family['issues']) != 1:
            continue
        registrations = family['registrations']
        definitions = {dispatch.handler_key(h) for h in registrations
                       if h['symbol'] and h['definition'] and h['ir_definition']}
        has_default = any(h['coordinates'] is None and dispatch.handler_key(h) in definitions
                          for h in registrations)
        if not has_default:
            extents = [axis['extent'] for axis in family['axes']]
            covered = set()
            for handler in registrations:
                coords = handler['coordinates']
                if coords is None or dispatch.handler_key(handler) not in definitions:
                    continue
                index = 0
                for coord, extent in zip(coords, extents):
                    index = index*extent+coord
                covered.add(index)
            missing = family['cell_count']-len(covered)
            if missing:
                samples, start = [], 0
                for stop in [*sorted(covered), family['cell_count']]:
                    for index in range(start, min(stop, start+8-len(samples))):
                        coords = []
                        for extent in reversed(extents):
                            index, coord = divmod(index, extent)
                            coords.append(coord)
                        labels = [axis['type']+'.'+axis['alternatives'][coord]
                                  for axis, coord in zip(family['axes'], reversed(coords))]
                        samples.append('('+', '.join(labels)+')')
                    if len(samples) == 8:
                        break
                    start = stop+1
                suffix = '\n  ...' if missing > len(samples) else ''
                raise ValueError("missing required PPC handlers for '"+family['name']+"': "+
                                 str(missing)+' of '+str(family['cell_count'])+' combinations\n  '+
                                 '\n  '.join(samples)+suffix)
        checked.append(dict(name=family['name'], cell_count=family['cell_count'],
                            coverage='default' if has_default else 'concrete'))
    return checked


def metadata_line(ident, fields):
    operands = []
    for kind, value in fields:
        if kind == 'string':
            escaped = ''.join(chr(b) if 32 <= b < 127 and b not in (34, 92) else '\\%02X' % b
                              for b in value.encode('utf-8'))
            operands.append('!"'+escaped+'"')
        elif kind == 'ptr':
            operands.append('ptr '+(quoted(value) if value else 'null'))
        else:
            operands.append(kind+' '+str(value))
    return '!'+str(ident)+' = !{'+', '.join(operands)+'}\n'


def registry_records(text):
    root = re.search(r'^!ppchibicc\.registry = !\{([^\n]*)\}\n', text, re.M)
    if not root:
        return []
    nodes = dict(re.findall(r'^!(\d+) = !\{([^\n]*)\}$', text, re.M))
    ids = re.findall(r'!(\d+)', root[1])
    if len(ids) != len(set(ids)) or re.sub(r'!\d+|[\s,]', '', root[1]):
        raise ValueError('invalid registry metadata root')
    shapes = {'family': 'string string string string string i32 ptr',
              'axis': 'string string string string i32 string ptr',
              'handler': 'string string string string string ptr i1 i1',
              'runtime': 'string string string string string ptr',
              'fallback': 'string string string string ptr'}
    result = []
    for ident in ids:
        if ident not in nodes:
            raise ValueError('missing registry metadata node')
        fields = dispatch.fields(nodes[ident])
        if len(fields) < 2 or fields[0] != ('string', 'ppchibicc.registry.v1') or fields[1][1] not in shapes:
            raise ValueError('unsupported registry metadata')
        values = dispatch.values(fields, shapes[fields[1][1]])
        result.append((ident, fields, values))
    return result


def resolve_opaque(text, static_types):
    """Normalize forward registry views against complete const definitions.

    Existing v2 excluded records stay conservative in standalone reports and
    legacy IR. An explicit complete program can supply the missing layouts.
    Static state readiness is a separate prerequisite for freezing a table.
    """
    root = re.search(r'^!ppchibicc\.registry = !\{([^\n]*)\}\n', text, re.M)
    if not root:
        return text, {}, []
    nodes = dict(re.findall(r'^!(\d+) = !\{([^\n]*)\}$', text, re.M))
    ids = re.findall(r'!(\d+)', root[1])
    groups = {}
    for ident, fields, values in registry_records(text):
        groups.setdefault((values[2], values[3]), []).append((ident, fields, values))
    described_types = {}
    tag_bindings = {}
    for _, row in state.records(text, argparse.Namespace(dispatch=dispatch)):
        if row[1] == 'type':
            described_types.setdefault(row[3], []).append(row)
        elif row[1] == 'tag':
            tag_bindings.setdefault(row[3], set()).add(row[5])
    closed = {}
    for name, rows in described_types.items():
        complete = [row for row in rows if row[4] != 'opaque' and row[5]]
        if complete:
            row = complete[0]
            labels = {}
            for part in row[9].split(';'):
                bits = part.split(':')
                if len(bits) < 2 or not bits[0].isdigit():
                    raise ValueError('invalid closed specialization labels: '+name)
                index = int(bits[0])
                if index in labels and labels[index] != bits[1]:
                    raise ValueError('conflicting closed specialization labels: '+name)
                labels[index] = bits[1]
            if set(labels) != set(range(row[6])) or row[4] not in ('case', 'enum', 'nullptr', 'union'):
                raise ValueError('incomplete closed specialization labels: '+name)
            closed[name] = (row, labels, {r[10] for r in rows if r[10]})
    records = metadata(text)
    exclusions = {(r[2][1], r[3][1]): ident for ident, r in records if r[1] == ('string', 'excluded')}
    units = {r[2][1] for _, r in records if r[1] == ('string', 'unit')}
    drop_dispatch, drop_registry, additions, opaque_runtime, resolved = set(), set(), [], {}, []
    next_id = 1+max(map(int, nodes), default=-1)

    def emit(fields):
        nonlocal next_id
        additions.append((str(next_id), metadata_line(next_id, fields)))
        next_id += 1

    for key, rows in sorted(groups.items()):
        source, name = key
        if source not in units or key not in exclusions:
            raise ValueError('registry has no matching excluded view: '+name)
        headers = [r for _, _, r in rows if r[1] == 'family']
        if len(headers) != 1 or headers[0][5] < 1 or not headers[0][6]:
            raise ValueError('invalid registry family: '+name)
        arity = headers[0][5]
        axes = [r for _, _, r in rows if r[1] == 'axis']
        if len(axes) != arity or {r[4] for r in axes} != set(range(arity)):
            raise ValueError('incomplete registry axes: '+name)
        if any(axis[5] not in closed or not any(r[2] == source for r in described_types[axis[5]]) for axis in axes):
            continue
        bindings = set()
        for axis in axes:
            if axis[6] not in closed[axis[5]][2]:
                raise ValueError('registry count binding disagrees with closed type: '+name)
            bindings.add(axis[6])
            bindings.update(tag_bindings.get(axis[5], []))
        fallbacks = [r[4] for _, _, r in rows if r[1] == 'fallback']
        if len(fallbacks) > 1:
            raise ValueError('duplicate registry fallback: '+name)
        for ident, fields, row in rows:
            drop_registry.add(ident)
            kind = row[1]
            if kind == 'fallback':
                continue
            if kind == 'axis':
                ty, labels, _ = closed[row[5]]
                prefix = [('string', 'ppchibicc.dispatch.v2'), *fields[1:5]]
                emit(prefix+[('string', row[5]), ('string', ty[4]), ('i32', ty[6]),
                             ('i32', ty[7]), ('i32', ty[8]),
                             ('string', ';'.join(str(i)+':'+labels[i] for i in range(ty[6])))])
            else:
                if kind == 'runtime':
                    if row[4] not in ROLES or not row[5] or row[5] in opaque_runtime:
                        raise ValueError('invalid opaque runtime ownership: '+name)
                    opaque_runtime[row[5]] = dict(bindings=sorted(bindings), fallback=fallbacks[0] if fallbacks else None)
                emit([('string', 'ppchibicc.dispatch.v2'), *fields[1:]])
        drop_dispatch.add(exclusions[key])
        resolved.append(dict(source=source, name=name,
                             types=[r[5] for r in sorted(axes, key=lambda r: r[4])],
                             static_state=all(r[5] in static_types for r in axes)))
    edits = []
    for ident in drop_dispatch | drop_registry:
        match = re.search('^!'+ident+r' = [^\n]*\n', text, re.M)
        edits.append((match.start(), match.end(), ''))
    dispatch_root = re.search(r'^!ppchibicc\.dispatch = !\{[^\n]*\}\n', text, re.M)
    kept = [ident for ident, _ in records if ident not in drop_dispatch]+[i for i, _ in additions]
    edits.append((dispatch_root.start(), dispatch_root.end(), '!ppchibicc.dispatch = !{'+', '.join('!'+i for i in kept)+'}\n'))
    kept = [i for i in ids if i not in drop_registry]
    edits.append((root.start(), root.end(), '!ppchibicc.registry = !{'+', '.join('!'+i for i in kept)+'}\n' if kept else ''))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start]+replacement+text[end:]
    return text+''.join(line for _, line in additions), opaque_runtime, resolved


def transform(text, module_path, families, entry, opaque_runtime=None, c_functions=(), c_data=()):
    chosen = {family["name"] for family in families}
    _, descriptors = dispatch.read_module(module_path)
    selected = [f for f in descriptors if f["name"] in chosen]
    removed = audit_runtime(text, selected, opaque_runtime or {})
    tables = {family["table"] for family in families}
    audit_uses(text, tables, removed)
    fns = functions(text)
    if entry not in fns and entry not in c_functions:
        raise ValueError("program entry definition is missing: " + entry)
    externals = check_externals(text, c_functions, c_data)
    targets = {cell["handlers"][0]["symbol"] for f in families for cell in f["cells"]}
    edits = []
    for name, fn in fns.items():
        start, end = fn["span"]
        if name in removed:
            edits.append((start, end, ''))
        elif name in targets and not fn["header"].startswith('internal '):
            if re.search(r'\b(weak|linkonce|available_externally|external|comdat)\b', fn["header"]):
                raise ValueError("unsupported handler linkage: " + name)
            edits.append((start, start+len('define '), 'define internal '))
    arrays = initializers(text)
    for kind, entries in arrays.items():
        match = re.search(r'^@llvm\.global_'+kind+r' = [^\n]*\n', text, re.M)
        if not match:
            continue
        kept = [raw for _, name, raw in entries if name not in removed]
        replacement = ('@llvm.global_'+kind+' = appending global ['+str(len(kept))+
            ' x { i32, ptr, ptr }] ['+', '.join(kept)+']\n') if kept else ''
        edits.append((match.start(), match.end(), replacement))
    for family in families:
        table = family["table"]
        token = next(m[0] for m in TOKENS.finditer(text) if m[0].startswith('@') and symbol(m[0]) == table)
        match = re.search('^'+re.escape(token)+r' = common global \[8 x i8\] zeroinitializer, align 8\n', text, re.M)
        if not match:
            raise ValueError("dispatch table is not an unmodified common cell: " + table)
        array = '.L.ppc_static.'+family["name"]
        if array in globals_in(text):
            raise ValueError("static table name collision: " + array)
        values = ', '.join('ptr '+quoted(cell["handlers"][0]["symbol"]) for cell in family["cells"])
        definition = (quoted(array)+' = private unnamed_addr constant ['+str(family["cell_count"])+
            ' x ptr] ['+values+'], align 8\n'+quoted(table)+' = internal constant ptr '+quoted(array)+', align 8\n')
        edits.append((match.start(), match.end(), definition))
    records = metadata(text)
    remove_ids = {ident for ident, record in records if record[1] == ('string', 'runtime') and record[3][1] in chosen}
    for ident in remove_ids:
        match = re.search('^!'+ident+r' = [^\n]*\n', text, re.M)
        edits.append((match.start(), match.end(), ''))
    root = re.search(r'^!ppchibicc\.dispatch = !\{[^\n]*\}\n', text, re.M)
    edits.append((root.start(), root.end(), '!ppchibicc.dispatch = !{'+', '.join('!'+i for i, _ in records if i not in remove_ids)+'}\n'))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start]+replacement+text[end:]
    return text, dict(removed_runtime=sorted(removed), sealed_handlers=sorted(targets),
                      external_runtime_symbols=externals)


def run(tool, *args):
    result = subprocess.run([str(tool), *map(str, args)], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise ValueError(str(tool)+" failed:\n"+result.stderr)
    return result.stdout


def atomic_outputs(outputs):
    prepared = []
    try:
        for path, data in outputs:
            if path.is_dir():
                raise ValueError('output is a directory: '+str(path))
            fd, temporary = tempfile.mkstemp(prefix='.'+path.name+'.', dir=path.parent)
            prepared.append((temporary, path))
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                stream.write(data)
        for temporary, path in prepared:
            os.replace(temporary, path)
    finally:
        for temporary, _ in prepared:
            if os.path.exists(temporary):
                os.unlink(temporary)


def archive_members(raw, label):
    """Read regular GNU/BSD ar without extracting member-supplied paths."""
    if raw.startswith(b'!<thin>\n'):
        raise ValueError('thin IR archives are unsupported; create a regular archive: '+label)
    if not raw.startswith(b'!<arch>\n'):
        raise ValueError('not a regular IR archive: '+label)
    offset, members, names = 8, [], None
    while offset < len(raw):
        header = raw[offset:offset+60]
        if len(header) != 60 or header[58:] != b'`\n' or not header[48:58].strip().isdigit():
            raise ValueError('malformed archive header: '+label)
        size = int(header[48:58].strip())
        offset += 60
        end = offset + size
        if end + size % 2 > len(raw) or (size % 2 and raw[end:end+1] != b'\n'):
            raise ValueError('truncated archive member or invalid padding: '+label)
        name, payload = header[:16].rstrip(), raw[offset:end]
        offset = end + size % 2
        if name == b'//':
            if names is not None:
                raise ValueError('duplicate archive name table: '+label)
            names = payload
        else:
            members.append((name, payload))
    result = []
    for name, payload in members:
        if name in (b'/', b'/SYM64/'):
            continue
        if name.startswith(b'#1/'):
            if not name[3:].isdigit() or int(name[3:]) > len(payload):
                raise ValueError('invalid BSD archive name: '+label)
            length = int(name[3:])
            name, payload = payload[:length].rstrip(b'\0'), payload[length:]
        elif name.startswith(b'/'):
            if not name[1:].isdigit() or names is None or int(name[1:]) >= len(names):
                raise ValueError('invalid GNU archive name reference: '+label)
            start = int(name[1:])
            if start and names[start-1:start] != b'\n':
                raise ValueError('invalid GNU archive name boundary: '+label)
            end = names.find(b'\n', start)
            if end < 0:
                raise ValueError('unterminated GNU archive name: '+label)
            name = names[start:end]
            if name.endswith(b'/'):
                name = name[:-1]
        else:
            if name.endswith(b'/'):
                name = name[:-1]
        if name in (b'__.SYMDEF', b'__.SYMDEF SORTED', b'__.SYMDEF_64', b'__.SYMDEF_64 SORTED'):
            continue
        if not name or b'\0' in name:
            raise ValueError('invalid archive member name: '+label)
        result.append((name.decode('utf-8'), payload))
    return result


def expand_archives(paths, archives, work):
    expanded, origins, records = list(paths), {}, []
    for archive_index, archive in enumerate(archives):
        raw = archive.read_bytes()
        members = archive_members(raw, str(archive))
        if not members:
            raise ValueError('IR archive contains no modules: '+str(archive))
        records.append(dict(path=str(archive), sha256=hashlib.sha256(raw).hexdigest(),
                            member_count=len(members), selection='all-members'))
        for index, (name, data) in enumerate(members):
            closed = data.startswith(CLOSED_OBJECT_HEADER)
            if not closed and not data.startswith(b'; ppchibicc experimental LLVM IR backend '):
                raise ValueError('IR archive contains a non-IR member: '+str(archive)+'('+name+
                                 '); keep native C objects in a separate library')
            path = work/('archive-'+str(archive_index)+'-'+str(index)+('.o' if closed else '.ll'))
            path.write_bytes(data)
            expanded.append(path)
            origins[path] = dict(path=str(archive), member=name, member_index=index)
    return expanded, origins, records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('modules', nargs='*', type=Path)
    parser.add_argument('--archive', action='append', default=[], type=Path, help='include all raw IR members of a regular ar archive')
    parser.add_argument('--closed-program', action='store_true', help='assert these are all PPC registration modules')
    parser.add_argument('--allow-empty', action='store_true', help='permit a complete program without eligible tables')
    parser.add_argument('--quiet', action='store_true')
    parser.add_argument('--family', action='append', default=[], help='require transformation of this family')
    parser.add_argument('--type', action='append', default=[], help='close a named PPC registry; --type=-all selects every described type (open union requires sizeof)')
    parser.add_argument('--entry', default='main')
    parser.add_argument('--c-function', action='append', default=[], help='declare a plain-C external function without PPC registrations')
    parser.add_argument('--c-data', action='append', default=[], help='declare plain-C external data without PPC registrations')
    parser.add_argument('--native-input', action='append', default=[], type=Path, help='record a native C linker input; never feed it to LLVM')
    parser.add_argument('--native-link-arg', action='append', default=[], help='record an argument for the final native link')
    parser.add_argument('-o', '--output', required=True, type=Path)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--max-cells', type=int, default=4096)
    for name in ('as', 'opt', 'link'):
        parser.add_argument('--llvm-'+name, default=os.environ.get('PPCHIBICC_LLVM_'+name.upper(), 'llvm-'+name if name != 'opt' else 'opt'))
    parser.add_argument('--llvm-llc', help='also check the machine-code tool version when supplied by the compiler')
    args = parser.parse_args()
    try:
        if not args.closed_program:
            raise ValueError('--closed-program must explicitly declare the complete user module set')
        if args.max_cells < 1:
            raise ValueError('--max-cells must be positive')
        c_functions, c_data = c_interface(args.c_function, args.c_data)
        report_path = args.report or Path(str(args.output)+'.json')
        paths = [path.resolve() for path in args.modules]
        archives = list(dict.fromkeys(path.resolve() for path in args.archive))
        if not paths and not archives:
            raise ValueError('closed program has no IR modules or archives')
        native_paths = [path.resolve() for path in args.native_input]
        outputs = [args.output.resolve(), report_path.resolve()]
        if (len(set(paths)) != len(paths) or len(set(outputs)) != 2 or
                (set(paths) | set(native_paths) | set(archives)) & set(outputs) or
                set(paths) & set(native_paths) or set(archives) & (set(paths) | set(native_paths))):
            raise ValueError('inputs and outputs must be distinct')
        native_inputs = []
        for path in dict.fromkeys(native_paths):
            raw = path.read_bytes()
            if raw.startswith(b'!<arch>\n') and any(
                    data.startswith((CLOSED_OBJECT_HEADER, b'; ppchibicc experimental LLVM IR backend '))
                    for _, data in archive_members(raw, str(path))):
                raise ValueError('native archive contains raw PPC IR; declare --closed-archive='+str(path))
            native_inputs.append(dict(path=str(path), sha256=hashlib.sha256(raw).hexdigest()))
        versions = []
        for tool in [args.llvm_as, args.llvm_opt, args.llvm_link]+([args.llvm_llc] if args.llvm_llc else []):
            match = re.search(r'LLVM version (\d+)\.', run(tool, '--version'))
            if not match:
                raise ValueError('cannot determine LLVM version: '+tool)
            versions.append(int(match[1]))
        if len(set(versions)) != 1 or versions[0] < 19:
            raise ValueError('LLVM tools must have the same major version, at least 19')
        with tempfile.TemporaryDirectory(prefix='ppc-static-') as temporary:
            work = Path(temporary)
            paths, origins, archive_records = expand_archives(paths, archives, work)
            inputs = []
            for path in paths:
                origin = origins.get(path)
                label = origin['path']+'('+origin['member']+')' if origin else str(path)
                raw = path.read_bytes()
                closed_object = raw.startswith(CLOSED_OBJECT_HEADER)
                if path.suffix != '.ll' and not (path.suffix == '.o' and closed_object):
                    raise ValueError('only raw .ll units or ppchibicc closed-program .o objects are supported: '+label)
                text = raw.decode('utf-8')
                if not closed_object and not text.startswith('; ppchibicc experimental LLVM IR backend '):
                    raise ValueError('input must be raw ppchibicc IR before optimization/linking: '+label)
                if ('target triple = "'+TARGET+'"\n' not in text or
                        'target datalayout = "'+LAYOUT+'"\n' not in text):
                    raise ValueError('input must use the supported Linux x86-64 target and data layout: '+label)
                records = metadata(text)
                if any(record[0] != ('string', 'ppchibicc.dispatch.v2') for _, record in records):
                    raise ValueError('static dispatch requires v2 runtime metadata: '+label)
                units, _ = dispatch.read_module(path)
                source = re.search(r'^source_filename = '+dispatch.STRING+r'$', text, re.M)
                if len(units) != 1 or not source or units != {dispatch.unescape(source[1])}:
                    raise ValueError('input must describe exactly its own translation unit: '+label)
                inputs.append(dict(origins.get(path, dict(path=str(path))), source=next(iter(units)),
                                   sha256=hashlib.sha256(raw).hexdigest()))
            raw_report = dispatch.collect(paths, args.max_cells)
            check_completeness(raw_report)
            requested = set(args.family)
            modules = []
            for i, path in enumerate(paths):
                bc = work / (str(i)+'.bc')
                run(args.llvm_as, path, '-o', bc)
                modules.append(bc)
            linked = work / 'linked.ll'
            run(args.llvm_link, '-S', *modules, '-o', linked)
            run(args.llvm_opt, '-passes=verify', '-disable-output', linked)
            type_selectors = set(args.type)
            selected_types = type_closure.select_types(linked.read_text(), globals(), type_selectors)
            text, program_types = type_closure.transform(linked.read_text(), globals(), selected_types, args.max_cells)
            text, state_audit = state.transform(text, globals(), args.max_cells, program_types)
            if selected_types-set(state_audit['static_types']):
                failures = [r for r in state_audit['retained_state'] if r.get('type') in selected_types]
                raise ValueError('requested type state could not be frozen: '+json.dumps(failures, ensure_ascii=False))
            text, opaque_runtime, resolutions = resolve_opaque(text, state_audit['static_types'])
            linked.write_text(text)
            run(args.llvm_opt, '-passes=verify', '-disable-output', linked)
            report = dispatch.collect([linked], args.max_cells)
            completeness = check_completeness(report)
            unsealed = {r['name'] for r in resolutions if not r['static_state']}
            for family in report['functions']:
                if family['name'] in unsealed and family['status'] == 'resolved':
                    family['status'] = 'blocked'
                    family['issues'].append('opaque service state could not be frozen')
            eligible = {f['name'] for f in report['functions'] if f['axes'] and f['status'] == 'resolved'}
            program_families = {family for ty in program_types.values() for family in ty['families']}
            required = requested | program_families
            if required - eligible:
                statuses = {f['name']: f['status'] for f in report['functions']}
                raise ValueError('requested families are not fully closed and resolved: '+', '.join(
                    name+' ('+statuses.get(name, 'absent')+')' for name in sorted(required - eligible)))
            chosen = (requested | program_families) if requested else eligible
            if not chosen and not args.allow_empty:
                raise ValueError('no fully closed resolved tables to transform')
            families = [f for f in report['functions'] if f['name'] in chosen]
            if len(families) != len(chosen) or any(f['status'] != 'resolved' for f in families):
                raise ValueError('linked registry no longer has a unique complete solution')
            text, audit = transform(text, linked, families, args.entry, opaque_runtime, c_functions, c_data)
            audit['external_c_symbols'] = dict(
                functions=sorted(c_functions & set(audit['external_runtime_symbols'])),
                data=sorted(c_data & set(audit['external_runtime_symbols'])))
            audit.update(state_audit)
            audit['completeness_checks'] = completeness
            audit['opaque_resolutions'] = resolutions
            audit['closed_program_types'] = [program_types[name] for name in sorted(program_types)]
            manifest = dict(schema='ppchibicc.closed-program.v1', entry=args.entry,
                            target=TARGET, datalayout=LAYOUT, inputs=inputs,
                            external_c=dict(functions=sorted(c_functions), data=sorted(c_data)),
                            native_inputs=native_inputs, native_link_args=args.native_link_arg,
                            closed_archives=archive_records,
                            native_input_contract='plain-c-without-ppc-registrations',
                            selected_families=sorted(chosen), closed_types=sorted(selected_types),
                            closed_type_selectors=sorted(type_selectors))
            manifest_sha = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
            ident = 1+max(map(int, re.findall(r'^!(\d+) =', text, re.M)), default=-1)
            text += '\n!ppchibicc.closed_program = !{!'+str(ident)+'}\n!'+str(ident)+' = !{!"ppchibicc.closed-program.v1", !"'+manifest_sha+'"}\n'
            transformed = work / 'static.ll'
            transformed.write_text(text)
            run(args.llvm_as, transformed, '-o', work / 'static.bc')
            run(args.llvm_opt, '-passes=verify', '-disable-output', work / 'static.bc')
            result = dict(manifest, optimization_applied=bool(families),
                          state_optimization_applied=bool(audit['static_types'] or audit['static_objects']),
                          program_completeness='explicit-input-set',
                          manifest_sha256=manifest_sha, output_sha256=hashlib.sha256(text.encode()).hexdigest(),
                          llvm_major=versions[0], functions=families, audit=audit,
                          unselected_families=[dict(name=f['name'], status=f['status'], issues=f['issues'])
                              for f in report['functions'] if f['name'] not in chosen])
            data = json.dumps(result, ensure_ascii=False, indent=2)+'\n'
            atomic_outputs([(args.output, text), (report_path, data)])
        if not args.quiet:
            print('Static PPC dispatch: '+(', '.join(sorted(chosen)) or 'no eligible tables')+'; '+str(len(audit['removed_runtime']))+' runtime functions removed')
        return 0
    except (OSError, UnicodeError, ValueError) as error:
        print('PPC static dispatch: '+str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
