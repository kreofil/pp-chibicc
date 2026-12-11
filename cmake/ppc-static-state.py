#!/usr/bin/env python3
"""Static service data for const PPC types in a complete, linked raw module.

This is deliberately not a general LLVM interpreter. Only the small instruction
subset used by generated tag/registry initializers is evaluated, with bounded
storage and work. Unsupported code retains its runtime implementation.
"""
from collections import defaultdict
import re
from types import SimpleNamespace


VALUE = r'(?:@(?:"(?:\\[0-9A-Fa-f]{2}|[^"\\])*"|[-a-zA-Z$._0-9]+)|%(?:"[^"\n]+"|[-a-zA-Z$._0-9]+)|-?\d+|null|true|false)'
LOCAL = r'%(?:"[^"\n]+"|[-a-zA-Z$._0-9]+)'
OPS = [
    ('alloca', r'alloca (ptr|i\d+), align \d+'),
    ('load', r'load (ptr|i\d+), ptr ('+VALUE+r'), align \d+'),
    ('store', r'store (ptr|i\d+) ('+VALUE+r'), ptr ('+VALUE+r'), align \d+'),
    ('gep', r'getelementptr i8, ptr ('+VALUE+r'), i64 ('+VALUE+r')'),
    ('cast', r'(sext|zext|trunc|ptrtoint|inttoptr) (ptr|i\d+) ('+VALUE+r') to (ptr|i\d+)'),
    ('math', r'(add|sub|mul|xor) (i\d+) ('+VALUE+r'), ('+VALUE+r')'),
    ('cmp', r'icmp (eq|ne|slt|ult) (ptr|i\d+) ('+VALUE+r'), ('+VALUE+r')'),
    ('jump', r'br label ('+LOCAL+r')'),
    ('branch', r'br i1 ('+VALUE+r'), label ('+LOCAL+r'), label ('+LOCAL+r')'),
    ('calloc', r'call ptr @"?calloc"?\(i64 ('+VALUE+r'), i64 ('+VALUE+r')\)'),
    ('free', r'call void @"?free"?\(ptr ('+VALUE+r')\)'),
    ('ret', r'ret void'),
]


class Retain(ValueError):
    """An initializer cannot safely be replaced by this pass."""


def size(ty):
    return 8 if ty == 'ptr' else (int(ty[1:])+7)//8


def integer(value, ty, signed=False):
    if not isinstance(value, int) or ty == 'ptr':
        raise Retain('unsupported integer conversion')
    bits = int(ty[1:])
    value %= 1 << bits
    return value-(1 << bits) if signed and value >= 1 << (bits-1) else value


