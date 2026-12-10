#!/usr/bin/env python3
"""Exercise static dispatch with real multi-unit LLVM programs."""
import argparse
import hashlib
import importlib.util
import itertools
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True


def run(*args, expected=0, env=None):
    process = subprocess.run([str(arg) for arg in args], text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=60, env=env)
    if process.returncode != expected:
        raise AssertionError(f"{args}: exit {process.returncode}, expected {expected}\n"+process.stdout+process.stderr)
    return process


class StaticDispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = options.source_dir.resolve()
        cls.out = options.result_dir.resolve()
        cls.out.mkdir(parents=True, exist_ok=True)
        cls.tool = cls.root / 'cmake/ppc-static-dispatch.py'
        cls.example = cls.root / 'examples/llvm/closed-registry'
        cls.inputs = {}
        for mode in ('runtime', 'table', 'switch'):
            cls.inputs[mode] = [cls.compile_file(cls.example/(unit+'.c'), mode+'-'+unit, mode)
                                for unit in ('main', 'special', 'default')]
        cls.base = cls.inputs['runtime']
        cls.static, cls.result = cls.freeze(cls.base, 'program')
        cls.baseline = cls.out/'baseline.ll'
        run(options.llvm_link, '-S', *cls.base, '-o', cls.baseline)
        for stem, path in (('baseline', cls.baseline), ('static', cls.static)):
            optimized = cls.out/(stem+'.O2.ll')
            run(options.llvm_opt, '-S', '-passes=default<O2>', '-verify-each', path, '-o', optimized)
            cls.execute(optimized, stem+'-O2', 'closed registry OK\n')
        spec = importlib.util.spec_from_file_location('static_tool', cls.tool)
        cls.reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.reader)

    @classmethod
    def compile_file(cls, path, stem, mode='runtime'):
        output = cls.out/(stem+'.ll')
        run(options.compiler, '--ppc-dispatch='+mode, '-S', '-emit-llvm', '-I'+str(cls.example), path, '-o', output)
        return output

    @classmethod
    def compile_text(cls, stem, text, mode='runtime'):
        source = cls.out/(stem+'.c')
        source.write_text(text)
        return cls.compile_file(source, stem, mode)

    @classmethod
    def freeze(cls, inputs, stem, expected=0, extra=(), closed=True):
        output = cls.out/(stem+'.ll')
        report = cls.out/(stem+'.json')
        run(sys.executable, cls.tool, *inputs, *(('--closed-program',) if closed else ()),
            '--llvm-as', options.llvm_as, '--llvm-opt', options.llvm_opt, '--llvm-link', options.llvm_link,
            '-o', output, '--report', report, *extra, expected=expected)
        return output, json.loads(report.read_text()) if expected == 0 else None

    @classmethod
    def execute(cls, path, stem, expected):
        obj, exe = cls.out/(stem+'.o'), cls.out/(stem+'.exe')
        run(options.llvm_llc, '-O=2', '-filetype=obj', '-relocation-model=pic', path, '-o', obj)
        run(options.host_cc, obj, '-o', exe)
        cls_output = run(exe)
        if cls_output.stdout != expected or cls_output.stderr:
            raise AssertionError('execution mismatch: '+cls_output.stdout+cls_output.stderr)

    def test_immutable_table_and_removed_lifecycle(self):
        result = self.result
        self.assertTrue(result['optimization_applied'])
        self.assertEqual('explicit-input-set', result['program_completeness'])
        self.assertEqual(['registry_combine'], result['selected_families'])
        self.assertEqual(11, len(result['audit']['removed_runtime']))
        text = self.static.read_text()
        self.assertIn('private unnamed_addr constant [6 x ptr]', text)
        self.assertIn('internal constant ptr', text)
        self.assertIn('!ppchibicc.closed_program', text)
        for name in result['audit']['removed_runtime']:
            self.assertNotIn(name, text)
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), result['output_sha256'])
        self.assertEqual(3, len(result['inputs']))
        self.execute(self.static, 'static-unoptimized', 'closed registry OK\n')

    def test_known_call_becomes_constant(self):
        before = self.reader.functions((self.out/'baseline.O2.ll').read_text())['registry_known']['body']
        after = self.reader.functions((self.out/'static.O2.ll').read_text())['registry_known']['body']
        self.assertIn('call i32 %', before)
        self.assertIn('ret i32 507', after)
        self.assertNotIn('call ', after)
        lines = ['# Статические таблицы закрытой диспетчеризации', '',
            'Программа из трёх явно перечисленных LLVM-модулей; матрица `2×3`.', '',
            'Удалено 11 функций выделения, заполнения, проверки и освобождения этой таблицы.', '',
            '`registry_known` после O2:', '', '```llvm', after.strip(), '```', '',
            'При runtime-таблице здесь сохраняется косвенный вызов. Статический вариант возвращает 507.', '',
            'Динамические признаки продолжают индексировать неизменяемый массив; это не измерение быстродействия.', '']
        (self.out/'report.md').write_text('\n'.join(lines), encoding='utf-8')

    def test_all_modes_and_module_orders(self):
        for mode, paths in self.inputs.items():
            for index, order in enumerate(itertools.permutations(paths)):
                output, _ = self.freeze(order, mode+'-order-'+str(index))
                self.execute(output, mode+'-order-'+str(index), 'closed registry OK\n')

    @classmethod
    def state_inputs(cls, stem):
        return [cls.compile_file(cls.root/'test/ppc-static-state'/(unit+'.c'), stem+'-'+unit)
                for unit in ('main', 'opaque', 'objects')]

    def test_static_service_state_across_modules(self):
        inputs = self.state_inputs('state')
        for index, order in enumerate(itertools.permutations(inputs)):
            output, report = self.freeze(order, 'state-order-'+str(index), extra=('--allow-empty',))
            self.assertTrue(report['state_optimization_applied'])
            self.assertTrue(report['optimization_applied'])
            self.assertEqual(['state_get'], report['selected_families'])
            audit = report['audit']
            self.assertEqual(['StateChoice', 'StateDefault', 'StateEmpty', 'StateEnum', 'StatePointer', 'StateUnion'], audit['static_types'])
            self.assertIn('shared_choice', audit['static_objects'])
            self.assertIn('choices', audit['static_objects'])
            self.assertIn('state_box', audit['static_objects'])
            self.assertTrue(any(r.get('object') == 'volatile_choice' for r in audit['retained_state']))
            text = output.read_text()
            self.assertIn('private global [3 x i32] [i32 0, i32 1, i32 2]', text)
            for fn in audit['removed_state_runtime']:
                self.assertNotIn(fn, text)
            self.execute(output, 'state-order-'+str(index), 'static state OK\n')
        for backend in ('native', 'llvm'):
            exe = self.out/('state-'+backend+'.exe')
            run(options.compiler, *(['--backend=llvm'] if backend == 'llvm' else []),
                *(self.root/'test/ppc-static-state'/(n+'.c') for n in ('main', 'opaque', 'objects')), '-o', exe,
                env=dict(os.environ, PPCHIBICC_LLVM_OPT=str(options.llvm_opt), PPCHIBICC_LLVM_LLC=str(options.llvm_llc)))
            self.assertEqual('static state OK\n', run(exe).stdout)

    def test_incompatible_closed_service_descriptions(self):
        inputs = self.state_inputs('state-conflict')
        different = self.compile_text('state-different', '''
typedef struct StateChoice { int common; } case { void first; long second; } const StateChoice;
''')
        self.freeze([*inputs, different], 'state-conflict', expected=2, extra=('--allow-empty',))

    def test_service_binding_escape_retains_runtime(self):
        inputs = self.state_inputs('state-escape')
        escape = self.compile_text('state-address', '''
extern int __ppc_StateChoice_count;
int *state_escape(void) { return &__ppc_StateChoice_count; }
''')
        output, report = self.freeze([*inputs, escape], 'state-escape-result', extra=('--allow-empty',))
        self.assertNotIn('StateChoice', report['audit']['static_types'])
        self.assertTrue(any(r.get('type') == 'StateChoice' and 'escapes' in r['reason'] for r in report['audit']['retained_state']))
        self.execute(output, 'state-escape-result', 'static state OK\n')

    def test_service_initializer_side_effect_is_preserved(self):
        inputs = self.state_inputs('state-side-effect')
        text = inputs[0].read_text()
        meta = self.reader.state.records(text, self.reader)
        fn = next(row[5] for _, row in meta if row[1] == 'runtime' and row[3] == 'StateEnum' and row[4] == 'tag:1')
        body = self.reader.functions(text)[fn]['body']
        # Add a real observable side effect in the registration path.
        updated = body.rsplit('  ret void', 1)
        text = text.replace(body, updated[0]+'  call i32 @putchar(i32 33)\n  ret void'+updated[1])
        text += '\ndeclare i32 @putchar(i32)\n'
        inputs[0].write_text(text)
        output, report = self.freeze(inputs, 'state-side-effect-result', extra=('--allow-empty',))
        self.assertNotIn('StateEnum', report['audit']['static_types'])
        self.assertIn(fn, self.reader.functions(output.read_text()))
        self.execute(output, 'state-side-effect-result', '!static state OK\n')

    def test_strong_global_initializer_is_preserved(self):
        inputs = self.state_inputs('state-strong')
        strong = self.compile_text('state-strong-definition', '''
#include "'''+str(self.root/'test/ppc-static-state/types.h')+'''"
StateChoice.second shared_choice = {73, 19};
''')
        output, report = self.freeze([*inputs, strong], 'state-strong-result', extra=('--allow-empty',))
        self.assertNotIn('shared_choice', report['audit']['static_objects'])
        self.assertTrue(any(r.get('object') == 'shared_choice' for r in report['audit']['retained_state']))
        self.execute(output, 'state-strong-result', 'static state OK\n')

    def test_unrelated_constructor_and_open_nested_object_are_preserved(self):
        inputs = self.state_inputs('state-unrelated')
        text = inputs[0].read_text()
        array = re.search(r'^@llvm\.global_ctors = appending global \[(\d+) x \{ i32, ptr, ptr \}\] \[(.*?)\]', text, re.M | re.S)
        entry = '{ i32, ptr, ptr } { i32 500, ptr @user_init, ptr null }'
        replacement = '@llvm.global_ctors = appending global ['+str(int(array[1])+1)+' x { i32, ptr, ptr }] ['+array[2]+', '+entry+']'
        text = text[:array.start()]+replacement+text[array.end():]
        text += '\ndefine internal void @user_init() {\nentry:\n  store i32 17, ptr @user_started, align 1\n  ret void\n}\n'
        inputs[0].write_text(text)
        nested = self.compile_text('state-open-nested', '''
typedef struct StateOpen {} enum { first } StateOpen;
typedef struct StateNested {} case { StateOpen child; } const StateNested;
StateNested.child state_nested;
''')
        output, report = self.freeze([*inputs, nested], 'state-unrelated-result', extra=('--allow-empty',))
        self.assertIn('user_init', self.reader.functions(output.read_text()))
        self.assertTrue(any(r.get('object') == 'state_nested' for r in report['audit']['retained_state']))
        self.assertTrue(any(r.get('type') == 'StateOpen' for r in report['audit']['retained_state']))
        self.execute(output, 'state-unrelated-result', 'static state OK\n')

    def test_service_priority_and_outside_calls_retain_runtime(self):
        for kind in ('priority', 'call'):
            inputs = self.state_inputs('state-'+kind)
            text = inputs[0].read_text()
            fn = next(row[5] for _, row in self.reader.state.records(text, self.reader)
                      if row[1] == 'runtime' and row[3] == 'StateEnum' and row[4] == 'ptr-init')
            if kind == 'priority':
                text = text.replace('i32 151, ptr @"'+fn+'",', 'i32 152, ptr @"'+fn+'",')
            else:
                text += '\ndefine void @outside_state_call() {\nentry:\n  call void @"'+fn+'"()\n  ret void\n}\n'
            inputs[0].write_text(text)
            output, report = self.freeze(inputs, 'state-'+kind+'-result', extra=('--allow-empty',))
            self.assertNotIn('StateEnum', report['audit']['static_types'])
            self.assertIn(fn, self.reader.functions(output.read_text()))
            self.execute(output, 'state-'+kind+'-result', 'static state OK\n')

    def test_service_metadata_absence_and_limits(self):
        inputs = self.state_inputs('state-legacy')
        for path in inputs:
            text = path.read_text()
            ids = {ident for ident, _ in self.reader.state.records(text, self.reader)}
            text = re.sub(r'^!ppchibicc\.state = [^\n]*\n', '', text, flags=re.M)
            text = re.sub(r'^!(\d+) = [^\n]*\n', lambda m: '' if m[1] in ids else m[0], text, flags=re.M)
            path.write_text(text)
        output, report = self.freeze(inputs, 'state-legacy-result', extra=('--allow-empty',))
        self.assertFalse(report['state_optimization_applied'])
        self.execute(output, 'state-legacy-result', 'static state OK\n')
        inputs = self.state_inputs('state-limit')
        output, report = self.freeze(inputs, 'state-limit-result', extra=('--allow-empty', '--max-cells', '2'))
        self.assertNotIn('StateChoice', report['audit']['static_types'])
        self.assertIn('StatePointer', report['audit']['static_types'])
        self.execute(output, 'state-limit-result', 'static state OK\n')

    def test_multimethods_records_varargs_and_open_neighbors(self):
        for mode in ('runtime', 'table', 'switch'):
            sources = ('test/llvm/valid/ppc-closed-multimethod.c',
                       'test/llvm/support/closed-multimethod-override.c',
                       'test/llvm/support/closed-multimethod-opaque.c')
            inputs = [self.compile_file(self.root/source, 'multi-'+mode+'-'+str(i), mode)
                      for i, source in enumerate(sources)]
            output, report = self.freeze(inputs, 'multi-'+mode)
            self.assertIn('multi_late', report['selected_families'])
            self.assertIn('multi_remote', report['selected_families'])
            self.assertNotIn('multi_open_left', report['selected_families'])
            self.assertTrue({4, 6, 12, 24} <= {f['cell_count'] for f in report['functions']})
            for level in (0, 2):
                optimized = self.out/('multi-'+mode+'-O'+str(level)+'.ll')
                run(options.llvm_opt, '-S', '-passes='+('verify' if level == 0 else 'default<O2>'),
                    '-verify-each', output, '-o', optimized)
                self.execute(optimized, 'multi-'+mode+'-O'+str(level), 'closed multimethod OK\n')

    def test_explicit_program_contract_entry_and_limit(self):
        self.freeze(self.base, 'no-contract', expected=2, closed=False)
        self.freeze(self.base[1:], 'no-entry', expected=2)
        self.freeze(self.base, 'too-small', expected=2, extra=('--family', 'registry_combine', '--max-cells', '5'))
        self.freeze(self.base, 'absent', expected=2, extra=('--family', 'absent'))

    def test_incomplete_and_opaque_and_order_dependent(self):
        self.freeze(self.base[:2], 'incomplete', expected=2, extra=('--family', 'registry_combine'))
        opaque = self.compile_text('opaque', 'struct RegistryLeft; struct RegistryRight;\n'
            'int registry_combine<struct RegistryLeft*a,struct RegistryRight*b>(int x)=0;\n')
        override = self.compile_text('private', '#include "api.h"\n'
            'static int registry_combine<RegistryLeft.one*a,RegistryRight.two*b>(int x){return 900+x;}\n')
        output, report = self.freeze(self.base+[opaque], 'resolved-opaque', extra=('--family', 'registry_combine'))
        self.assertTrue(any(r['name'] == 'registry_combine' for r in report['audit']['opaque_resolutions']))
        self.execute(output, 'resolved-opaque', 'closed registry OK\n')
        self.freeze(self.base+[override], 'blocked-private', expected=2,
                    extra=('--family', 'registry_combine'))

    def test_completeness_is_independent_of_static_table_limit(self):
        folder = self.root/'test/ppc-closed-completeness'
        inputs = [self.compile_file(folder/(unit+'.c'), 'required-'+unit) for unit in ('main', 'handlers')]
        output, report = self.freeze(inputs, 'required-limited', extra=('--allow-empty', '--max-cells', '2'))
        self.assertFalse(report['optimization_applied'])
        self.assertIn(dict(name='required_pair', cell_count=6, coverage='concrete'), report['audit']['completeness_checks'])
        self.execute(output, 'required-limited', '')
        # A missing combination must fail even when the family is not selected.
        self.freeze(inputs[:1], 'required-missing-limited', expected=2,
                    extra=('--allow-empty', '--max-cells', '2'))

    def test_large_sparse_required_matrix(self):
        generic = ', '.join('Huge *x'+str(i) for i in range(40))
        concrete = ', '.join('Huge.void *x'+str(i) for i in range(40))
        source = self.compile_text('required-huge',
            'typedef struct Huge {} enum { one } const Huge;\n'+
            'int huge<'+generic+'>(void) = 0;\n'+
            'int huge<'+concrete+'>(void) { return 0; }\n'+
            'int main(void) { return 0; }\n')
        report = self.reader.dispatch.collect([source], 2)
        self.assertEqual('limited', report['functions'][0]['status'])
        with self.assertRaisesRegex(ValueError, '1099511627775 of 1099511627776 combinations') as error:
            self.reader.check_completeness(report)
        self.assertIn('Huge.one', str(error.exception))
        self.assertEqual(10, len(str(error.exception).splitlines()))  # bounded diagnostic

    @classmethod
    def opaque_inputs(cls, stem, mode='runtime'):
        folder = cls.root/'test/ppc-closed-completeness'
        return [cls.compile_file(folder/(unit+'.c'), stem+'-'+unit, mode)
                for unit in ('opaque-main', 'handlers', 'opaque')]

    def test_opaque_registry_all_module_orders(self):
        for mode in ('runtime', 'table', 'switch'):
            inputs = self.opaque_inputs('opaque-'+mode, mode)
            for index, order in enumerate(itertools.permutations(inputs)):
                stem = 'opaque-'+mode+'-order-'+str(index)
                output, report = self.freeze(order, stem, extra=('--family', 'required_pair'))
                self.assertEqual(['required_pair'], report['selected_families'])
                self.assertTrue(all(r['static_state'] for r in report['audit']['opaque_resolutions']))
                text = output.read_text()
                self.assertNotIn('@llvm.global_ctors', text)
                self.assertNotIn('@llvm.global_dtors', text)
                self.assertNotIn('__ppc_ctor_361_fill', text)
                self.execute(output, stem, 'opaque registry OK\n')

    def test_opaque_default_with_types_only_module(self):
        types = self.compile_text('opaque-types-only', '''
typedef struct RequiredLeft {} case { default void origin; void one; } const RequiredLeft;
typedef struct RequiredRight {} enum { one, two } const RequiredRight;
''')
        self.assertFalse(self.reader.dispatch.read_module(types)[1])
        default = self.compile_text('opaque-default-definition', '''
struct RequiredLeft; struct RequiredRight;
int required_pair<struct RequiredLeft *left, struct RequiredRight *right>(void) { return 12; }
''')
        client = self.compile_text('opaque-types-client', '''
struct RequiredLeft; struct RequiredRight;
int required_pair<struct RequiredLeft *left, struct RequiredRight *right>(void) = 0;
int main(void) { return required_pair<get_spec_ptr(struct RequiredLeft, 1),
                                    get_spec_ptr(struct RequiredRight, 2)>() != 12; }
''')
        for index, order in enumerate(itertools.permutations((types, default, client))):
            stem = 'opaque-types-order-'+str(index)
            output, report = self.freeze(order, stem, extra=('--family', 'required_pair'))
            self.assertEqual(2, len(report['audit']['opaque_resolutions']))
            self.assertIn(dict(name='required_pair', cell_count=6, coverage='default'), report['audit']['completeness_checks'])
            self.execute(output, stem, '')

    def test_opaque_missing_handlers_limits_and_legacy_metadata(self):
        inputs = self.opaque_inputs('opaque-missing')
        for extra in (('--allow-empty',), ('--allow-empty', '--max-cells', '2')):
            self.freeze([inputs[0], inputs[2]], 'opaque-incomplete', expected=2, extra=extra)
        text = inputs[2].read_text()
        root = re.search(r'^!ppchibicc\.registry = !\{([^\n]*)\}\n', text, re.M)
        self.assertIsNotNone(root)
        ids = set(re.findall(r'!(\d+)', root[1]))
        text = text[:root.start()]+text[root.end():]
        text = re.sub(r'^!(\d+) = [^\n]*\n', lambda m: '' if m[1] in ids else m[0], text, flags=re.M)
        inputs[2].write_text(text)
        output, report = self.freeze(inputs, 'opaque-legacy-result', extra=('--allow-empty',))
        self.assertFalse(report['optimization_applied'])
        self.assertFalse(report['audit']['opaque_resolutions'])
        self.execute(output, 'opaque-legacy-result', 'opaque registry OK\n')

    def test_opaque_mutable_state_and_initializer_audit(self):
        inputs = self.opaque_inputs('opaque-audit')
        escape = self.compile_text('opaque-count-escape', '''
extern int __ppc_RequiredRight_count;
int *opaque_count_escape(void) { return &__ppc_RequiredRight_count; }
''')
        output, report = self.freeze([*inputs, escape], 'opaque-escape-result', extra=('--allow-empty',))
        self.assertFalse(report['optimization_applied'])
        self.assertTrue(any(not r['static_state'] for r in report['audit']['opaque_resolutions']))
        self.execute(output, 'opaque-escape-result', 'opaque registry OK\n')
        self.freeze([*inputs, escape], 'opaque-escape-required', expected=2, extra=('--family', 'required_pair'))
        original = inputs[2].read_text()
        runtime = next(self.reader.dispatch.fields(row) for row in re.findall(r'^!\d+ = !\{([^\n]*)\}$', original, re.M)
                       if '!"ppchibicc.registry.v1", !"runtime"' in row and '!"allocate"' in row)
        body = self.reader.functions(original)[runtime[5][1]]['body']
        variants = [original.replace(body, body.replace('"entry":\n',
                    '"entry":\n  store i32 1, ptr @opaque_side_effect, align 4\n', 1))+
                    '\n@opaque_side_effect = global i32 0, align 4\n',
                    original.replace('i32 361, ptr ', 'i32 362, ptr '),
                    original.replace('ppchibicc.registry.v1', 'ppchibicc.registry.v999')]
        for index, text in enumerate(variants):
            path = self.out/('opaque-invalid-'+str(index)+'.ll')
            path.write_text(text)
            self.freeze([*inputs[:2], path], 'opaque-audit-blocked-'+str(index), expected=2)

    def test_opaque_unknown_layout_and_incompatible_abi(self):
        unknown = self.compile_text('opaque-unknown-layout', '''
struct Unknown;
int unknown<struct Unknown *x>(void) { return 42; }
int main(void) { return 0; }
''')
        output, report = self.freeze([unknown], 'opaque-unknown-result', extra=('--allow-empty',))
        self.assertFalse(report['optimization_applied'])
        self.assertFalse(report['audit']['opaque_resolutions'])
        self.assertEqual('excluded', report['unselected_families'][0]['status'])
        self.execute(output, 'opaque-unknown-result', '')
        inputs = self.opaque_inputs('opaque-incompatible')
        source = (self.root/'test/ppc-closed-completeness/opaque.c').read_text()
        for index, text in enumerate((source.replace('int required_pair<', 'long required_pair<'),
                                     source.replace('RequiredLeft', 'SwapTemporary')
                                           .replace('RequiredRight', 'RequiredLeft')
                                           .replace('SwapTemporary', 'RequiredRight'))):
            wrong = self.compile_text('opaque-wrong-abi-'+str(index), text)
            self.freeze([*inputs[:2], wrong], 'opaque-incompatible-'+str(index), expected=2,
                        extra=('--family', 'required_pair'))

    @classmethod
    def open_inputs(cls, stem, mode='runtime'):
        folder = cls.root/'test/ppc-open-static'
        main = cls.compile_text(stem+'-main', '#define REPORT_INDICES\n#include "'+str(folder/'main.c')+'"\n', mode)
        return [main, *[cls.compile_file(folder/(unit+'.c'), stem+'-'+unit, mode) for unit in ('first', 'second')]]

    def test_source_open_enum_case_all_module_orders(self):
        for mode in ('runtime', 'table', 'switch'):
            inputs = self.open_inputs('open-'+mode, mode)
            for index, order in enumerate(itertools.permutations(inputs)):
                stem = 'open-'+mode+'-order-'+str(index)
                output, report = self.freeze(order, stem, extra=('--type', 'OpenColor', '--type', 'OpenShape'))
                self.assertEqual(['color', 'shape'], report['selected_families'])
                closures = {r['name']: r for r in report['audit']['closed_program_types']}
                self.assertEqual({'OpenColor', 'OpenShape'}, set(closures))
                values = {name: {s['name']: s['index'] for s in row['specializations']} for name, row in closures.items()}
                numbers = [values['OpenColor'][k] for k in ('red', 'blue', 'green')]+[values['OpenShape'][k] for k in ('point', 'box', 'circle')]
                expected = ' '.join(map(str, numbers))+'\nopen static registry OK\n'
                self.execute(output, stem, expected)
                baseline = self.out/(stem+'-baseline.ll')
                run(options.llvm_link, '-S', *order, '-o', baseline)
                self.execute(baseline, stem+'-baseline', expected)
                for fn in self.reader.functions(output.read_text()):
                    self.assertFalse(fn.startswith(('__ppc_ctor_101_', '__ppc_ctor_151_', '__ppc_ctor_201_', '__ppc_ctor_361_', '__ppc_dtor_151_', '__ppc_dtor_201_')))

    def test_source_open_selection_is_explicit(self):
        inputs = self.open_inputs('open-selected')
        output, report = self.freeze(inputs, 'open-default', extra=('--allow-empty',))
        self.assertFalse(report['optimization_applied'])
        self.assertFalse(report['audit']['closed_program_types'])
        output, report = self.freeze(inputs, 'open-color-only', extra=('--type', 'OpenColor'))
        self.assertEqual(['color'], report['selected_families'])
        self.assertEqual(['OpenColor'], report['closed_types'])
        self.assertTrue(any(f['name'] == 'shape' and f['status'] == 'excluded' for f in report['unselected_families']))

    def test_source_open_constraints_and_conflicting_payloads(self):
        inputs = self.open_inputs('open-invalid')
        folder = self.root/'test/ppc-open-static'
        conflict = self.compile_text('open-conflict', '#include "'+str(folder/'types.h')+'"\nOpenShape + { double box; };\n')
        self.freeze([*inputs, conflict], 'open-conflict-result', expected=2, extra=('--type', 'OpenShape'))
        escape = self.compile_text('open-state-escape', 'extern int __ppc_OpenColor_count; int *escape(void){return &__ppc_OpenColor_count;}\n')
        self.freeze([*inputs, escape], 'open-escape-result', expected=2, extra=('--type', 'OpenColor'))
        self.freeze(inputs, 'open-unknown-result', expected=2, extra=('--type', 'UnknownType'))
        self.freeze(inputs, 'open-limit-result', expected=2, extra=('--type', 'OpenColor', '--max-cells', '2'))
        original = inputs[2].read_text()
        inputs[2].write_text(original.replace('i32 101, ptr ', 'i32 102, ptr '))
        self.freeze(inputs, 'open-priority-result', expected=2, extra=('--type', 'OpenColor'))
        body = next(fn['body'] for n, fn in self.reader.functions(original).items()
                    if n.startswith('__ppc_ctor_301_handler_') and '__ppc_color_OpenColor_green' in fn['body'])
        bad_body = body.replace('@"__ppc_OpenColor_green_tag"', '@"__ppc_OpenColor_red_tag"')
        self.assertNotEqual(body, bad_body)
        inputs[2].write_text(original.replace(body, bad_body))
        self.freeze(inputs, 'open-wrong-slot', expected=2, extra=('--type', 'OpenColor'))
        root = re.search(r'^!ppchibicc\.registry = !\{([^\n]*)\}\n', original, re.M)
        ids = set(re.findall(r'!(\d+)', root[1]))
        legacy = original[:root.start()]+original[root.end():]
        legacy = re.sub(r'^!(\d+) = [^\n]*\n', lambda m: '' if m[1] in ids else m[0], legacy, flags=re.M)
        inputs[2].write_text(legacy)
        self.freeze(inputs, 'open-legacy-registry', expected=2, extra=('--type', 'OpenColor'))

    def test_source_open_empty_and_named_zero(self):
        source = self.compile_text('open-empty-named', '''
typedef struct Empty {} enum {} Empty;
typedef struct Named {} case { default void origin; void one; } Named;
int pick_named<Named *x>(void) = 0;
int pick_named<Named.origin *x>(void) { return 0; }
int pick_named<Named.one *x>(void) { return 1; }
int main(void) {
  return get_spec_size(Empty) != 1 || get_spec_var_index(get_spec_ptr(Empty, 0)) != 0 ||
         pick_named<get_spec_ptr(Named, 0)>() != 0 || pick_named<get_spec_ptr(Named, 1)>() != 1;
}
''')
        output, report = self.freeze([source], 'open-empty-named-result', extra=('--type', 'Empty', '--type', 'Named'))
        self.assertEqual([1, 2], [t['extent'] for t in report['audit']['closed_program_types']])
        self.execute(output, 'open-empty-named-result', '')

    def test_source_open_late_default_and_opaque_client(self):
        folder = self.root/'test/ppc-open-static'
        inputs = [self.compile_file(folder/(unit+'.c'), 'open-default-'+unit) for unit in ('main', 'first')]
        missing = self.compile_text('open-default-second',
            '#include "'+str(folder/'types.h')+'"\n'+
            (folder/'second.c').read_text().replace('#include "types.h"', '')
                 .replace('int color<OpenColor.green *x>(void) { return 30; }', ''))
        default = self.compile_text('open-late-default', '#include "'+str(folder/'types.h')+'"\n'
            'int color<OpenColor *x>(void) { return 30; }\n')
        opaque = self.compile_text('open-forward-client', '''
struct OpenColor;
int color<struct OpenColor *x>(void) = 0;
int opaque_color(struct OpenColor *x) { return color<x>(); }
''')
        for index, order in enumerate(([default, *inputs, missing, opaque], [*inputs, missing, opaque, default])):
            output, report = self.freeze(order, 'open-late-default-'+str(index), extra=('--type', 'OpenColor', '--type', 'OpenShape'))
            self.assertIn(dict(name='color', cell_count=4, coverage='default'), report['audit']['completeness_checks'])
            self.execute(output, 'open-late-default-'+str(index), 'open static registry OK\n')

    def test_source_open_default_must_preserve_occupied_slots(self):
        inputs = self.open_inputs('open-fill')
        folder = self.root/'test/ppc-open-static'
        default = self.compile_text('open-fill-default', '#include "'+str(folder/'types.h')+'"\n'
            'int color<OpenColor *x>(void) { return 99; }\n')
        text = default.read_text()
        body = next(fn['body'] for n, fn in self.reader.functions(text).items() if n.startswith('__ppc_ctor_301_fill_'))
        branches = list(re.finditer(r'br i1 %[-a-zA-Z$._0-9]+, label (%"[^"]+"), label %"[^"]+"', body))
        self.assertEqual(2, len(branches))
        guard = branches[1]
        bad = body[:guard.start()]+'br label '+guard[1]+body[guard.end():]
        default.write_text(text.replace(body, bad))
        self.freeze([*inputs, default], 'open-unconditional-default', expected=2, extra=('--type', 'OpenColor'))

    @classmethod
    def multi_inputs(cls, stem, mode='runtime'):
        folder = cls.root/'test/ppc-open-multimethod'
        return [cls.compile_file(folder/(unit+'.c'), stem+'-'+unit, mode) for unit in ('main', 'first', 'second')]

    def test_source_open_multimethod_all_orders_and_dispatch_modes(self):
        for mode in ('runtime', 'table', 'switch'):
            inputs = self.multi_inputs('open-multimethod-'+mode, mode)
            for i, order in enumerate(itertools.permutations(inputs)):
                stem = 'open-multimethod-'+mode+'-'+str(i)
                output, report = self.freeze(order, stem, extra=('--type', 'MultiColor', '--type', 'MultiShape'))
                self.assertEqual(['cross', 'mixed', 'repeated', 'triple'], report['selected_families'])
                self.assertEqual([8, 16, 16, 32], sorted(row['cell_count'] for row in report['audit']['completeness_checks']))
                closures = {row['name']: row for row in report['audit']['closed_program_types']}
                self.assertEqual(['cross', 'mixed', 'repeated', 'triple'], closures['MultiColor']['families'])
                self.assertEqual(['cross', 'triple'], closures['MultiShape']['families'])
                self.execute(output, stem, 'open multimethod registry OK\n')
                baseline = self.out/(stem+'-baseline.ll')
                run(options.llvm_link, '-S', *order, '-o', baseline)
                self.execute(baseline, stem+'-baseline', 'open multimethod registry OK\n')
                for fn in self.reader.functions(output.read_text()):
                    self.assertFalse(fn.startswith(('__ppc_ctor_101_', '__ppc_ctor_151_', '__ppc_ctor_201_',
                        '__ppc_ctor_301_', '__ppc_ctor_361_', '__ppc_dtor_151_', '__ppc_dtor_201_')))

    def test_source_open_multimethod_opaque_default(self):
        folder = self.root/'test/ppc-open-multimethod'
        main = (folder/'main.c').read_text().replace('#include "types.h"', '#include "'+str(folder/'types.h')+'"')
        main = main.replace('int cross<MultiColor *left, MultiShape *right>(int bias) {\n'
                            '  return get_spec_var_index(left)*100+get_spec_var_index(right)*10+bias;\n}', '')
        main = main.replace('colors[i]*100+shapes[j]*10+3', '80')
        inputs = [self.compile_text('multi-opaque-main', main), *[
            self.compile_file(folder/(unit+'.c'), 'multi-opaque-'+unit) for unit in ('first', 'second')]]
        opaque = self.compile_text('multi-opaque-default', '''
struct MultiColor; struct MultiShape;
int cross<struct MultiColor *left, struct MultiShape *right>(int bias) { return 77+bias; }
int opaque_cross(struct MultiColor *left, struct MultiShape *right) { return cross<left, right>(3); }
''')
        for i, order in enumerate(([opaque, *inputs], [*inputs, opaque])):
            output, report = self.freeze(order, 'multi-opaque-'+str(i), extra=('--type', 'MultiColor', '--type', 'MultiShape'))
            self.assertIn(dict(name='cross', cell_count=16, coverage='default'), report['audit']['completeness_checks'])
            self.execute(output, 'multi-opaque-'+str(i), 'open multimethod registry OK\n')

    def test_source_open_multimethod_requires_every_axis_and_bounded_product(self):
        inputs = self.multi_inputs('multi-bounded')
        self.freeze(inputs, 'multi-partly-open', expected=2, extra=('--type', 'MultiColor'))
        self.freeze(inputs, 'multi-large-product', expected=2,
                    extra=('--type', 'MultiColor', '--type', 'MultiShape', '--max-cells', '16'))
        extra = self.compile_text('multi-ambiguous', '#include "'+str(self.root/'test/ppc-open-multimethod/types.h')+'"\n'
            'int repeated<MultiColor.red *left, MultiColor.red *right>(void) { return 999; }\n')
        self.freeze([*inputs, extra], 'multi-ambiguous-result', expected=2, extra=('--type', 'MultiColor', '--type', 'MultiShape'))

    def test_source_open_multimethod_checks_actual_second_coordinate(self):
        inputs = self.multi_inputs('multi-slot')
        original = inputs[1].read_text()
        body = next(fn['body'] for n, fn in self.reader.functions(original).items()
                    if n.startswith('__ppc_ctor_301_handler_') and '__ppc_cross_' in fn['body'])
        changed = body.replace('@"__ppc_MultiShape_box_tag"', '@"__ppc_MultiShape_point_tag"')
        self.assertNotEqual(body, changed)
        inputs[1].write_text(original.replace(body, changed))
        self.freeze(inputs, 'multi-wrong-second-slot', expected=2, extra=('--type', 'MultiColor', '--type', 'MultiShape'))

    def test_source_open_multimethod_complete_matrix_without_default(self):
        folder = self.root/'test/ppc-closed-completeness'
        header = (folder/'types.h').read_text().replace(' const ', ' ')
        main = self.compile_text('open-required-main', header+(folder/'main.c').read_text().replace('#include "types.h"', ''))
        original = (folder/'handlers.c').read_text().replace('#include "types.h"', '')
        handlers = self.compile_text('open-required-handlers', header+original)
        flags = ('--type', 'RequiredLeft', '--type', 'RequiredRight')
        for i, order in enumerate(([main, handlers], [handlers, main])):
            output, report = self.freeze(order, 'open-required-'+str(i), extra=flags)
            self.assertIn(dict(name='required_pair', cell_count=6, coverage='concrete'), report['audit']['completeness_checks'])
            self.execute(output, 'open-required-'+str(i), '')
        for i, line in enumerate((original.splitlines()[2], original.splitlines()[3])):
            missing = self.compile_text('open-required-missing-'+str(i), header+original.replace(line, ''))
            self.freeze([main, missing], 'open-required-missing-result-'+str(i), expected=2, extra=flags)

    @classmethod
    def pointer_inputs(cls, stem, mode='runtime'):
        folder = cls.root/'test/ppc-open-nullptr'
        main = cls.compile_text(stem+'-main', '#define REPORT_INDICES\n#include "'+str(folder/'main.c')+'"\n', mode)
        return [main, *[cls.compile_file(folder/(unit+'.c'), stem+'-'+unit, mode) for unit in ('first', 'second')]]

    def test_source_open_nullptr_all_orders_modes_and_payloads(self):
        for mode in ('runtime', 'table', 'switch'):
            inputs = self.pointer_inputs('nullptr-'+mode, mode)
            for i, order in enumerate(itertools.permutations(inputs)):
                stem = 'nullptr-'+mode+'-'+str(i)
                output, report = self.freeze(order, stem, extra=('--type', 'Reference', '--type', 'RefMode'))
                self.assertEqual(['deref', 'pair_refs', 'ref_checked', 'ref_mode'], report['selected_families'])
                reference = next(r for r in report['audit']['closed_program_types'] if r['name'] == 'Reference')
                self.assertEqual(('nullptr', 6), (reference['form'], reference['extent']))
                values = {s['name']: s['index'] for s in reference['specializations']}
                expected = ' '.join(str(values[k]) for k in ('number', 'point', 'text', 'real', 'indirect'))+'\nopen nullptr registry OK\n'
                self.execute(output, stem, expected)
                baseline = self.out/(stem+'-baseline.ll')
                run(options.llvm_link, '-S', *order, '-o', baseline)
                self.execute(baseline, stem+'-baseline', expected)
                self.assertEqual([6, 12, 12, 36], sorted(row['cell_count'] for row in report['audit']['completeness_checks']))
                for fn in self.reader.functions(output.read_text()):
                    self.assertFalse(fn.startswith(('__ppc_ctor_101_', '__ppc_ctor_151_', '__ppc_ctor_201_',
                        '__ppc_ctor_301_', '__ppc_ctor_361_', '__ppc_dtor_151_', '__ppc_dtor_201_')))

    def test_source_open_nullptr_selection_layout_and_product(self):
        inputs = self.pointer_inputs('nullptr-selection')
        output, report = self.freeze(inputs, 'nullptr-runtime', extra=('--allow-empty',))
        self.assertFalse(report['optimization_applied'])
        self.assertFalse(report['audit']['closed_program_types'])
        self.freeze(inputs, 'nullptr-open-neighbor', expected=2, extra=('--type', 'Reference'))
        self.freeze(inputs, 'nullptr-large-product', expected=2,
                    extra=('--type', 'Reference', '--type', 'RefMode', '--max-cells', '16'))
        conflict = self.compile_text('nullptr-layout-conflict',
            'typedef struct Reference { long label; } nullptr { int *number; } Reference;\n')
        self.freeze([*inputs, conflict], 'nullptr-conflict', expected=2, extra=('--type', 'Reference', '--type', 'RefMode'))

    def test_source_open_nullptr_opaque_default_and_client(self):
        folder = self.root/'test/ppc-open-nullptr'
        inputs = [self.compile_file(folder/(unit+'.c'), 'nullptr-opaque-'+unit) for unit in ('main', 'first')]
        second = self.compile_text('nullptr-opaque-second', '#include "'+str(folder/'types.h')+'"\n'+
            (folder/'second.c').read_text().replace('#include "types.h"', '').replace(
            'int deref<Reference.real *value>(void) { return value->label+(int)(*value->real*10); }', ''))
        opaque = self.compile_text('nullptr-opaque-default', '''
struct Reference;
int deref<struct Reference *value>(void) { return 29; }
int pair_refs<struct Reference *left, struct Reference *right>(void) = 0;
int opaque_pair(struct Reference *left, struct Reference *right) { return pair_refs<left, right>(); }
''')
        for i, order in enumerate(([opaque, *inputs, second], [*inputs, second, opaque])):
            output, report = self.freeze(order, 'nullptr-opaque-'+str(i), extra=('--type', 'Reference', '--type', 'RefMode'))
            self.assertIn(dict(name='deref', cell_count=6, coverage='default'), report['audit']['completeness_checks'])
            self.execute(output, 'nullptr-opaque-'+str(i), 'open nullptr registry OK\n')

    def test_source_open_nullptr_empty_packed_and_aligned(self):
        source = self.compile_text('nullptr-layouts', '''
typedef struct EmptyRef {} nullptr {} EmptyRef;
typedef struct __attribute__((packed)) PackedRef { char label; } nullptr { int *value; } PackedRef;
typedef struct AlignedRef { _Alignas(32) char label; } nullptr { int *value; } AlignedRef;
int packed_ref<PackedRef *p>(void) = 0;
int packed_ref<PackedRef.void *p>(void) { return p->label; }
int packed_ref<PackedRef.value *p>(void) { return p->label+*p->value; }
int aligned_ref<AlignedRef *p>(void) = 0;
int aligned_ref<AlignedRef.void *p>(void) { return p->label; }
int aligned_ref<AlignedRef.value *p>(void) { return p->label+*p->value; }
int main(void) {
  int number = 11;
  PackedRef.value p = {3, &number};
  AlignedRef.value a = {7, &number};
  EmptyRef nil = nullptr;
  return packed_ref<&p>() != 14 || aligned_ref<&a>() != 18 || nil.void != nullptr ||
      get_spec_size(EmptyRef) != 1 || get_spec_var_index(get_spec_ptr(EmptyRef, 0)) != 0 ||
      sizeof(PackedRef) != sizeof(PackedRef.value) || _Alignof(AlignedRef) != 32;
}
''')
        output, report = self.freeze([source], 'nullptr-layouts-result',
            extra=('--type', 'EmptyRef', '--type', 'PackedRef', '--type', 'AlignedRef'))
        self.assertEqual([2, 1, 2], [r['extent'] for r in report['audit']['closed_program_types']])
        self.execute(output, 'nullptr-layouts-result', '')

    @classmethod
    def union_inputs(cls, stem, mode='runtime'):
        folder = cls.root/'test/ppc-open-union'
        main = cls.compile_text(stem+'-main', '#define REPORT_INDICES\n#include "'+str(folder/'main.c')+'"\n', mode)
        return [main, *[cls.compile_file(folder/(unit+'.c'), stem+'-'+unit, mode) for unit in ('first', 'second')]]

    @classmethod
    def drop_union_storage(cls, text):
        ids = {ident for ident, row in cls.reader.state.records(text, cls.reader) if row[1] == 'union-storage'}
        root = re.search(r'^!ppchibicc\.state = !\{([^\n]*)\}\n', text, re.M)
        kept = [ident for ident in re.findall(r'!(\d+)', root[1]) if ident not in ids]
        text = text[:root.start()]+'!ppchibicc.state = !{'+', '.join('!'+ident for ident in kept)+'}\n'+text[root.end():]
        return re.sub(r'^!(\d+) = [^\n]*\n', lambda m: '' if m[1] in ids else m[0], text, flags=re.M)

    def test_source_open_union_all_orders_modes_and_payloads(self):
        for mode in ('runtime', 'table', 'switch'):
            inputs = self.union_inputs('union-'+mode, mode)
            for i, order in enumerate(itertools.permutations(inputs)):
                stem = 'union-'+mode+'-'+str(i)
                output, report = self.freeze(order, stem, extra=('--type', 'Value', '--type', 'ValueMode'))
                self.assertEqual(['value_code', 'value_link', 'value_mode', 'value_pair', 'value_view'], report['selected_families'])
                union = next(r for r in report['audit']['closed_program_types'] if r['name'] == 'Value')
                self.assertEqual(('union', 6), (union['form'], union['extent']))
                self.assertEqual(dict(size=32, align=16, offset=16), union['storage'])
                values = {s['name']: s['index'] for s in union['specializations']}
                expected = ' '.join(str(values[k]) for k in ('number', 'point', 'text', 'real', 'numbers'))+'\nopen union registry OK\n'
                self.execute(output, stem, expected)
                baseline = self.out/(stem+'-baseline.ll')
                run(options.llvm_link, '-S', *order, '-o', baseline)
                self.execute(baseline, stem+'-baseline', expected)
                self.assertEqual([6, 12, 12, 24, 36], sorted(row['cell_count'] for row in report['audit']['completeness_checks']))
                for fn in self.reader.functions(output.read_text()):
                    self.assertFalse(fn.startswith(('__ppc_ctor_101_', '__ppc_ctor_151_', '__ppc_ctor_201_',
                        '__ppc_ctor_301_', '__ppc_ctor_361_', '__ppc_dtor_151_', '__ppc_dtor_201_')))

    def test_source_open_union_equivalent_storage_spellings(self):
        folder = self.root/'test/ppc-open-union'
        inputs = [self.compile_text('union-spelling-'+unit, '#define VALUE_STORAGE '+spelling+'\n#include "'+str(folder/(unit+'.c'))+'"\n')
                  for unit, spelling in (('main', 'sizeof(ValueStorage)'), ('first', 'sizeof(25)'), ('second', 'sizeof(32, 16)'))]
        output, report = self.freeze(inputs, 'union-spellings-result', extra=('--type', 'Value', '--type', 'ValueMode'))
        self.execute(output, 'union-spellings-result', 'open union registry OK\n')

    def test_source_open_union_equal_object_layout_does_not_hide_reserve_conflicts(self):
        cases = [('8, 8', '16, 8', 'char common', 'char common'),
                 ('16, 8', '16, 16', 'char common', 'char common'),
                 ('8, 8', '8, 8', 'char common', 'char common[9]')]
        for i, (first, second, field1, field2) in enumerate(cases):
            inputs = [self.compile_text('union-collision-'+str(i)+'-'+str(j),
                'typedef struct Reserve { _Alignas(32) '+field+'; } union sizeof('+storage+') { int number; } Reserve;\n'+
                ('int main(void){return 0;}\n' if j == 0 else ''))
                for j, (storage, field) in enumerate(((first, field1), (second, field2)))]
            rows = [row for path in inputs for _, row in self.reader.state.records(path.read_text(), self.reader)]
            types = [row for row in rows if row[1] == 'type']
            self.assertEqual(types[0][7:9], types[1][7:9])
            with self.assertRaisesRegex(ValueError, 'incompatible union storage descriptions'):
                self.reader.state.union_layout('Reserve', types, [row for row in rows if row[1] == 'union-storage'], True)
            self.freeze(inputs, 'union-collision-result-'+str(i), expected=2, extra=('--type', 'Reserve', '--allow-empty'))

    def test_source_open_union_requires_storage_metadata(self):
        inputs = self.union_inputs('union-metadata')
        original = inputs[2].read_text()
        inputs[2].write_text(self.drop_union_storage(original))
        self.freeze(inputs, 'union-missing-storage', expected=2, extra=('--type', 'Value', '--type', 'ValueMode'))
        ident = next(ident for ident, row in self.reader.state.records(original, self.reader) if row[1] == 'union-storage')
        match = re.search('^!'+ident+r' = [^\n]*\n', original, re.M)
        changed = match[0].replace('i1 true', 'i1 false')
        self.assertNotEqual(match[0], changed)
        inputs[2].write_text(original[:match.start()]+changed+original[match.end():])
        self.freeze(inputs, 'union-no-explicit-storage', expected=2, extra=('--type', 'Value', '--type', 'ValueMode'))
        inputs[2].write_text(original)
        self.freeze(inputs, 'union-open-neighbor', expected=2, extra=('--type', 'Value'))
        self.freeze(inputs, 'union-product-limit', expected=2, extra=('--type', 'Value', '--type', 'ValueMode', '--max-cells', '16'))

    def test_source_open_union_opaque_default(self):
        folder = self.root/'test/ppc-open-union'
        inputs = [self.compile_file(folder/(unit+'.c'), 'union-opaque-'+unit) for unit in ('main', 'first')]
        second = self.compile_text('union-opaque-second', '#include "'+str(folder/'types.h')+'"\n'+
            (folder/'second.c').read_text().replace('#include "types.h"', '').replace(
            'int value_code<Value.real *value>(void) { return value->label+(int)(value->real*10); }', ''))
        opaque = self.compile_text('union-opaque-default', '''
struct Value;
int value_code<struct Value *value>(void) { return 29; }
int value_pair<struct Value *left, struct Value *right>(void) = 0;
int opaque_value_pair(struct Value *left, struct Value *right) { return value_pair<left, right>(); }
''')
        for i, order in enumerate(([opaque, *inputs, second], [*inputs, second, opaque])):
            output, report = self.freeze(order, 'union-opaque-'+str(i), extra=('--type', 'Value', '--type', 'ValueMode'))
            self.assertIn(dict(name='value_code', cell_count=6, coverage='default'), report['audit']['completeness_checks'])
            self.execute(output, 'union-opaque-'+str(i), 'open union registry OK\n')

    def test_legacy_inferred_const_union_remains_supported(self):
        source = self.compile_text('union-legacy-const', '''
typedef struct AutoUnion {} union { int number; double real; } const AutoUnion;
int auto_union<AutoUnion *value>(void) { return 7; }
int main(void) { AutoUnion.number number = 3; return auto_union<&number>() != 7; }
''')
        source.write_text(self.drop_union_storage(source.read_text()))
        output, report = self.freeze([source], 'union-legacy-const-result', extra=('--type', 'AutoUnion'))
        self.execute(output, 'union-legacy-const-result', '')

    def test_unknown_native_dependency(self):
        extra = self.compile_text('external', 'int external_user_module(void);\n'
            'int invoke_external(void){return external_user_module();}\n')
        self.freeze(self.base+[extra], 'external-blocked', expected=2)
        weak = self.compile_text('weak-data', 'extern int native_state; int get_state(void){return native_state;}\n')
        weak.write_text(weak.read_text().replace('= external global', '= extern_weak global'))
        self.freeze(self.base+[weak], 'weak-data-blocked', expected=2)
        foreign = self.out/'native.o'
        foreign.write_bytes(b'not an LLVM translation unit')
        self.freeze(self.base+[foreign], 'native-blocked', expected=2)

    def test_all_type_selector_covers_every_supported_form(self):
        examples = [('ppc-open-static', 'open static registry OK\n'),
                    ('ppc-open-multimethod', 'open multimethod registry OK\n'),
                    ('ppc-open-nullptr', 'open nullptr registry OK\n'),
                    ('ppc-open-union', 'open union registry OK\n')]
        for folder, expected in examples:
            inputs = [self.compile_file(self.root/'test'/folder/(unit+'.c'), 'all-'+folder+'-'+unit)
                      for unit in ('main', 'first', 'second')]
            names = sorted({row[3] for path in inputs for _, row in self.reader.state.records(path.read_text(), self.reader)
                            if row[1] == 'type'})
            output, report = self.freeze(inputs, 'all-'+folder, extra=('--type=-all',))
            self.assertEqual(['-all'], report['closed_type_selectors'])
            self.assertEqual(names, report['closed_types'])
            self.assertTrue(set(names) <= set(report['audit']['static_types']))
            self.execute(output, 'all-'+folder, expected)
        # Fully source-const families use dispatch axes rather than registry
        # axes; the selector must resolve their catalog in the same way.
        output, report = self.freeze(self.base, 'all-source-const', extra=('--type=-all',))
        names = sorted({row[3] for path in self.base for _, row in self.reader.state.records(path.read_text(), self.reader)
                        if row[1] == 'type'})
        self.assertEqual(names, report['closed_types'])
        self.execute(output, 'all-source-const', 'closed registry OK\n')

    def test_all_type_selector_preserves_literal_all_and_combines_with_names(self):
        source = self.compile_text('type-named-all', '''
typedef struct all {} enum { one } all;
typedef struct Other {} case { void one; } Other;
int pick_all<all *value>(void) { return 1; }
int pick_other<Other *value>(void) { return 2; }
int main(void) { all.one a; Other.one b; return pick_all<&a>() != 1 || pick_other<&b>() != 2; }
''')
        output, report = self.freeze([source], 'literal-all-only', extra=('--type=all',))
        self.assertEqual(['all'], report['closed_types'])
        self.assertEqual(['pick_all'], report['selected_families'])
        self.execute(output, 'literal-all-only', '')
        for i, flags in enumerate((('--type=-all',), ('--type=-all', '--type=all', '--type=-all'))):
            output, report = self.freeze([source], 'literal-and-all-'+str(i), extra=flags)
            self.assertEqual(['Other', 'all'], report['closed_types'])
            self.assertEqual(['pick_all', 'pick_other'], report['selected_families'])
            self.execute(output, 'literal-and-all-'+str(i), '')
        self.freeze([source], 'all-with-unknown-name', expected=2, extra=('--type=-all', '--type=Unknown'))

    def test_all_type_selector_rejects_incomplete_and_legacy_catalogs(self):
        source = self.compile_text('all-opaque-only', '''
struct Missing;
int missing<struct Missing *value>(void) = 0;
int main(void) { return 0; }
''')
        self.freeze([source], 'all-opaque-fails', expected=2, extra=('--type=-all', '--allow-empty'))
        source = self.compile_text('all-legacy', '''
typedef struct Choice {} enum { one } Choice;
int choose<Choice *value>(void) { return 1; }
int main(void) { Choice.one value; return choose<&value>() != 1; }
''')
        original = source.read_text()
        for kind in ('state', 'registry'):
            root = re.search(r'^!ppchibicc\.'+kind+r' = !\{([^\n]*)\}\n', original, re.M)
            ids = set(re.findall(r'!(\d+)', root[1]))
            text = original[:root.start()]+original[root.end():]
            source.write_text(re.sub(r'^!(\d+) = [^\n]*\n', lambda m: '' if m[1] in ids else m[0], text, flags=re.M))
            self.freeze([source], 'all-no-'+kind, expected=2, extra=('--type=-all', '--allow-empty'))

    def test_all_type_selector_is_a_noop_for_plain_c(self):
        source = self.compile_text('all-plain-c', 'int main(void) { return 0; }\n')
        output, report = self.freeze([source], 'all-plain-c-result', extra=('--type=-all', '--allow-empty'))
        self.assertEqual([], report['closed_types'])
        self.assertEqual(['-all'], report['closed_type_selectors'])
        self.assertFalse(report['optimization_applied'])
        self.execute(output, 'all-plain-c-result', '')

    def test_table_writes_and_address_escapes(self):
        prefix = 'extern void **__ppc_registry_combine_table;\n'
        bodies = ['void touch(void){__ppc_registry_combine_table=0;}',
                  'void touch(void){__ppc_registry_combine_table[0]=0;}',
                  'void free(void*); void touch(void){free(__ppc_registry_combine_table);}',
                  'long touch(void){return (long)__ppc_registry_combine_table;}',
                  'void *alias=&__ppc_registry_combine_table;']
        for i, body in enumerate(bodies):
            extra = self.compile_text('escape-'+str(i), prefix+body+'\n')
            self.freeze(self.base+[extra], 'escape-blocked-'+str(i), expected=2)

    def test_runtime_metadata_and_priorities_are_checked(self):
        original = self.base[1].read_text()
        match = re.search(r'^!(\d+) = .* !"runtime".* !"allocate", ptr (@"[^"]+")', original, re.M)
        self.assertIsNotNone(match)
        ident, token = match.groups()
        root = re.search(r'^!ppchibicc.dispatch = !\{([^\n]*)\}', original, re.M)
        ids = [i for i in re.findall(r'!(\d+)', root[1]) if i != ident]
        variants = [original[:root.start()]+ '!ppchibicc.dispatch = !{'+', '.join('!'+i for i in ids)+'}'+original[root.end():],
                    original.replace('i32 301, ptr ', 'i32 302, ptr ', 1),
                    original+'\ndefine void @unexpected_startup_call() {\nentry:\n  call void '+token+'()\n  ret void\n}\n']
        header = 'define internal void '+token+'() {\n"entry":\n'
        self.assertIn(header, original)
        variants += [original.replace(header, header+'  store i32 1, ptr @audit_side_effect, align 4\n', 1)
                     +'\n@audit_side_effect = global i32 0, align 4\n',
                     original.replace(header, header+'  call i32 @puts(ptr null)\n', 1)
                     +'\ndeclare i32 @puts(ptr)\n']
        for i, text in enumerate(variants):
            altered = self.out/('altered-'+str(i)+'.ll')
            altered.write_text(text)
            run(options.llvm_as, altered, '-o', altered.with_suffix('.bc'))
            self.freeze([self.base[0], altered, self.base[2]], 'audit-blocked-'+str(i), expected=2)

    def test_outputs_are_preserved_on_failure(self):
        output = self.out/'preserved.ll'
        report = self.out/'preserved.json'
        output.write_text('preserved IR\n')
        report.write_text('preserved report\n')
        self.freeze(self.base[:2], 'preserved', expected=2, extra=('--family', 'registry_combine'))
        self.assertEqual('preserved IR\n', output.read_text())
        self.assertEqual('preserved report\n', report.read_text())
        self.freeze(self.base, 'preserved', expected=2, extra=('--report', self.out/'missing-directory'/'report.json'))
        self.assertEqual('preserved IR\n', output.read_text())

    def test_linked_optimized_and_legacy_inputs_are_not_frozen(self):
        for path in (self.baseline, self.out/'baseline.O2.ll'):
            self.freeze([path], 'not-raw', expected=2)
        ordinary = self.compile_text('legacy', 'int ordinary(void){return 1;}\n')
        ordinary.write_text(ordinary.read_text().replace('ppchibicc.dispatch.v2', 'ppchibicc.dispatch.v1'))
        run(sys.executable, self.root/'cmake/ppc-dispatch-report.py', ordinary)
        self.freeze(self.base+[ordinary], 'legacy-blocked', expected=2)

    def test_target_and_layout_must_match(self):
        original = self.base[1].read_text()
        for i, text in enumerate((original.replace('x86_64-pc-linux-gnu', 'aarch64-pc-linux-gnu'),
                                 original.replace('i64:64-f80:128', 'i64:32-f80:128'))):
            path = self.out/('wrong-target-'+str(i)+'.ll')
            path.write_text(text)
            self.freeze([self.base[0], path, self.base[2]], 'wrong-target-blocked-'+str(i), expected=2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source-dir', 'compiler', 'host-cc', 'llvm-as', 'llvm-opt', 'llvm-llc', 'llvm-link', 'result-dir'):
        parser.add_argument('--'+name, required=True, type=Path)
    options = parser.parse_args()
    result = unittest.main(argv=[sys.argv[0]], verbosity=2, exit=False).result
    if result.wasSuccessful():
        print('Static PPC dispatch passed; report: '+str(options.result_dir/'report.md'))
    sys.exit(0 if result.wasSuccessful() else 1)
