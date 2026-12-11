#!/usr/bin/env python3
"""Close explicitly selected source-open PPC registries in linked IR.

Numbering follows the original priority-101 initializer order. Descriptions
from shared headers coalesce by their actual common tag cell, not a TU-local
index. Ordinary frontend constant-expression rules are not changed.
"""
from collections import Counter, defaultdict
from types import SimpleNamespace
import re


def select_types(text, core, selectors):
    """Expand -all after linking; a type named all remains an ordinary name."""
    requested = set(selectors)
    if '-all' not in requested:
        return requested
    core = SimpleNamespace(**core)
    catalog = {row[3] for _, row in core.state.records(text, core) if row[1] == 'type'}
    registry = core.registry_records(text)
    views = {(row[2], row[3]) for _, _, row in registry}
    axes = {row[5] for _, _, row in registry if row[1] == 'axis'}
    for _, row in core.metadata(text):
        if row[1] == ('string', 'axis'):
            axes.add(row[5][1])
        elif row[1] == ('string', 'excluded') and (row[2][1], row[3][1]) not in views:
            raise ValueError('-all requires registry metadata for '+row[3][1]+'; rebuild all user modules')
    if axes-catalog:
        raise ValueError('-all requires type metadata for '+', '.join(sorted(axes-catalog))+
                         '; rebuild all user modules')
    return requested-{'-all'} | catalog