class Initializer:
    def __init__(self, body, core, globals_, max_bytes, allowed_calls=()):
        self.core, self.max_bytes = core, max_bytes
        self.memory, self.sizes, self.zero = {}, {}, set()
        self.locals, self.writes, self.calls = {}, {}, []
        for name, (ty, value) in globals_.items():
            self.sizes[name] = size(ty)
            self.memory[name, 0, size(ty)] = value
        self.blocks, self.instructions = {}, []
        for raw in body.splitlines():
            line = core.code(raw).strip()
            if not line:
                continue
            label = re.fullmatch(r'("[^"\n]+"|[-a-zA-Z$._0-9]+):', line)
            if label:
                self.blocks['%'+label[1]] = len(self.instructions)
                continue
            assigned = re.fullmatch('('+LOCAL+r') = (.*)', line)
            dest, rhs = (assigned[1], assigned[2]) if assigned else (None, line)
            operation = next(((op, m.groups()) for op, pattern in OPS
                              if (m := re.fullmatch(pattern, rhs))), None)
            if not operation or (operation[0] in ('calloc', 'free') and operation[0] not in allowed_calls):
                raise Retain('unsupported initializer instruction: '+line)
            if bool(dest) != (operation[0] in ('alloca', 'load', 'gep', 'cast', 'math', 'cmp', 'calloc')):
                raise Retain('unexpected initializer assignment')
            self.instructions.append((dest, *operation))
        if not self.instructions:
            raise Retain('empty initializer')

    def value(self, token):
        if token.startswith('@'):
            return (self.core.symbol(token), 0)
        if token.startswith('%'):
            if token not in self.locals:
                raise Retain('uninitialized local')
            return self.locals[token]
        return {'null': 0, 'false': 0, 'true': 1}.get(token, int(token) if token.lstrip('-').isdigit() else 0)

    def address(self, value, length):
        if not isinstance(value, tuple):
            raise Retain('invalid initializer address')
        name, offset = value
        if name not in self.sizes or not 0 <= offset <= self.sizes[name]-length:
            raise Retain('initializer accesses unknown or out-of-bounds storage')
        return name, offset

    def load(self, ty, addr):
        name, offset = self.address(addr, size(ty))
        key = name, offset, size(ty)
        if key in self.memory:
            return self.memory[key]
        if name in self.zero and not any(n == name and o < offset+size(ty) and offset < o+s
                                         for n, o, s in self.memory):
            return 0
        raise Retain('uninitialized or overlapping memory read')

    def store(self, ty, value, addr):
        name, offset = self.address(addr, size(ty))
        key = name, offset, size(ty)
        if any(n == name and o < offset+size(ty) and offset < o+s and (n, o, s) != key
               for n, o, s in self.memory):
            raise Retain('overlapping initializer stores')
        self.memory[key] = value
        if not name.startswith('%'):
            self.writes[key] = value

    def run(self):
        pc = 0
        for _ in range(1000000):
            if not 0 <= pc < len(self.instructions):
                raise Retain('initializer falls outside its body')
            dest, op, args = self.instructions[pc]
            pc += 1
            result = None
            if op == 'alloca':
                self.sizes[dest] = size(args[0])
                result = (dest, 0)
            elif op == 'load':
                result = self.load(args[0], self.value(args[1]))
            elif op == 'store':
                self.store(args[0], self.value(args[1]), self.value(args[2]))
            elif op == 'gep':
                addr, offset = map(self.value, args)
                if not isinstance(addr, tuple) or not isinstance(offset, int):
                    raise Retain('unsupported pointer arithmetic')
                result = (addr[0], addr[1]+offset)
            elif op == 'cast':
                kind, source, token, target = args
                value = self.value(token)
                if kind in ('ptrtoint', 'inttoptr'):
                    result = value
                else:
                    result = integer(integer(value, source, kind == 'sext'), target)
            elif op == 'math':
                kind, ty, a, b = args
                a, b = self.value(a), self.value(b)
                if isinstance(a, tuple) and isinstance(b, int) and kind == 'add':
                    result = a[0], a[1]+integer(b, ty, True)
                elif isinstance(a, int) and isinstance(b, int):
                    result = integer({'add': lambda: a+b, 'sub': lambda: a-b,
                                      'mul': lambda: a*b, 'xor': lambda: a^b}[kind](), ty)
                else:
                    raise Retain('unsupported symbolic arithmetic')
            elif op == 'cmp':
                kind, ty, a, b = args
                a, b = self.value(a), self.value(b)
                if kind in ('eq', 'ne'):
                    result = int((a == b) == (kind == 'eq'))
                else:
                    result = int(integer(a, ty, kind == 'slt') < integer(b, ty, kind == 'slt'))
            elif op in ('branch', 'jump'):
                label = args[0] if op == 'jump' else args[1 if self.value(args[0]) else 2]
                if label not in self.blocks:
                    raise Retain('unknown initializer branch')
                pc = self.blocks[label]
            elif op == 'calloc':
                count, width = map(self.value, args)
                if not isinstance(count, int) or not isinstance(width, int) or not 0 < count*width <= self.max_bytes:
                    raise Retain('registry allocation exceeds static-state limit')
                name = '%heap'+str(len(self.calls))
                self.sizes[name] = count*width
                self.zero.add(name)
                result = (name, 0)
                self.calls.append(('calloc', count, width, result))
            elif op == 'free':
                self.calls.append(('free', self.value(args[0])))
            elif op == 'ret':
                return self
            if dest:
                self.locals[dest] = result
        raise Retain('initializer exceeds evaluation step limit')


def records(text, core):
    root = re.search(r'^!ppchibicc\.state = !\{([^\n]*)\}$', text, re.M)
    if not root:
        return []
    nodes = dict(re.findall(r'^!(\d+) = !\{([^\n]*)\}$', text, re.M))
    result = []
    shapes = {'type': ['string']*5+['i1']+['i32']*3+['string', 'ptr', 'ptr'],
              'tag': ['string']*4+['i32', 'ptr'],
              'runtime': ['string']*5+['ptr'], 'object': ['string']*3+['ptr']*2+['i1'],
              'union-storage': ['string']*4+['i1']+['i32']*3}
    for ident in re.findall(r'!(\d+)', root[1]):
        if ident not in nodes:
            raise ValueError('missing static-state metadata node')
        fields = core.dispatch.fields(nodes[ident])
        if len(fields) < 2 or fields[0] != ('string', 'ppchibicc.state.v1') or fields[1][1] not in shapes:
            raise ValueError('unsupported static-state metadata')
        kind = fields[1][1]
        values = core.dispatch.values(fields, ' '.join(shapes[kind]))
        result.append((ident, values))
    return result


