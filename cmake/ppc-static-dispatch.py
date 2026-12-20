#!/usr/bin/env python3
"""Freeze resolved all-closed PPC tables in an explicitly closed LLVM program.

Inputs must be raw ppchibicc LLVM translation units with v2 dispatch metadata.
The explicit closed-program contract includes every user module; unresolved
references are restricted to the supported C runtime, LLVM intrinsics and
explicitly declared plain-C symbols without PPC registrations.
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
# glibc redirects ISO scanf declarations to these ABI names in <stdio.h>.
# Preserve the actual symbol: its format semantics depend on the C language mode.
C_FUNCTIONS.update(prefix + name
                   for prefix in ('', '__isoc99_', '__isoc23_')
                   for name in ('scanf', 'fscanf', 'sscanf', 'vscanf', 'vfscanf', 'vsscanf'))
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
            bindings = set(extra.get('bindings', []))
            if role == 'stub' and not extra.get('fallback'):
                raise ValueError('opaque fallback description is missing: '+name)
            for line in fn["body"].splitlines():
                refs = set(globals_in(line))
                if refs & bindings:
                    load = re.fullmatch(r'%[-a-zA-Z$._0-9]+ = load i32, ptr ('+NAME+r'), align [124]', code(line).strip())
                    if not load or refs & bindings != {symbol(load[1])}:
                        raise ValueError('opaque registry counter is written or escapes: '+name)
                allowed = targets | {family["table"]} | allowed_calls
                allowed |= bindings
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
                raise ValueError("external function requires a user LLVM module: " + name+
                                 "; or declare --closed-c-function="+name+
                                 " for a plain-C function without PPC registrations")
            externals.append(name)
        elif re.match('^'+NAME+r' = (?:external|extern_weak) ', line):
            name = globals_in(line)[0]
            if name in c_functions:
                raise ValueError('external C function declared as data in LLVM: '+name)
            if name not in C_DATA | c_data:
                raise ValueError("external data requires a user LLVM module or --closed-c-data="+name)
            externals.append(name)
    return sorted(set(externals))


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
    roots = re.findall(r'^!ppchibicc\.registry = !\{([^\n]*)\}\n', text, re.M)
    if not roots:
        return []
    if len(roots) != 1:
        raise ValueError('expected one registry metadata root')
    ids = re.findall(r'!(\d+)', roots[0])
    if len(ids) != len(set(ids)) or re.sub(r'!\d+|[\s,]', '', roots[0]):
        raise ValueError('invalid registry metadata root')
    nodes = dict(re.findall(r'^!(\d+) = !\{([^\n]*)\}$', text, re.M))
    shapes = {'family': 'string string string string string i32 ptr i1',
              'axis': 'string string string string i32 string i1 i1 ptr',
              'handler': 'string string string string string ptr i1 i1',
              'runtime': 'string string string string string ptr',
              'fallback': 'string string string string ptr'}
    result = []
    for ident in ids:
        if ident not in nodes:
            raise ValueError('missing registry metadata node')
        fields = dispatch.fields(nodes[ident])
        if len(fields) < 2 or fields[0] != ('string', 'ppchibicc.registry.v2') or fields[1][1] not in shapes:
            raise ValueError('unsupported registry metadata')
        values = dispatch.values(fields, shapes[fields[1][1]])
        result.append((ident, fields, values))
    return result


def drop_registry(text, predicate):
    records = registry_records(text)
    removed = {ident for ident, fields, row in records if predicate(row)}
    if not removed:
        return text
    for ident in removed:
        text = re.sub('^!'+ident+r' = [^\n]*\n', '', text, flags=re.M)
    kept = [ident for ident, fields, row in records if ident not in removed]
    root = '!ppchibicc.registry = !{'+', '.join('!'+i for i in kept)+'}\n' if kept else ''
    return re.sub(r'^!ppchibicc\.registry = !\{[^\n]*\}\n', lambda _: root, text, flags=re.M)


def resolve_opaque(text, module_path):
    """Resolve incomplete views from corroborated closed family descriptions.

    Complete open views remain excluded. Old IR without binding metadata also
    remains conservative; ordinary standalone reports do not perform this step.
    """
    records = registry_records(text)
    if not records:
        return text, {}, []
    _, descriptors = dispatch.read_module(module_path)
    descriptions = {(d['source'], d['name']): d for d in descriptors}
    groups = {}
    for record in records:
        groups.setdefault(tuple(record[2][2:4]), []).append(record)
    views, complete = {}, {}
    for key, rows in groups.items():
        headers = [r for _, _, r in rows if r[1] == 'family']
        axes = sorted([r for _, _, r in rows if r[1] == 'axis'], key=lambda r: r[4])
        if len(headers) != 1 or key not in descriptions:
            raise ValueError('registry has no matching dispatch view: '+key[1])
        header, desc = headers[0], descriptions[key]
        if (header[5] < 1 or not header[6] or header[7] not in (0, 1) or
                len(axes) != header[5] or [r[4] for r in axes] != list(range(header[5])) or
                any(not r[5] or not r[8] or r[6] not in (0, 1) or r[7] not in (0, 1) or
                    r[6] and r[7] for r in axes) or bool(header[7]) != all(r[7] for r in axes)):
            raise ValueError('invalid registry axes: '+key[1])
        if header[7]:
            if (desc['excluded'] or (header[4], header[5], header[6]) !=
                    (desc['signature'], desc['arity'], desc['table']) or
                    [r[5] for r in axes] != [a['type'] for a in desc['axes']] or
                    any(r[1] not in ('family', 'axis') for _, _, r in rows)):
                raise ValueError('closed registry binding disagrees with its description: '+key[1])
            complete.setdefault(key[1], []).append((header, axes, desc))
        elif not desc['excluded']:
            raise ValueError('nonclosed registry has no exclusion: '+key[1])
        views[key] = (header, axes, rows)
    candidates = {key for key, (h, axes, rows) in views.items()
                  if not h[7] and key[1] in complete and all(r[6] or r[7] for r in axes)}
    if not candidates:
        return text, {}, []
    for name, references in complete.items():
        if not any(key[1] == name for key in candidates):
            continue
        first, axes, desc = references[0]
        if any((h[4:7], [r[4:] for r in a], d['axes']) !=
               (first[4:7], [r[4:] for r in axes], desc['axes']) for h, a, d in references[1:]):
            raise ValueError('closed registry bindings disagree: '+name)
    dispatch_records = metadata(text)
    exclusions = {(r[2][1], r[3][1]): ident for ident, r in dispatch_records
                  if r[1] == ('string', 'excluded')}
    next_id = 1+max(map(int, re.findall(r'^!(\d+) =', text, re.M)), default=-1)
    additions, removed, resolved, opaque_runtime = [], set(), [], {}
    for key, (header, axes, rows) in sorted(views.items()):
        if key not in candidates:
            continue
        reference, bindings, desc = complete[key[1]][0]
        if (header[4:7] != reference[4:7] or
                [(r[4], r[5], r[8]) for r in axes] != [(r[4], r[5], r[8]) for r in bindings]):
            raise ValueError('opaque registry ABI/type/count binding disagrees: '+key[1])
        fallbacks = [r[4] for _, _, r in rows if r[1] == 'fallback']
        if len(fallbacks) > 1 or key not in exclusions:
            raise ValueError('invalid opaque fallback/exclusion: '+key[1])
        for ident, fields, row in rows:
            if row[1] == 'fallback':
                continue
            new = [('string', 'ppchibicc.dispatch.v2'), *fields[1:]]
            if row[1] == 'family':
                new = new[:-1]
            elif row[1] == 'axis':
                axis = desc['axes'][row[4]]
                new = [*new[:5], ('string', axis['type']), ('string', axis['form']),
                       ('i32', axis['extent']), ('i32', axis['size']), ('i32', axis['align']),
                       ('string', ';'.join(str(i)+':'+s for i, s in enumerate(axis['alternatives'])))]
            elif row[1] == 'runtime':
                if row[4] not in ROLES or not row[5] or row[5] in opaque_runtime:
                    raise ValueError('invalid opaque runtime ownership: '+key[1])
                opaque_runtime[row[5]] = dict(bindings=[r[8] for r in axes],
                                            fallback=fallbacks[0] if fallbacks else None)
            additions.append((str(next_id), metadata_line(next_id, new)))
            next_id += 1
        removed.add(exclusions[key])
        resolved.append(dict(source=key[0], name=key[1], types=[r[5] for r in axes]))
    if not resolved:
        return text, {}, []
    for ident in removed:
        text = re.sub('^!'+ident+r' = [^\n]*\n', '', text, flags=re.M)
    kept = [ident for ident, _ in dispatch_records if ident not in removed]+[i for i, _ in additions]
    root = '!ppchibicc.dispatch = !{'+', '.join('!'+i for i in kept)+'}\n'
    text = re.sub(r'^!ppchibicc\.dispatch = !\{[^\n]*\}\n', lambda _: root, text, flags=re.M)
    keys = {(r['source'], r['name']) for r in resolved}
    text = drop_registry(text, lambda r: tuple(r[2:4]) in keys)
    return text+''.join(line for _, line in additions), opaque_runtime, resolved


def transform(text, module_path, families, entry, c_functions=(), c_data=(), opaque_runtime=None):
    chosen = {family["name"] for family in families}
    _, descriptors = dispatch.read_module(module_path)
    selected = [f for f in descriptors if f["name"] in chosen]
    removed = audit_runtime(text, selected, opaque_runtime or {})
    tables = {family["table"] for family in families}
    audit_uses(text, tables, removed)
    fns = functions(text)
    if entry not in fns:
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
    text = drop_registry(text, lambda r: r[3] in chosen)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('modules', nargs='+', type=Path)
    parser.add_argument('--closed-program', action='store_true', help='assert these are all user program modules')
    parser.add_argument('--allow-empty', action='store_true', help='permit a complete program without eligible tables')
    parser.add_argument('--quiet', action='store_true')
    parser.add_argument('--family', action='append', default=[], help='require transformation of this family')
    parser.add_argument('--c-function', action='append', default=[], help='declare a plain-C external function without PPC registrations')
    parser.add_argument('--c-data', action='append', default=[], help='declare plain-C external data without PPC registrations')
    parser.add_argument('--entry', default='main')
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
        c_functions, c_data = c_interface(args.c_function, args.c_data)
        if args.max_cells < 1:
            raise ValueError('--max-cells must be positive')
        report_path = args.report or Path(str(args.output)+'.json')
        paths = [path.resolve() for path in args.modules]
        outputs = [args.output.resolve(), report_path.resolve()]
        if len(set(paths)) != len(paths) or len(set(outputs)) != 2 or set(paths) & set(outputs):
            raise ValueError('inputs and outputs must be distinct')
        versions = []
        for tool in [args.llvm_as, args.llvm_opt, args.llvm_link]+([args.llvm_llc] if args.llvm_llc else []):
            match = re.search(r'LLVM version (\d+)\.', run(tool, '--version'))
            if not match:
                raise ValueError('cannot determine LLVM version: '+tool)
            versions.append(int(match[1]))
        if len(set(versions)) != 1 or versions[0] < 19:
            raise ValueError('LLVM tools must have the same major version, at least 19')
        inputs = []
        for path in paths:
            raw = path.read_bytes()
            closed_object = raw.startswith(CLOSED_OBJECT_HEADER)
            if path.suffix != '.ll' and not (path.suffix == '.o' and closed_object):
                raise ValueError('only raw .ll units or ppchibicc closed-program .o objects are supported: '+str(path))
            text = raw.decode('utf-8')
            if not closed_object and not text.startswith('; ppchibicc experimental LLVM IR backend '):
                raise ValueError('input must be raw ppchibicc IR before optimization/linking: '+str(path))
            if ('target triple = "'+TARGET+'"\n' not in text or
                    'target datalayout = "'+LAYOUT+'"\n' not in text):
                raise ValueError('input must use the supported Linux x86-64 target and data layout: '+str(path))
            records = metadata(text)
            if any(record[0] != ('string', 'ppchibicc.dispatch.v2') for _, record in records):
                raise ValueError('static dispatch requires v2 runtime metadata: '+str(path))
            units, _ = dispatch.read_module(path)
            source = re.search(r'^source_filename = '+dispatch.STRING+r'$', text, re.M)
            if len(units) != 1 or not source or units != {dispatch.unescape(source[1])}:
                raise ValueError('input must describe exactly its own translation unit: '+str(path))
            inputs.append(dict(path=str(path), source=next(iter(units)), sha256=hashlib.sha256(raw).hexdigest()))
        # Validate raw descriptors and unique units before linking. Eligibility
        # is decided only after incomplete views have been resolved.
        dispatch.collect(paths, args.max_cells)
        requested = set(args.family)
        with tempfile.TemporaryDirectory(prefix='ppc-static-') as temporary:
            work = Path(temporary)
            modules = []
            for i, path in enumerate(paths):
                bc = work / (str(i)+'.bc')
                run(args.llvm_as, path, '-o', bc)
                modules.append(bc)
            linked = work / 'linked.ll'
            run(args.llvm_link, '-S', *modules, '-o', linked)
            run(args.llvm_opt, '-passes=verify', '-disable-output', linked)
            normalized, opaque_runtime, resolutions = resolve_opaque(linked.read_text(), linked)
            linked.write_text(normalized)
            report = dispatch.collect([linked], args.max_cells)
            eligible = {f['name'] for f in report['functions'] if f['axes'] and f['status'] == 'resolved'}
            if requested - eligible:
                statuses = {f['name']: f['status'] for f in report['functions']}
                raise ValueError('requested families are not fully closed and resolved: '+', '.join(
                    name+' ('+statuses.get(name, 'absent')+')' for name in sorted(requested - eligible)))
            chosen = requested or eligible
            if not chosen and not args.allow_empty:
                raise ValueError('no fully closed resolved tables to transform')
            families = [f for f in report['functions'] if f['name'] in chosen]
            if len(families) != len(chosen) or any(f['status'] != 'resolved' for f in families):
                raise ValueError('linked registry no longer has a unique complete solution')
            text, audit = transform(normalized, linked, families, args.entry, c_functions, c_data, opaque_runtime)
            audit['opaque_resolutions'] = resolutions
            audit['external_c_symbols'] = dict(
                functions=sorted(c_functions & set(audit['external_runtime_symbols'])),
                data=sorted(c_data & set(audit['external_runtime_symbols'])))
            manifest = dict(schema='ppchibicc.closed-program.v1', entry=args.entry,
                            target=TARGET, datalayout=LAYOUT, inputs=inputs,
                            external_c=dict(functions=sorted(c_functions), data=sorted(c_data)),
                            selected_families=sorted(chosen))
            manifest_sha = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
            ident = 1+max(map(int, re.findall(r'^!(\d+) =', text, re.M)), default=-1)
            text += '\n!ppchibicc.closed_program = !{!'+str(ident)+'}\n!'+str(ident)+' = !{!"ppchibicc.closed-program.v1", !"'+manifest_sha+'"}\n'
            transformed = work / 'static.ll'
            transformed.write_text(text)
            run(args.llvm_as, transformed, '-o', work / 'static.bc')
            run(args.llvm_opt, '-passes=verify', '-disable-output', work / 'static.bc')
            result = dict(manifest, optimization_applied=bool(families), program_completeness='explicit-input-set',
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