def transform(text, core, requested, max_cells):
    if not requested:
        return text, {}
    core = SimpleNamespace(**core)
    records = core.state.records(text, core)
    types, tags, runtime = defaultdict(list), defaultdict(list), defaultdict(list)
    unions = defaultdict(list)
    for ident, row in records:
        if row[1] == 'type':
            types[row[3]].append((ident, row))
        elif row[1] == 'tag':
            tags[row[3]].append((ident, row))
        elif row[1] == 'runtime':
            runtime[row[3]].append((ident, row))
        elif row[1] == 'union-storage':
            unions[row[3]].append(row)
    registry = core.registry_records(text)
    groups = defaultdict(list)
    for item in registry:
        groups[item[2][2], item[2][3]].append(item)
    fns, arrays = core.functions(text), core.initializers(text)
    nodes = dict(re.findall(r'^!(\d+) = !\{([^\n]*)\}$', text, re.M))
    replacements, contexts, local_indices, program_values = {}, {}, {}, {}

    def update(ident, values):
        fields = core.dispatch.fields(nodes[ident])
        replacements[ident] = [(kind, value) for (kind, _), value in zip(fields, values)]

    for name in sorted(requested):
        descriptions = types[name]
        complete = [row for _, row in descriptions if row[4] != 'opaque']
        if not complete:
            raise ValueError('cannot close type '+name+': complete definition is missing')
        if any(row[5] for row in complete):
            if not all(row[5] for row in complete):
                raise ValueError('incompatible const/open definitions for '+name)
            continue  # An already source-closed type needs no normalization.
        layouts = {tuple(row[4:5]+row[7:9]) for row in complete}
        if len(layouts) != 1:
            raise ValueError('incompatible open type layouts: '+name)
        form = complete[0][4]
        if form not in ('case', 'enum', 'nullptr', 'union'):
            raise ValueError('closing open '+form+' types is not supported yet: '+name)
        storage = core.state.union_layout(name, [row for _, row in descriptions], unions[name], True) if form == 'union' else None
        counts = {row[10] for _, row in descriptions if row[10]}
        if len(counts) != 1:
            raise ValueError('incompatible open count bindings: '+name)
        count = next(iter(counts))
        declarations, payloads, zeros, zero_payloads = {}, {}, set(), set()
        for row in complete:
            parts = row[9].split(';')
            zeros.add(parts[0])
            for part in parts[1:]:
                fields = part.split(':')
                if len(fields) != 6 or not fields[0].isdigit():
                    raise ValueError('invalid specialization description: '+name)
                index, label, payload = int(fields[0]), fields[1], tuple(fields[2:])
                if storage and (int(payload[1]) < 0 or int(payload[1]) > storage['size'] or
                                int(payload[2]) < 1 or int(payload[2]) > storage['align']):
                    raise ValueError('specialization exceeds union storage: '+name+'.'+label)
                if index == 0:
                    zero_payloads.add(part)
                    continue
                key = row[2], index
                if key in declarations and declarations[key] != label:
                    raise ValueError('conflicting local specialization indices: '+name)
                if label in payloads and payloads[label] != payload:
                    raise ValueError('incompatible specialization payload: '+name+'.'+label)
                declarations[key], payloads[label] = label, payload
        if len(zeros) != 1 or len(zero_payloads) > 1:
            raise ValueError('incompatible zero specialization: '+name)
        labels, bindings, local_bindings = {}, {}, {}
        for _, row in tags[name]:
            key = row[2], row[4]
            if key not in declarations or not row[5]:
                raise ValueError('tag has no specialization description: '+name)
            label, binding = declarations[key], row[5]
            if label in bindings and bindings[label] != binding:
                raise ValueError('specialization has inconsistent tag cells: '+name+'.'+label)
            if binding in labels and labels[binding] != label:
                raise ValueError('tag cell has different specialization names: '+name)
            labels[binding], bindings[label], local_bindings[key] = label, binding, binding
        if set(payloads) != set(bindings) or set(declarations) != set(local_bindings):
            raise ValueError('incomplete specialization tag metadata: '+name)
        extent = len(bindings)+1
        if extent > max_cells:
            raise ValueError('closed type exceeds static-state cell limit: '+name)
        env = {n: ('i32', 0) for n in {count, *labels}}
        for binding in env:
            core.state.definition(text, binding, 4, core)
        owners = {}
        for _, row in runtime[name]:
            if not row[4].startswith('tag:'):
                continue
            key = row[2], int(row[4][4:])
            if key not in local_bindings or row[5] in owners:
                raise ValueError('invalid open registration ownership: '+name)
            owners[row[5]] = local_bindings[key]
            core.state.runtime_check(row[5], 'ctors', 101, fns, arrays, core)
        if set(owners.values()) != set(labels):
            raise ValueError('incomplete open registration metadata: '+name)
        try:
            # Preserve numbering for this linked module order, including
            # duplicate registrations guarded by the shared nonzero tag cell.
            for _, fn, _ in arrays['ctors']:
                if fn not in owners:
                    continue
                binding = owners[fn]
                expected = {} if env[binding][1] else {
                    (count, 0, 4): env[count][1]+1,
                    (binding, 0, 4): env[count][1]+1}
                evaluated = core.state.Initializer(fns[fn]['body'], core, env, max_cells*4).run()
                if evaluated.writes != expected:
                    raise core.state.Retain('unexpected open registration effects: '+fn)
                for (cell, _, _), value in expected.items():
                    env[cell] = 'i32', value
        except core.state.Retain as error:
            raise ValueError('cannot close type '+name+': '+str(error)) from error
        if env[count][1] != extent-1 or {env[n][1] for n in labels} != set(range(1, extent)):
            raise ValueError('open registration does not form a dense registry: '+name)
        ordered = sorted(labels, key=lambda n: env[n][1])
        program_values.update(env)
        zero = next(iter(zeros))
        shape = ';'.join([zero, *sorted(zero_payloads), *(
            str(env[n][1])+':'+labels[n]+':'+':'.join(payloads[labels[n]]) for n in ordered)])
        for ident, row in descriptions:
            if row[4] != 'opaque':
                values = list(row)
                values[5], values[6], values[9] = 1, extent, shape
                update(ident, values)
        for ident, row in tags[name]:
            values = list(row)
            values[4] = env[row[5]][1]
            update(ident, values)
            local_indices[row[2], name, row[4]] = values[4]
        for ident, row in runtime[name]:
            if row[4].startswith('tag:'):
                values = list(row)
                values[4] = 'tag:'+str(env[owners[row[5]]][1])
                update(ident, values)
        contexts[name] = dict(name=name, form=form, extent=extent,
            numbering='linked-constructor-order', families=[],
            specializations=[dict(index=0, name=zero.split(':', 1)[1])]+[
                dict(index=env[n][1], name=labels[n]) for n in ordered])
        if storage:
            contexts[name]['storage'] = storage

    if contexts:
        for _, row in core.metadata(text):
            if row[1] == ('string', 'excluded') and (row[2][1], row[3][1]) not in groups:
                raise ValueError('closing open types requires registry metadata for '+row[3][1]+
                                 '; rebuild all user modules')
    for (source, family), rows in groups.items():
        axes = [row for _, _, row in rows if row[1] == 'axis']
        selected = [row for row in axes if row[5] in contexts]
        if not selected:
            continue
        headers = [row for _, _, row in rows if row[1] == 'family']
        if (len(headers) != 1 or headers[0][5] < 1 or len(axes) != headers[0][5] or
                {row[4] for row in axes} != set(range(headers[0][5]))):
            raise ValueError('incomplete registry axes: '+family)
        axes.sort(key=lambda row: row[4])
        extents, axis_values = [], dict(program_values)
        extent = 1
        for axis in axes:
            name = axis[5]
            descriptions = types[name]
            complete = [row for _, row in descriptions if row[4] != 'opaque']
            if name in contexts:
                count = contexts[name]['extent']
                contexts[name]['families'].append(family)
            elif complete and all(row[5] for row in complete):
                count = complete[0][6]
                if count < 1 or any(row[4:10] != complete[0][4:10] for row in complete):
                    raise ValueError('incompatible closed type descriptions: '+name)
                for _, row in descriptions:
                    if row[10]:
                        axis_values[row[10]] = 'i32', count-1
                for _, row in tags[name]:
                    if not 0 < row[4] < count:
                        raise ValueError('invalid closed tag index: '+name)
                    axis_values[row[5]] = 'i32', row[4]
            else:
                raise ValueError('closing '+family+' requires all polymorphic arguments to be closed; '
                                 'select --closed-type='+name)
            if axis[6] not in {row[10] for _, row in descriptions if row[10]}:
                raise ValueError('registry count binding disagrees with type: '+name)
            extents.append(count)
            extent *= count
            if extent > max_cells:
                raise ValueError('closed family exceeds static table cell limit: '+family)

        def flatten(coordinates):
            index = 0
            for coordinate, count in zip(coordinates, extents):
                index = index*count+coordinate
            return index

        for ident, _, row in rows:
            if row[1] != 'handler' or row[4] == '*':
                continue
            coordinates = [int(value) for value in row[4].split(',')]
            if len(coordinates) != len(axes):
                raise ValueError('handler has invalid coordinate arity: '+family)
            for i, (axis, index, count) in enumerate(zip(axes, coordinates, extents)):
                name = axis[5]
                if name in contexts and index:
                    key = source, name, index
                    if key not in local_indices:
                        raise ValueError('handler has an unknown local specialization: '+family)
                    coordinates[i] = local_indices[key]
                if not 0 <= coordinates[i] < count:
                    raise ValueError('handler has an out-of-range coordinate: '+family)
            values = list(row)
            values[4] = ','.join(map(str, coordinates))
            update(ident, values)
        # Check the actual slot writes after remapping. Both empty and occupied
        # tables matter: concrete handlers overwrite their slot, defaults and
        # error stubs must fill only holes regardless of constructor order.
        handlers = [(flatten(map(int, replacements[ident][4][1].split(','))), row[5]) for ident, _, row in rows
                    if row[1] == 'handler' and row[4] != '*']
        expected_handlers = set(handlers)
        defaults = [row[5] for _, _, row in rows if row[1] == 'handler' and row[4] == '*']
        fallbacks = [row[4] for _, _, row in rows if row[1] == 'fallback']
        table = headers[0][6]
        seen = []
        for _, _, row in rows:
            if row[1] != 'runtime' or row[4] not in ('handler', 'default', 'stub'):
                continue
            role, fn = row[4], row[5]
            core.state.runtime_check(fn, 'ctors', 361 if role == 'stub' else 301, fns, arrays, core)
            for occupied in (False, True):
                env = dict(axis_values, **{table: ('ptr', ('%dispatch', 0))})
                evaluator = core.state.Initializer(fns[fn]['body'], core, env, extent*8)
                evaluator.sizes['%dispatch'] = extent*8
                evaluator.zero.add('%dispatch')
                sentinel = ('%existing-handler', 0)
                initial = {(i*8, 8): sentinel for i in range(extent)} if occupied else {}
                for (offset, width), value in initial.items():
                    evaluator.memory['%dispatch', offset, width] = value
                try:
                    evaluator.run()
                except core.state.Retain as error:
                    raise ValueError('cannot close family '+family+': '+str(error)) from error
                actual = {(offset, width): value for (cell, offset, width), value in evaluator.memory.items()
                          if cell == '%dispatch'}
                if evaluator.writes:
                    raise ValueError('unaccounted registration side effects: '+family)
                if role == 'handler':
                    changes = [(key, value) for key, value in actual.items() if initial.get(key) != value]
                    if len(changes) != 1 or set(initial)-set(actual):
                        raise ValueError('handler coordinate disagrees with registration: '+family)
                    (offset, width), target = changes[0]
                    if (width != 8 or offset % 8 or not isinstance(target, tuple) or target[1] != 0 or
                            (offset//8, target[0]) not in expected_handlers):
                        raise ValueError('handler coordinate disagrees with registration: '+family)
                    if not occupied:
                        seen.append((offset//8, target[0]))
                else:
                    targets = defaults if role == 'default' else fallbacks
                    if len(targets) != 1:
                        raise ValueError('invalid fill target description: '+family)
                    expected = initial if occupied else {(i*8, 8): (targets[0], 0) for i in range(extent)}
                    if actual != expected:
                        raise ValueError('default/stub does not preserve registered handlers: '+family)
        if Counter(seen) != Counter(handlers):
            raise ValueError('handler registrations do not match metadata: '+family)
    for context in contexts.values():
        context['families'] = sorted(set(context['families']))
    edits = []
    for ident, fields in replacements.items():
        match = re.search('^!'+ident+r' = [^\n]*\n', text, re.M)
        edits.append((match.start(), match.end(), core.metadata_line(ident, fields)))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start]+replacement+text[end:]
    return text, contexts