def union_layout(name, descriptions, storage, require_explicit=False):
    """Check reserved storage separately from total object size/alignment.

    Legacy const unions remain usable without this additive record. Explicit
    closure of source-open unions needs a proof from every complete view.
    """
    complete = {row[2]: row for row in descriptions if row[4] == 'union'}
    by_source = {}
    for row in storage:
        if row[2] not in complete or row[2] in by_source:
            raise ValueError('invalid union storage ownership: '+name)
        explicit, capacity, align, offset = row[4:8]
        ty = complete[row[2]]
        if (explicit not in (0, 1) or capacity < 0 or (explicit and not capacity) or
                align < 1 or align & (align-1) or capacity % align or offset < 4 or offset % align or
                offset+capacity > ty[7] or ty[8] < align or ty[8] % align):
            raise ValueError('invalid union storage layout: '+name)
        by_source[row[2]] = row
    if len({tuple(row[5:8]) for row in storage}) > 1:
        raise ValueError('incompatible union storage descriptions: '+name)
    if require_explicit and (set(complete) != set(by_source) or not all(row[4] for row in storage)):
        raise ValueError('closing open union requires explicit sizeof storage metadata from every definition: '+
                         name+'; rebuild all user modules')
    if not storage or set(complete) != set(by_source):
        return None
    row = storage[0]
    return dict(size=row[5], align=row[6], offset=row[7])


def runtime_check(name, kind, priority, fns, arrays, core):
    if name not in fns or not re.fullmatch(r'internal void '+core.NAME+r'\(\)', fns[name]['header']):
        raise Retain('service initializer is not an internal void function')
    uses = [(k, p) for k, entries in arrays.items() for p, n, _ in entries if n == name]
    if uses != [(kind, priority)]:
        raise Retain('service initializer priority/ownership mismatch')


def audit_uses(text, bindings, removed, core):
    outside = text
    for name, fn in sorted(core.functions(text).items(), key=lambda item: item[1]['span'][0], reverse=True):
        if name not in removed:
            for raw in fn['body'].splitlines():
                line = core.code(raw).strip()
                refs = set(core.globals_in(line))
                if refs & removed:
                    raise Retain('service initializer is called outside startup')
                if refs & bindings:
                    if not re.fullmatch(LOCAL+r' = load (?:ptr|i32), ptr '+core.NAME+r', align \d+', line):
                        raise Retain('service binding is written or its address escapes')
        start, end = fn['span']
        outside = outside[:start]+outside[end:]
    for line in outside.splitlines():
        refs = set(core.globals_in(line))
        if line.startswith('!') or not refs & (bindings | removed):
            continue
        if line.startswith(('@llvm.global_ctors =', '@llvm.global_dtors =')) and not refs & bindings:
            continue
        if re.fullmatch(core.NAME+r' = common global \[(?:4|8) x i8\] zeroinitializer, align (?:4|8)', line) and len(refs) == 1:
            continue
        raise Retain('unaccounted reference to service state')


def definition(text, name, width, core):
    for match in re.finditer('^('+core.NAME+r') = common global \['+str(width)+r' x i8\] zeroinitializer, align '+str(width)+r'\n', text, re.M):
        if core.symbol(match[1]) == name:
            return match
    raise Retain('service binding is not an unmodified common cell')


def transform(text, core, max_cells, program_types=None):
    program_types = program_types or {}
    core = SimpleNamespace(**core)
    meta = records(text, core)
    fns, arrays = core.functions(text), core.initializers(text)
    types, tags, runtimes, objects = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    unions = defaultdict(list)
    for ident, row in meta:
        kind = row[1]
        if kind == 'type':
            types[row[3]].append(row)
        elif kind == 'tag':
            tags[row[3]].append((row[4], row[5]))
        elif kind == 'runtime':
            runtimes[row[3]].append((row[4], row[5]))
        elif kind == 'union-storage':
            unions[row[3]].append(row)
        elif kind == 'object':
            objects[row[3]].append((row[4], row[5]))
    edits, removed, frozen, retained, static_objects = [], set(), [], [], []
    all_symbols = set(core.globals_in(text))
    for name, descriptions in sorted(types.items()):
        complete = [row for row in descriptions if row[4] != 'opaque']
        closed = [row for row in complete if row[5]]
        if not closed:
            retained.append(dict(type=name, reason='open-or-opaque'))
            continue
        if any(row[4:10] != closed[0][4:10] for row in complete):
            raise ValueError('incompatible closed type descriptions: '+name)
        if closed[0][4] == 'union':
            union_layout(name, descriptions, unions[name])
        extent = closed[0][6]
        if not 0 < extent <= max_cells:
            retained.append(dict(type=name, reason='static-state cell limit'))
            continue
        try:
            counts = {row[10] for row in descriptions if row[10]}
            ptrs = {row[11] for row in descriptions if row[11]}
            if len(counts) > 1 or len(ptrs) > 1:
                raise ValueError('incompatible service bindings: '+name)
            cells = {n: ('i32', extent-1) for n in counts}
            for index, binding in tags[name]:
                if not binding or not 0 < index < extent:
                    raise ValueError('invalid closed tag description: '+name)
                if binding in cells and cells[binding] != ('i32', index):
                    raise ValueError('conflicting closed tag values: '+name)
                cells[binding] = ('i32', index)
            runtime = runtimes[name]
            owned = {fn for _, fn in runtime}
            if len(owned) != len(runtime):
                raise ValueError('duplicate service initializer: '+name)
            if not set(range(1, extent)) <= {int(role[4:]) for role, _ in runtime if role.startswith('tag:')}:
                raise Retain('incomplete tag initializer description')
            if ptrs and (not any(r == 'ptr-init' for r, _ in runtime) or not any(r == 'ptr-free' for r, _ in runtime)):
                raise Retain('incomplete registry initializer description')
            expected = dict(cells, **{n: ('ptr', 0) for n in ptrs})
            bindings = set(expected)
            audit_uses(text, bindings, owned, core)
            for binding, (ty, _) in expected.items():
                definition(text, binding, size(ty), core)
            initialized_tags = set()
            for role, fn in runtime:
                free = role == 'ptr-free'
                runtime_check(fn, 'dtors' if free else 'ctors', 101 if role.startswith('tag:') else 151, fns, arrays, core)
                if role.startswith('tag:'):
                    env = {n: (ty, 0) for n, (ty, _) in expected.items()}
                    index = int(role[4:])
                    if name in program_types:
                        env.update({n: ('i32', index-1) for n in counts})
                    evaluated = Initializer(fns[fn]['body'], core, env, max_cells*4).run()
                    matching = {n for i, n in tags[name] if i == index}
                    wanted = {(n, 0, 4): index if name in program_types else extent-1 for n in counts}
                    if not matching:
                        raise Retain('tag initializer has no matching binding')
                    actual = evaluated.writes
                    if len(actual) != len(wanted)+1 or any(actual.get(k) != v for k, v in wanted.items()):
                        raise Retain('unexpected tag initializer effects')
                    extra = {k: v for k, v in actual.items() if k not in wanted}
                    if not any(extra == {(n, 0, 4): index} for n in matching):
                        raise Retain('unexpected tag initializer value')
                    initialized_tags.update(n for n, _, _ in extra)
                elif role in ('ptr-init', 'ptr-free'):
                    if len(ptrs) != 1:
                        raise Retain('registry initializer has no binding')
                    binding = next(iter(ptrs))
                    env = dict(cells, **{binding: ('ptr', ('%static', 0) if free else 0)})
                    evaluated = Initializer(fns[fn]['body'], core, env, max_cells*4,
                                            ('free',) if free else ('calloc',)).run()
                    if free:
                        if evaluated.calls != [('free', ('%static', 0))] or evaluated.writes != {(binding, 0, 8): 0}:
                            raise Retain('unexpected registry destructor effects')
                    else:
                        if len(evaluated.calls) != 1 or evaluated.calls[0][:3] != ('calloc', extent, 4):
                            raise Retain('unexpected registry allocation')
                        heap = evaluated.calls[0][3]
                        if evaluated.writes != {(binding, 0, 8): heap} or any(evaluated.load('i32', (heap[0], i*4)) != i for i in range(extent)):
                            raise Retain('unexpected registry contents')
                else:
                    raise ValueError('unknown service initializer role: '+role)
            if not {n for _, n in tags[name]} <= initialized_tags:
                raise Retain('tag binding has no initializer')
            replacements = []
            for binding, (ty, value) in cells.items():
                match = definition(text, binding, 4, core)
                replacements.append((match.start(), match.end(), core.quoted(binding)+' = internal constant i32 '+str(value)+', align 4\n'))
            for binding in ptrs:
                array = '.L.ppc_tags.'+name
                if array in all_symbols:
                    raise Retain('static registry name collision')
                values = ', '.join('i32 '+str(i) for i in range(extent))
                match = definition(text, binding, 8, core)
                # The pointer binding is immutable. The exposed tag objects stay
                # writable and keep unique addresses (no unnamed_addr).
                replacement = (core.quoted(array)+' = private global ['+str(extent)+' x i32] ['+values+'], align 4\n'+
                               core.quoted(binding)+' = internal constant ptr '+core.quoted(array)+', align 8\n')
                replacements.append((match.start(), match.end(), replacement))
            edits.extend(replacements)
            removed.update(owned)
            frozen.append(name)
        except Retain as error:
            retained.append(dict(type=name, reason=str(error)))

    for name, descriptions in sorted(objects.items()):
        try:
            if not all(closed for _, closed in descriptions):
                raise Retain('object contains source-open tags')
            constructors = [fn for fn, _ in descriptions]
            # Only merged zero definitions are safe here. A strong initialized
            # definition can override a tentative declaration from another TU.
            match = next((m for m in re.finditer('^('+core.NAME+r') = (?:common |internal )?global \[(\d+) x i8\] zeroinitializer, align (\d+)\n', text, re.M)
                          if core.symbol(m[1]) == name), None)
            if not match:
                raise Retain('object has a nonzero or unsupported definition')
            length = int(match[2])
            if not 0 < length <= 1024*1024:
                raise Retain('static object size limit')
            values = None
            for fn in constructors:
                runtime_check(fn, 'ctors', 401, fns, arrays, core)
                evaluator = Initializer(fns[fn]['body'], core, {}, length)
                evaluator.sizes[name] = length
                evaluator.zero.add(name)
                evaluator.run()
                if any(n != name or width != 4 or not isinstance(value, int)
                       for (n, _, width), value in evaluator.writes.items()):
                    raise Retain('unexpected object tag writes')
                if values is not None and values != evaluator.writes:
                    raise Retain('conflicting object tag initializers')
                values = evaluator.writes
            # Preserve user references and writes to the object. Only the
            # generated initializer functions must have no outside callers.
            audit_uses(text, set(), set(constructors), core)
            data = bytearray(length)
            for (_, offset, width), value in values.items():
                data[offset:offset+width] = (value % (1 << (width*8))).to_bytes(width, 'little')
            init = 'c"'+''.join('\\%02X' % byte for byte in data)+'"'
            replacement = core.quoted(name)+' = '+('internal ' if ' = internal ' in match[0] else '')+'global ['+str(length)+' x i8] '+init+', align '+match[3]+'\n'
            edits.append((match.start(), match.end(), replacement))
            removed.update(constructors)
            static_objects.append(name)
        except Retain as error:
            retained.append(dict(object=name, reason=str(error)))

    for name in removed:
        start, end = fns[name]['span']
        edits.append((start, end, ''))
    for kind, entries in arrays.items():
        match = re.search(r'^@llvm\.global_'+kind+r' = [^\n]*\n', text, re.M)
        if match:
            kept = [raw for _, name, raw in entries if name not in removed]
            replacement = ('@llvm.global_'+kind+' = appending global ['+str(len(kept))+
                           ' x { i32, ptr, ptr }] ['+', '.join(kept)+']\n') if kept else ''
            edits.append((match.start(), match.end(), replacement))
    # Drop only consumed descriptors; no dangling references to removed funcs.
    drop = {ident for ident, row in meta if (row[1] == 'runtime' and row[5] in removed) or
            (row[1] == 'object' and row[4] in removed)}
    for ident in drop:
        match = re.search('^!'+ident+r' = [^\n]*\n', text, re.M)
        edits.append((match.start(), match.end(), ''))
    root = re.search(r'^!ppchibicc\.state = !\{[^\n]*\}\n', text, re.M)
    if root:
        edits.append((root.start(), root.end(), '!ppchibicc.state = !{'+', '.join('!'+i for i, _ in meta if i not in drop)+'}\n'))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start]+replacement+text[end:]
    return text, dict(static_types=frozen, static_objects=static_objects,
                      removed_state_runtime=sorted(removed), retained_state=retained)
