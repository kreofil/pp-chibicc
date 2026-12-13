#!/usr/bin/env python3
"""CLI/project/provenance regressions for the independent source analyzer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


def run(*command, cwd=None, expected=0, env=None):
    result = subprocess.run(list(map(str, command)), cwd=cwd, env=env,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if result.returncode != expected:
        raise AssertionError(str(command)+'\n'+result.stdout+result.stderr)
    return result


class SourceCloseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='ppc-const-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.tool = options.source_dir/'tools/ppc-const-old'
        self.output = self.root/'prepared'

    def source(self, name, text):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def analyze(self, *files, extra=(), expected=0, tool=None, cwd=None, compiler=True):
        command = [sys.executable, tool or self.tool, *files, '--out', self.output]
        if compiler:
            command += ['--compiler', options.compiler]
        return run(*command, *extra, expected=expected, cwd=cwd)

    def report(self):
        return json.loads((self.output/'report.json').read_text())

    def mapping(self):
        return json.loads((self.output/'source-map.json').read_text())

    def prepare_fixture(self):
        header = self.source('project/types.pph', '''#ifndef FIXTURE_TYPES
#define FIXTURE_TYPES
typedef struct Choice {} enum { one } Choice;
typedef struct Value {} case { default void origin; int integer; } Value;
int choose<Choice *c>(void) = 0;
int read_value<Value *v>(void) = 0;
int from_extra(void);
#endif
''')
        main = self.source('project/main.ppc', '''#include "types.pph"
int puts(const char *);
int main(void) {
  Choice.one c;
  Value.integer v = {7};
  Value.origin zero = {};
  if (choose<&c>() != 11 || read_value<&v>() != 7 || read_value<&zero>() != -1 ||
      from_extra() != 24 || get_spec_size(Choice) != 3 || get_spec_size(Value) != 3) return 1;
  puts("prepared fixture OK");
  return 0;
}
''')
        extra = self.source('project/extra.ppc', '''#include "types.pph"
Choice + { two };
Value + { double real; };
int choose<Choice *c>(void) { return 17; }
int choose<Choice.one *c>(void) { return 11; }
int choose<Choice.two *c>(void) { return 22; }
int read_value<Value *v>(void) { return -1; }
int read_value<Value.integer *v>(void) { return v->integer; }
int read_value<Value.real *v>(void) { return (int)v->real; }
int from_extra(void) {
  Choice.two c;
  Value.real v = {2.5};
  return choose<&c>() + read_value<&v>();
}
''')
        return [main, extra], header

    def compile_prepared(self, name='prepared-program', extra=(), env=None):
        project = json.loads((self.output/'prepared-project.json').read_text())
        exe = self.root/name
        units = project['units']
        # Each unit retains its own flags; compile objects separately.
        objects = []
        for i, unit in enumerate(units):
            obj = self.root/(name+'-'+str(i)+'.o')
            run(options.compiler, *unit['arguments'], *extra, '-c', unit['file'], '-o', obj,
                cwd=self.output, env=env)
            objects.append(obj)
        run(options.compiler, *extra, *objects, '-o', exe, env=env)
        return exe

    def prepare_named_fixture(self):
        example = options.source_dir/'examples/source-close/named-types'
        paths = {name: self.source('named/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_array_fixture(self):
        example = options.source_dir/'examples/source-close/fixed-arrays'
        paths = {name: self.source('arrays/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_recursive_fixture(self):
        example = options.source_dir/'examples/source-close/recursive-types'
        paths = {name: self.source('recursive/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_enum_fixture(self):
        example = options.source_dir/'examples/source-close/c-enums'
        paths = {name: self.source('c-enums/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_enum_array_fixture(self):
        example = options.source_dir/'examples/source-close/enum-arrays'
        paths = {name: self.source('enum-arrays/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_expression_fixture(self):
        example = options.source_dir/'examples/source-close/expression-arrays'
        paths = {name: self.source('expressions/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_conditional_fixture(self):
        example = options.source_dir/'examples/source-close/conditional-arrays'
        paths = {name: self.source('conditionals/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_cast_fixture(self):
        example = options.source_dir/'examples/source-close/integer-casts'
        paths = {name: self.source('casts/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_pointer_fixture(self):
        example = options.source_dir/'examples/source-close/nullptr'
        paths = {name: self.source('nullptr/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def prepare_union_fixture(self):
        example = options.source_dir/'examples/source-close/union-storage'
        paths = {name: self.source('union-storage/'+name, (example/name).read_text())
                 for name in ('main.ppc', 'extra.ppc', 'types.pph')}
        return [paths['main.ppc'], paths['extra.ppc']], paths['types.pph']

    def test_prepare_sized_union_sources_moves_and_build_systems(self):
        files, header = self.prepare_union_fixture()
        before = {p: p.read_bytes() for p in [*files, header]}
        original = self.root/'union-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('union const source closure OK: size=48 align=16\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        report = self.report()
        group = report['generalizations'][0]
        self.assertEqual('union', group['kind'])
        self.assertEqual(['void', 'rect', 'trian', 'number', 'empty'],
                         [item['name'] for item in group['proposed_indices']])
        definition = next(o for o in group['observations'] if not o['extension'])
        self.assertEqual(['sizeof', '(', '4', '*', 'sizeof', '(', 'long', ')', ',', '16', ')'], definition['storage'])
        generated = self.output/report['preparation']['type_headers']['Figure']
        self.assertIn(' union {', generated.read_text())
        self.assertNotIn('sizeof', generated.read_text())
        self.assertEqual(['Figure'], report['preparation']['normalized_unions'])
        self.assertIn('} const;', generated.read_text())
        self.assertIn('Triangle trian;', generated.read_text())
        self.assertEqual({'definition', 'extension'}, {m['kind'] for m in self.mapping()['preparation']['moves']})
        for item in report['preparation']['files']:
            if item['original'] == str(files[1]):
                self.assertIn('//| FigureAlias +', (self.output/item['prepared_file']).read_text())
        self.assertEqual('union const source closure OK: size=24 align=8\n', run(self.compile_prepared()).stdout)
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        other = self.root/'union-reanalysis'
        run(sys.executable, self.tool, '--project', self.output/'prepared-project.json', '--out', other)
        self.assertEqual(1, json.loads((other/'report.json').read_text())['summary']['already-closed'])
        (self.root/'union-storage').rename(self.root/'union-storage-hidden')
        self.assertEqual('union const source closure OK: size=24 align=8\n', run(self.compile_prepared('union-isolated')).stdout)
        self.analyze(extra=['--project', options.source_dir/'examples/source-close/union-storage/project.json', '--prepare'])
        build = self.root/'union-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('union const source closure OK: size=24 align=8\n', run(build/'source-close-union-storage-example').stdout)
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        self.assertEqual('union const source closure OK: size=24 align=8\n', run((self.output/program).resolve()).stdout)

    def test_sized_union_storage_forms_and_existing_closed_unions(self):
        for storage in ['sizeof(Storage)', 'sizeof(32)', 'sizeof(32, 8)',
                        'sizeof(sizeof(Storage), _Alignof(Storage))', 'sizeof(CAPACITY, _Alignof(Storage))']:
            with self.subTest(storage=storage):
                source = self.source('union-storage-forms.ppc', '''typedef struct Storage { long words[4]; } Storage;
enum { CAPACITY=sizeof(Storage) };
typedef struct Meta { int marker; } Meta;
typedef struct Value { Meta info; } union '''+storage+''' { long number; } Value;
Value + { double real; long items[3]; void empty; };
struct Unchanged {} union { char byte; long wide; } const;
struct Presized {} union sizeof(Storage) {} const;
int printf(const char *, ...);
int main(void) {
 Value.number number={{7},11}; Value.real real={{3},2.5}; Value values[2]={number};
 values[1]=real;
 if (values[0].info.marker!=7 || values[1].info.marker!=3 ||
     sizeof(Value)!=sizeof(Value.items) || get_spec_size(Value)!=5) return 1;
 printf("%lu %lu %lu %lu\\n", sizeof(Value), _Alignof(Value), sizeof(struct Presized), _Alignof(struct Presized)); return 0;
}
''')
                original = self.root/'union-storage-original'
                run(options.compiler, source, '-o', original)
                self.assertIn(run(original).stdout, ['40 8 40 8\n', '48 16 40 8\n'])
                self.analyze(source, extra=['--prepare'])
                self.assertEqual({'candidate': 1, 'already-closed': 2, 'blocked': 0}, self.report()['summary'])
                group = next(g for g in self.report()['generalizations'] if g['name'] == 'Value')
                self.assertIn('typedef Meta', group['type_dependencies']['roots'])
                self.assertEqual(['Value', 'Presized'], self.report()['preparation']['closed_types'])
                self.assertEqual(['Value', 'Presized'], self.report()['preparation']['normalized_unions'])
                copied = self.output/self.report()['preparation']['units'][0]['file']
                self.assertIn('struct Unchanged {} union { char byte; long wide; } const;', copied.read_text())
                self.assertEqual('32 8 4 4\n', run(self.compile_prepared()).stdout)

    def test_union_storage_variants_and_unsized_closure_preserve_output(self):
        good = self.source('union-good.ppc', 'struct Good {} union sizeof(32,8) { long item; };\n')
        self.analyze(good, extra=['--prepare'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        unsized = self.source('union-unsized.ppc', 'struct Open {} union { int item; };\n')
        result = self.analyze(unsized, extra=['--prepare'], expected=2)
        self.assertIn('unsized closure is deferred', result.stderr)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        self.source('union-views.pph', '''typedef struct Storage { long words[4]; } Storage;
#if TYPE_STORAGE
struct Variant {} union sizeof(Storage) { long item; };
#else
struct Variant {} union sizeof(32,8) { long item; };
#endif
''')
        self.source('left.ppc', '#include "union-views.pph"\nint main(void){return 0;}\n')
        self.source('right.ppc', '#include "union-views.pph"\n')
        project = self.source('union-views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='left.ppc', arguments=['-DTYPE_STORAGE=1']), dict(file='right.ppc', arguments=['-DTYPE_STORAGE=0'])])))
        self.analyze(extra=['--project', project, '--prepare'])
        group = self.report()['generalizations'][0]
        generated = self.output/self.report()['preparation']['type_headers']['Variant']
        self.assertNotIn('sizeof', generated.read_text())
        self.assertEqual(2, len({tuple(o['storage']) for o in group['observations']}))
        run(self.compile_prepared())

    def test_legacy_output_marker_migration_and_protection(self):
        source = self.source('legacy.ppc', 'struct Legacy {} enum { one };\n')
        self.analyze(source, extra=['--prepare'])
        marker = self.output/'.ppc-const.json'
        legacy = self.output/'.ppc-close-src.json'
        marker.rename(legacy)
        copied = self.output/self.report()['preparation']['units'][0]['file']
        intact = copied.read_bytes()
        copied.write_bytes(intact+b'// user edit\n')
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        result = self.analyze(source, extra=['--prepare'], expected=2)
        self.assertIn('output was edited', result.stderr)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        copied.write_bytes(intact)
        self.analyze(source, extra=['--prepare'])
        self.assertTrue(marker.is_file())
        self.assertFalse(legacy.exists())

    def test_prepare_nullptr_sources_moves_and_build_systems(self):
        files, header = self.prepare_pointer_fixture()
        before = {p: p.read_bytes() for p in [*files, header]}
        original = self.root/'pointer-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('nullptr source closure OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        report = self.report()
        group = report['generalizations'][0]
        self.assertEqual('nullptr', group['kind'])
        self.assertEqual(['void', 'rect', 'box', 'trian', 'number', 'raw'],
                         [item['name'] for item in group['proposed_indices']])
        generated = self.output/report['preparation']['type_headers']['Figure']
        self.assertIn(' nullptr {', generated.read_text())
        self.assertIn('} const;', generated.read_text())
        self.assertIn('Triangle * trian;', generated.read_text())
        nodes = {n['name'] for n in group['type_dependencies']['nodes']}
        self.assertTrue({'typedef Rectangle', 'typedef Triangle'} <= nodes)
        for item in report['preparation']['files']:
            copied = self.output/item['prepared_file']
            if item['original'] == str(header):
                self.assertIn('//| typedef struct Figure', copied.read_text())
            if item['original'] == str(files[1]):
                self.assertIn('//| FigureAlias +', copied.read_text())
        self.assertEqual({'definition', 'extension'}, {m['kind'] for m in self.mapping()['preparation']['moves']})
        self.assertEqual('nullptr source closure OK\n', run(self.compile_prepared()).stdout)
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        other = self.root/'pointer-reanalysis'
        run(sys.executable, self.tool, '--project', self.output/'prepared-project.json', '--out', other)
        self.assertEqual(1, json.loads((other/'report.json').read_text())['summary']['already-closed'])
        (self.root/'nullptr').rename(self.root/'nullptr-hidden')
        self.assertEqual('nullptr source closure OK\n', run(self.compile_prepared('pointer-isolated')).stdout)
        self.analyze(extra=['--project', options.source_dir/'examples/source-close/nullptr/project.json', '--prepare'])
        build = self.root/'pointer-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('nullptr source closure OK\n', run(build/'source-close-nullptr-example').stdout)
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        self.assertEqual('nullptr source closure OK\n', run((self.output/program).resolve()).stdout)

    def test_prepare_nullptr_empty_common_fields_and_mixed_forms(self):
        source = self.source('pointer-mixed.ppc', '''typedef struct Meta { int value; } Meta;
typedef struct Handle { Meta info; } nullptr {} Handle;
typedef Handle Alias;
Alias + { const int *number, *other; int **indirect; void *raw; };
struct Empty {} nullptr {};
struct Closed {} nullptr {} const;
struct Choice {} enum { one };
struct Data {} case { void tag; };
int main(void) {
 int number=7; Handle.number h={{2}, &number}; Handle array[2]={h};
 Handle.void zero={{3}, nullptr}; array[1]=zero;
 struct Empty empty=nullptr;
 return *(int *)array[0].void!=7 || array[1].void!=nullptr || empty.void!=nullptr ||
   sizeof(Handle)!=sizeof(Handle.raw) || get_spec_size(Handle)!=5;
}
''')
        original = self.root/'pointer-mixed-original'
        run(options.compiler, source, '-o', original)
        run(original)
        self.analyze(source, extra=['--prepare'])
        self.assertEqual({'candidate': 4, 'already-closed': 1, 'blocked': 0}, self.report()['summary'])
        group = next(g for g in self.report()['generalizations'] if g['name'] == 'Handle')
        self.assertIn('typedef Meta', group['type_dependencies']['roots'])
        run(self.compile_prepared())
        copied = self.output/self.report()['preparation']['units'][0]['file']
        probe = self.source('pointer-constant-probe.c', copied.read_text()+'''
static void closed_pointer_constants(void) {
 switch(0) {case 0: case (get_spec_size(Handle)==5):;}
 switch(0) {case 0: case (get_subtype_index(Handle.raw)==4):;}
 switch(0) {case 0: case (get_spec_size(struct Empty)==1):;}
}
''')
        run(options.compiler, '-I'+str(self.output), '-S', probe, '-o', self.root/'pointer-constant-probe.s')

    def test_nullptr_extension_type_must_be_visible_before_closure(self):
        self.source('pointer-early.pph', 'struct Handle {} nullptr { int *number; };\n')
        main = self.source('pointer-main.ppc', '#include "pointer-early.pph"\nint main(void){return 0;}\n')
        extra = self.source('pointer-extra.ppc', '#include "pointer-early.pph"\n'
            'typedef struct Later { int value; } Later;\nstruct Handle + { Later *later; };\n')
        run(options.compiler, main, extra, '-o', self.root/'pointer-late-original')
        self.analyze(main, extra)
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('closure definition', str(group['reasons']))
        self.assertIn('typedef Later', str(group['reasons']))
        self.analyze(main, extra, extra=['--prepare'], expected=2)

    def test_integer_casts_values_promotions_and_precedence(self):
        cases = [
            ('(unsigned char)257+1', 2), ('(signed char)255+3', 2), ('(char)255+3', 2),
            ('(short)65535+3', 2), ('(unsigned short)65535+1', 65536),
            ('(unsigned short int)65537+1', 2), ('(signed short int)65535+3', 2),
            ('(int)0xffffffffU+4', 3), ('(signed int)0xffffffffU+4', 3),
            ('(unsigned int)-1>>30', 3), ('(unsigned)-1>>30', 3), ('(signed)-1+4', 3),
            ('(long)(int)0xffffffffU+4', 3), ('(unsigned long)(int)-1>>62', 3),
            ('(long long)-1+4', 3), ('(long long unsigned int)-1>>62', 3),
            ('(int long signed)-1+4', 3), ('(int signed long long)-1+4', 3),
            ('(const volatile unsigned char)257+1', 2),
            ('(unsigned const short volatile int)65537+1', 2),
            ('(int)((long)2147483647+1-2147483645)', 3),
            ('(unsigned)((long)1<<40)', 0),
            ('-(unsigned char)1+4', 3), ('~(unsigned char)255+260', 4),
            ('(unsigned char)1<<8', 256), ('(unsigned char)255+1==256', 1),
            ('(unsigned char)255<(signed char)-1', 0),
            ('((unsigned)(unsigned short)65535<<16)>>30', 3),
            ('(unsigned char)((unsigned)65535*(unsigned)65535)', 1),
            ('(unsigned char)(COUNT+256)', 3), ('(unsigned char)COUNT+256-255', 4),
            ('((unsigned char)0 ? 1/0 : (unsigned short)3)', 3),
            ('(1 ? (signed char)-1 : (unsigned char)3)+4', 3),
            ('(1 ? (short)-1 : 0U)>>30', 3),
            ('(bool)256', 1), ('(_Bool)0', 0), ('(_Bool)-256', 1),
            ('(bool)(1ULL<<63)', 1), ('~(bool)0+4', 3), ('-(bool)2+4', 3),
            ('(_Bool)2<<2', 4), ('(unsigned char)(bool)256+1', 2),
            ('true+true+false', 2), ('~false+4', 3), ('true ? COUNT : 1/0', 3),
        ]
        fields = ''.join(' int f'+str(i)+'[('+expr+')+1];\n' for i, (expr, _) in enumerate(cases))
        source = self.source('cast-values.ppc', 'enum { COUNT=3 };\nstruct Data {} case {\n'+fields+'};\n')
        self.analyze(source, extra=['--prepare'])
        observed = self.report()['generalizations'][0]['observations'][0]['members']
        self.assertEqual([[value+1] for _, value in cases], [f['array_bounds'] for f in observed])

    def test_integer_casts_enum_values_and_dependencies(self):
        source = self.source('cast-enum.ppc', '''enum { RAW=259, COUNT=(unsigned char)RAW,
 NEG=(signed char)255, WIDTH=(unsigned short)(COUNT+1), FLAG=(bool)RAW };
typedef int Row[(unsigned)WIDTH];
struct Data { char label[(bool)RAW+2]; } case { Row row; int values[(short)COUNT]; };
int main(void){struct Data.row x; x.row[3]=7; return sizeof(x.row)!=16 || sizeof(x.label)!=3 || NEG!=-1 || FLAG!=1 || x.row[3]!=7;}
''')
        self.analyze(source, extra=['--prepare'])
        nodes = {n['name']: n for n in self.report()['generalizations'][0]['type_dependencies']['nodes']}
        self.assertEqual(3, nodes['enumerator COUNT']['value'])
        self.assertEqual(4, nodes['enumerator WIDTH']['value'])
        self.assertEqual(['enumerator RAW'], nodes['enumerator COUNT']['requires'])
        self.assertEqual(['enumerator COUNT'], nodes['enumerator WIDTH']['requires'])
        self.assertEqual(['enumerator WIDTH'], nodes['typedef Row']['requires'])
        run(self.compile_prepared())

    def test_integer_casts_reject_bad_arithmetic_and_preserve_output(self):
        good = self.source('cast-good.ppc', 'struct Data {} case { int values[(unsigned char)259]; };\n')
        self.analyze(good, extra=['--prepare'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        for expr, reason in [
            ('(long)(2147483647+1)', 'signed integer overflow'),
            ('(unsigned short)65535*(unsigned short)65535', 'signed integer overflow'),
            ('(unsigned short)65535<<16', 'signed integer overflow'),
            ('(unsigned char)1<<32', 'shift count'), ('(bool)1<<-1', 'shift count'),
            ('(int)(1/0)', 'division by zero'), ('(bool)(1/0)', 'division by zero'),
            ('(unsigned char)256', 'positive int range'), ('(signed char)128', 'positive int range'),
            ('(unsigned)-1', 'positive int range'),
        ]:
            with self.subTest(expression=expr):
                source = self.source('cast-bad.ppc', 'struct Data {} case { int values['+expr+']; };\n')
                result = self.analyze(source, extra=['--prepare'], expected=2)
                self.assertIn(reason, result.stderr)
                self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_integer_casts_reject_unsupported_and_invalid_types(self):
        for expr in ['(Byte)3', '(enum Code)3', '(struct Record)3', '(void)3', '(float)3',
                     '(double)3', '(int*)3', '(int[2])3', '(int(*)(void))3', '(_Atomic int)3',
                     '(restrict int)3', '(unsigned unsigned)3', '(signed unsigned int)3',
                     '(int int)3', '(short long)3', '(long long long)3', '(short short)3',
                     '(char int)3', '(unsigned bool)3', '(bool _Bool)3', '(const)3',
                     '(int)', '(int)()', '(unsigned int 3)', '1 ? 3 : (float)2']:
            with self.subTest(expression=expr):
                source = self.source('cast-unsupported.ppc', 'typedef unsigned char Byte; enum Code { ONE=1 };\n'
                    'struct Record { int n; };\nstruct Data {} case { int values['+expr+']; };\n')
                self.analyze(source)
                self.assertEqual('blocked', self.report()['generalizations'][0]['status'])
                result = self.analyze(source, extra=['--prepare'], expected=2)
                self.assertNotIn('Traceback', result.stderr)

    def test_integer_casts_truncated_bounds_still_check_dependencies(self):
        for declaration in [
            'struct Data {} case { int values[(unsigned char)RAW+1]; };',
            'enum { COUNT=(unsigned char)RAW }; typedef int Row[COUNT+1]; struct Data {} case { Row row; };',
        ]:
            with self.subTest(declaration=declaration):
                self.source('cast-views.pph', 'enum { RAW=SIZE };\n'+declaration+'\n')
                self.source('left.ppc', '#include "cast-views.pph"\n')
                self.source('right.ppc', '#include "cast-views.pph"\n')
                project = self.source('cast-views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
                    dict(file='left.ppc', arguments=['-DSIZE=257']), dict(file='right.ppc', arguments=['-DSIZE=513'])])))
                self.analyze(extra=['--project', project])
                group = self.report()['generalizations'][0]
                self.assertEqual('blocked', group['status'])
                self.assertIn('differs between views: enumerator RAW', str(group['reasons']))
                self.analyze(extra=['--project', project, '--prepare'], expected=2)

    def test_integer_casts_macro_context_and_dead_arm(self):
        source = self.source('cast-macro.ppc', '''enum { COUNT=2, UNUSED=4 };
#define WIDTH ((unsigned short)COUNT+1)
typedef int Row[WIDTH];
struct Data { char label[(bool)COUNT+2]; } case { Row row; int safe[1 ? 3 : (short)(UNUSED/0)]; };
#define UNUSED 9
int main(void){struct Data.row x; x.row[2]=7; return sizeof(x.row)!=12 || sizeof(x.label)!=3 || UNUSED!=9 || x.row[2]!=7;}
''')
        self.analyze(source, extra=['--prepare'])
        group = self.report()['generalizations'][0]
        nodes = {n['name']: n for n in group['type_dependencies']['nodes']}
        self.assertEqual(4, nodes['enumerator UNUSED']['value'])
        self.assertEqual(['enumerator COUNT'], nodes['typedef Row']['requires'])
        run(self.compile_prepared())

    def test_integer_casts_nesting_limit(self):
        source = self.source('cast-deep.ppc', 'struct Data {} case { int values['+'(int)'*140+'3]; };\n')
        result = self.analyze(source, extra=['--prepare'], expected=2)
        self.assertIn('nesting exceeds', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_prepare_integer_cast_example_and_build_systems(self):
        files, header = self.prepare_cast_fixture()
        before = {p: p.read_bytes() for p in [*files, header]}
        original = self.root/'cast-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('integer casts OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        self.assertEqual('integer casts OK\n', run(self.compile_prepared()).stdout)
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        (self.root/'casts').rename(self.root/'casts-hidden')
        self.assertEqual('integer casts OK\n', run(self.compile_prepared('cast-isolated')).stdout)
        self.analyze(extra=['--project', options.source_dir/'examples/source-close/integer-casts/project.json', '--prepare'])
        build = self.root/'cast-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('integer casts OK\n', run(build/'source-close-cast-example').stdout)
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        self.assertEqual('integer casts OK\n', run((self.output/program).resolve()).stdout)

    def test_conditional_integer_precedence_types_and_unevaluated_arms(self):
        cases = [
            ('COUNT>1 ? COUNT : 1', 3), ('0 ? 2 : 4', 4),
            ('1 ? 2 : 0 ? 3 : 4', 2), ('0 ? 2 : 0 ? 3 : 4', 4),
            ('1 ? 0 ? 3 : 4 : 5', 4), ('1 || 0 ? 2 : 3', 2),
            ('0 && 1 ? 3 : 4', 4), ('1 ? 2 : 3+4', 2), ('(1 ? 2 : 3)+4', 6),
            ('(1 ? -1 : 0U)>>30', 3), ('(1 ? -1L : 0U)+4', 3),
            ('(1 ? -1L : 0ULL)>>62', 3), ('(1 ? 1 : (1UL<<40))<<33>>33', 1),
            ('(1 ? -1 : 0U)<1', 0), ('0 ? -1 : 3U', 3),
            ('0 ? 1/0 : 3', 3), ('1 ? 3 : 1/0', 3),
            ('1 ? 3 : (2147483647+1)', 3), ('0 ? (1<<-1) : 3', 3),
            ('1 ? 3 : (1/0 ? 2 : 4)', 3),
            ('1 || (1/0 ? 2 : 3)', 1), ('(0 && (1/0 ? 2 : 3))+1', 1),
        ]
        fields = ''.join(' int f'+str(i)+'[('+expr+')+1];\n' for i, (expr, _) in enumerate(cases))
        source = self.source('conditional-values.ppc', 'enum { COUNT=3 };\nstruct Data {} case {\n'+fields+'};\n')
        self.analyze(source, extra=['--prepare'])
        fields = self.report()['generalizations'][0]['observations'][0]['members']
        self.assertEqual([[value+1] for _, value in cases], [f['array_bounds'] for f in fields])

    def test_conditional_enum_and_array_dependency_graph(self):
        source = self.source('conditional-enum.ppc', '''enum { SELECT=1, A=3, B=4,
 COUNT=SELECT ? A : B, WIDTH=0 ? 1/0 : COUNT+1 };
typedef int Row[SELECT ? WIDTH : B];
struct Data { char label[SELECT ? A : B]; } case { Row row; };
int main(void){struct Data.row x; x.row[3]=7; return sizeof(x.row)!=16 || sizeof(x.label)!=3 || x.row[3]!=7;}
''')
        self.analyze(source, extra=['--prepare'])
        nodes = {n['name']: n for n in self.report()['generalizations'][0]['type_dependencies']['nodes']}
        self.assertEqual(['enumerator A', 'enumerator B', 'enumerator SELECT'], nodes['enumerator COUNT']['requires'])
        self.assertEqual(['enumerator COUNT'], nodes['enumerator WIDTH']['requires'])
        self.assertEqual(3, nodes['enumerator COUNT']['value'])
        self.assertEqual(4, nodes['enumerator WIDTH']['value'])
        self.assertEqual(['enumerator B', 'enumerator SELECT', 'enumerator WIDTH'], nodes['typedef Row']['requires'])
        run(self.compile_prepared())

    def test_conditional_bad_selected_arms_and_types_preserve_output(self):
        source = self.source('conditional-good.ppc', 'struct Data {} case { int values[1 ? 3 : 4]; };\n')
        self.analyze(source, extra=['--prepare'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        for expr, reason in [
            ('1 ? 1/0 : 3', 'division by zero'), ('0 ? 3 : 4%0', 'division by zero'),
            ('1 ? 2147483647+1 : 3', 'signed integer overflow'),
            ('0 ? 3 : 1<<32', 'shift count'), ('(1/0) ? 3 : 4', 'division by zero'),
            ('1 ? -1 : 0U', 'positive int range'),
            ('1 ? 3 : UNKNOWN', 'earlier supported enumerator'),
            ('1 ? 3 : sizeof(int)', 'earlier supported enumerator'),
        ]:
            with self.subTest(expression=expr):
                bad = self.source('conditional-bad.ppc', 'struct Data {} case { int values['+expr+']; };\n')
                result = self.analyze(bad, extra=['--prepare'], expected=2)
                self.assertIn(reason, result.stderr)
                self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_conditional_unused_arm_mismatch_is_still_a_dependency(self):
        for declaration in [
            'struct Data {} case { int values[1 ? 3 : UNUSED]; };',
            'enum { COUNT=1 ? 3 : UNUSED }; typedef int Row[COUNT]; struct Data {} case { Row row; };',
        ]:
            with self.subTest(declaration=declaration):
                self.source('conditional-views.pph', 'enum { UNUSED=SIZE };\n'+declaration+'\n')
                self.source('left.ppc', '#include "conditional-views.pph"\n')
                self.source('right.ppc', '#include "conditional-views.pph"\n')
                project = self.source('conditional-views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
                    dict(file='left.ppc', arguments=['-DSIZE=2']), dict(file='right.ppc', arguments=['-DSIZE=4'])])))
                self.analyze(extra=['--project', project])
                group = self.report()['generalizations'][0]
                self.assertEqual('blocked', group['status'])
                self.assertIn('differs between views: enumerator UNUSED', str(group['reasons']))
                self.analyze(extra=['--project', project, '--prepare'], expected=2)

    def test_conditional_late_constant_in_unused_arm(self):
        self.source('conditional-early.pph', 'struct Data {} case { int value; };\n')
        main = self.source('early.ppc', '#include "conditional-early.pph"\nint main(void){return 0;}\n')
        extra = self.source('late.ppc', '#include "conditional-early.pph"\nenum { UNUSED=3 };\n'
            'struct Data + { int values[1 ? 3 : UNUSED]; };\n')
        run(options.compiler, main, extra, '-o', self.root/'conditional-late-original')
        result = self.analyze(main, extra, extra=['--prepare'], expected=2)
        self.assertIn('closure definition', result.stderr)
        self.assertIn('enumerator UNUSED', result.stderr)

    def test_conditional_macro_context(self):
        source = self.source('conditional-macro.ppc', '''enum { SELECT=1, A=3, B=4 };
#define WIDTH (SELECT ? A : B)
typedef int Row[WIDTH];
struct Data {} case { Row row; };
#define B 9
int main(void){struct Data.row x; x.row[2]=7; return sizeof(x.row)!=12 || B!=9 || x.row[2]!=7;}
''')
        self.analyze(source, extra=['--prepare'])
        nodes = {n['name']: n for n in self.report()['generalizations'][0]['type_dependencies']['nodes']}
        self.assertEqual(['enumerator A', 'enumerator B', 'enumerator SELECT'], nodes['typedef Row']['requires'])
        run(self.compile_prepared())

    def test_conditional_rejects_malformed_expressions_and_deep_nesting(self):
        for expr in ['1 ? : 3', '1 ? 2', '1 ? 2 :', '1 : 3', '? 2 : 3',
                     '1 ? 2 : 3 : 4', '1 ? (2,3) : 4', '1 ? 2 ? 3 : 4', '1 ? f() : 3']:
            with self.subTest(expression=expr):
                source = self.source('conditional-malformed.ppc', 'struct Data {} case { int values['+expr+']; };\n')
                result = self.analyze(source, extra=['--prepare'], expected=2)
                self.assertNotIn('Traceback', result.stderr)
        source = self.source('conditional-deep.ppc', 'struct Data {} case { int values['+'0 ? 2 : '*140+'3]; };\n')
        result = self.analyze(source, extra=['--prepare'], expected=2)
        self.assertIn('nesting exceeds', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_prepare_conditional_example_and_build_systems(self):
        files, header = self.prepare_conditional_fixture()
        before = {p: p.read_bytes() for p in [*files, header]}
        original = self.root/'conditional-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('conditional expressions OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        self.assertEqual('conditional expressions OK\n', run(self.compile_prepared()).stdout)
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        (self.root/'conditionals').rename(self.root/'conditionals-hidden')
        self.assertEqual('conditional expressions OK\n', run(self.compile_prepared('conditional-isolated')).stdout)
        self.analyze(extra=['--project', options.source_dir/'examples/source-close/conditional-arrays/project.json', '--prepare'])
        build = self.root/'conditional-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('conditional expressions OK\n', run(build/'source-close-conditional-example').stdout)
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        self.assertEqual('conditional expressions OK\n', run((self.output/program).resolve()).stdout)

    def test_integer_expression_c_arithmetic_and_precedence(self):
        cases = [
            ('COUNT+1', 4), ('2+3*4', 14), ('(2+3)*4', 20),
            ('COUNT*2+1', 7), ('-5/2+4', 2), ('-5%2+4', 3), ('5%-2+2', 3),
            ('1<<COUNT+1', 16), ('32>>1+2', 4), ('1|2&4', 1), ('7^3&1', 6),
            ('~0U>>30', 3), ('(1U<<31)>>30', 2), ('(0U-1)>>30', 3),
            ('(0xffffffff+2U)', 1), ('(0xffffffffffffffffULL+3)', 2),
            ('(1L<<40)>>38', 4), ('((1UL<<63)>>62)', 2),
            ('-1L+0xffffffffU-4294967291L', 3), ('(-8>>2)+5', 3),
            ('0xffffffffU>1', 1), ('-1<1U', 0), ('-1L<1U', 1),
            ('+ - -COUNT', 3), ('!0+!!COUNT', 2), ('~(-4)', 3),
            ('(COUNT==3)&&(COUNT!=2)', 1), ('2>1==1', 1),
            ('1 || 1/0', 1), ('(0 && (1<<-1))+1', 1),
        ]
        # Zero comparison results are shifted into the positive array range.
        fields = ''.join(' int f'+str(i)+'[('+expr+')+1];\n' for i, (expr, _) in enumerate(cases))
        source = self.source('expression-arithmetic.ppc', 'enum { COUNT=3 };\nstruct Data {} case {\n'+fields+'};\n')
        self.analyze(source, extra=['--prepare'])
        observed = self.report()['generalizations'][0]['observations'][0]['members']
        self.assertEqual([[value+1] for _, value in cases], [f['array_bounds'] for f in observed])
        # Each field checks both its positive byte size and its element count.
        self.assertEqual(2*len(cases), len(self.report()['preparation']['units'][0]['array_bound_checks']))

    def test_integer_expression_enum_initializers_and_dependencies(self):
        source = self.source('expression-enums.ppc', '''enum { BASE=2, COUNT=BASE+1,
 MASK=(1U<<COUNT)-1, WIDTH=(MASK&3)+1, NEG=-5/2, REST=-5%2 };
typedef int Row[WIDTH+COUNT];
struct Data { char label[COUNT+1]; } case { Row row; int values[(BASE+1)*2]; };
int main(void){struct Data.row x; x.row[6]=7; return sizeof(x.row)!=28 || x.row[6]!=7 || NEG!=-2 || REST!=-1;}
''')
        self.analyze(source, extra=['--prepare'])
        nodes = {n['name']: n for n in self.report()['generalizations'][0]['type_dependencies']['nodes']}
        self.assertEqual(['enumerator BASE'], nodes['enumerator COUNT']['requires'])
        self.assertEqual(['enumerator COUNT'], nodes['enumerator MASK']['requires'])
        self.assertEqual(['enumerator COUNT', 'enumerator WIDTH'], nodes['typedef Row']['requires'])
        self.assertEqual(7, nodes['enumerator MASK']['value'])
        run(self.compile_prepared())

    def test_integer_expression_invalid_arithmetic_preserves_output(self):
        good = self.source('expression-good.ppc', 'struct Data {} case { int values[2+1]; };\n')
        self.analyze(good, extra=['--prepare'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        cases = [
            ('1/0', 'division by zero'), ('4%0', 'division by zero'),
            ('2147483647+1', 'signed integer overflow'), ('-(-2147483647-1)', 'signed integer overflow'),
            ('50000*50000', 'signed integer overflow'), ('(-2147483647-1)/-1', 'overflow in division'),
            ('(-2147483647-1)%-1', 'overflow in division'),
            ('1<<-1', 'shift count'), ('1>>32', 'shift count'), ('1UL<<64', 'shift count'),
            ('1<<31', 'signed integer overflow'), ('-1<<1', 'negative signed integer'),
            ('9223372036854775807L+1', 'signed integer overflow'),
            ('18446744073709551616ULL', 'exceeds'), ('9223372036854775808', 'exceeds'),
        ]
        for expr, reason in cases:
            with self.subTest(expression=expr):
                source = self.source('expression-bad.ppc', 'struct Data {} case { int values['+expr+']; };\n')
                result = self.analyze(source, extra=['--prepare'], expected=2)
                self.assertIn(reason, result.stderr)
                self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_integer_expression_rejects_unsupported_syntax_and_names(self):
        for expr in ['sizeof(int)', '(Width)3', 'f()', 'COUNT+1', '1 ? : 3', '(1,3)',
                     '1.5+2', "'a'+1", '1++', '2**3', '1+', '()', '((2)', '1=2']:
            with self.subTest(expression=expr):
                source = self.source('expression-unsupported.ppc', 'int COUNT;\nstruct Data {} case { int values['+expr+']; };\n')
                self.analyze(source, extra=['--prepare'], expected=2)

    def test_integer_expression_short_circuit_keeps_all_dependencies(self):
        source = self.source('expression-lazy.ppc', 'enum { BASE=2, COUNT=3 };\n'
            'struct Data {} case { int values[(BASE || (COUNT/0))+1]; };\n')
        self.analyze(source, extra=['--prepare'])
        field = self.report()['generalizations'][0]['observations'][0]['members'][0]
        self.assertEqual([2], field['array_bounds'])
        self.assertEqual(['enumerator BASE', 'enumerator COUNT'], field['array_references'])
        bad = self.source('expression-lazy-bad.ppc', 'struct Data {} case { int values[1 || UNKNOWN]; };\n')
        self.analyze(bad, extra=['--prepare'], expected=2)

    def test_integer_expression_equal_bounds_still_check_dependencies(self):
        self.source('expression-views.pph', 'enum { COUNT=SIZE };\ntypedef int Row[COUNT-COUNT+3];\n'
            'struct Data {} case { Row row; };\n')
        self.source('left.ppc', '#include "expression-views.pph"\n')
        self.source('right.ppc', '#include "expression-views.pph"\n')
        project = self.source('expression-views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='left.ppc', arguments=['-DSIZE=2']), dict(file='right.ppc', arguments=['-DSIZE=4'])])))
        self.analyze(extra=['--project', project])
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('differs between views: enumerator COUNT', str(group['reasons']))
        self.analyze(extra=['--project', project, '--prepare'], expected=2)

    def test_integer_expression_late_borrowed_constant(self):
        self.source('expression-early.pph', 'struct Data {} case { int value; };\n')
        main = self.source('early.ppc', '#include "expression-early.pph"\nint main(void){return 0;}\n')
        extra = self.source('late.ppc', '#include "expression-early.pph"\nenum { COUNT=3 };\n'
            'struct Data + { int values[COUNT+1]; };\n')
        run(options.compiler, main, extra, '-o', self.root/'expression-late-original')
        result = self.analyze(main, extra, extra=['--prepare'], expected=2)
        self.assertIn('closure definition', result.stderr)

    def test_integer_expression_nesting_limit_is_diagnostic(self):
        source = self.source('expression-deep.ppc', 'struct Data {} case { int values['+'('*140+'3'+')'*140+']; };\n')
        result = self.analyze(source, extra=['--prepare'], expected=2)
        self.assertIn('nesting exceeds', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_integer_expression_macro_bound_and_late_name_override(self):
        source = self.source('expression-macro.ppc', '''enum { COUNT=3 };
#define WIDTH (COUNT+1)
typedef int Row[WIDTH];
struct Data { char label[COUNT+1]; } case { Row row; };
#define COUNT 9
int main(void){struct Data.row x; x.row[3]=7; return sizeof(x.row)!=16 || COUNT!=9 || x.row[3]!=7;}
''')
        self.analyze(source, extra=['--prepare'])
        self.assertEqual(['(COUNT) == (3)'], self.report()['preparation']['units'][0]['enum_value_checks'])
        run(self.compile_prepared())

    def test_integer_expression_native_probe_rejects_wrong_evaluation(self):
        source = self.source('expression-probe.ppc', 'struct Data {} case { int values[2+1]; };\n')
        self.analyze(source, extra=['--prepare'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        text = self.tool.read_text()
        old = 'return result.value, sorted(parser.references)'
        self.assertEqual(1, text.count(old))
        tool = self.source('incorrect-close-src', text.replace(old, 'return result.value+1, sorted(parser.references)'))
        result = self.analyze(source, tool=tool, extra=['--prepare'], expected=2)
        self.assertIn('prepared array bounds did not validate', result.stderr)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_prepare_expression_example_and_build_systems(self):
        files, header = self.prepare_expression_fixture()
        before = {p: p.read_bytes() for p in [*files, header]}
        original = self.root/'expression-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('integer expressions OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual('integer expressions OK\n', run(self.compile_prepared()).stdout)
        (self.root/'expressions').rename(self.root/'expressions-hidden')
        self.assertEqual('integer expressions OK\n', run(self.compile_prepared('isolated')).stdout)
        self.analyze(extra=['--project', options.source_dir/'examples/source-close/expression-arrays/project.json', '--prepare'])
        build = self.root/'expression-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('integer expressions OK\n', run(build/'source-close-expression-example').stdout)
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        self.assertEqual('integer expressions OK\n', run((self.output/program).resolve()).stdout)

    def test_prepare_enum_array_graph_and_isolation(self):
        files, header = self.prepare_enum_array_fixture()
        before = {path: path.read_bytes() for path in [*files, header]}
        original = self.root/'enum-array-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('enum array bounds OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        group = self.report()['generalizations'][0]
        self.assertEqual('candidate', group['status'])
        definition = next(o for o in group['observations'] if not o['extension'])
        self.assertEqual([2, 3], definition['members'][0]['array_bounds'])
        self.assertEqual(['enumerator COLUMNS', 'enumerator ROWS'], definition['members'][0]['array_references'])
        nodes = {n['name']: n for n in group['type_dependencies']['nodes']}
        self.assertEqual(['enumerator ROWS'], nodes['typedef Children']['value_requires'])
        self.assertEqual(['typedef Node'], nodes['typedef Children']['pointer_requires'])
        self.assertEqual(['enumerator COLUMNS'], nodes['typedef Row']['requires'])
        self.assertTrue(all(unit['array_bound_checks'] and len(unit['enum_value_checks']) == 4
                            for unit in self.report()['preparation']['units']))
        generated = self.output/self.report()['preparation']['type_headers']['Data']
        self.assertIn('ROWS', generated.read_text())
        self.assertIn('COLUMNS', generated.read_text())
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual(run(original).stdout, run(self.compile_prepared('enum-array-native')).stdout)
        other = self.root/'enum-array-analysis'
        run(sys.executable, self.tool, '--project', self.output/'prepared-project.json', '--out', other)
        self.assertEqual(1, json.loads((other/'report.json').read_text())['summary']['already-closed'])
        (self.root/'enum-arrays').rename(self.root/'enum-arrays-hidden')
        self.assertEqual('enum array bounds OK\n', run(self.compile_prepared('enum-array-isolated')).stdout)

    def test_enum_array_bounds_parentheses_signs_and_named_zero(self):
        source = self.source('enum-array-forms.ppc', '''enum { NEG=-3, COUNT=3, ROWS=2, ALIAS=COUNT };
typedef int Row[COUNT];
struct Choice { char label[ALIAS]; } enum { one };
struct Data {} case {
 default char origin[(COUNT)];
 int matrix[(ROWS)][+COUNT];
 Row rows[ROWS];
 int inverse[-NEG];
 int *pointers[COUNT];
};
int main(void) {
 struct Choice.one choice; choice.label[2]=4;
 struct Data.origin zero; zero.origin[2]=5;
 struct Data.matrix matrix; matrix.matrix[1][2]=6;
 struct Data.inverse inverse; inverse.inverse[2]=7;
 return choice.label[2]!=4 || zero.origin[2]!=5 || matrix.matrix[1][2]!=6 || inverse.inverse[2]!=7;
}
''')
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        data = next(g for g in self.report()['generalizations'] if g['name'] == 'Data')
        fields = {f['name']: f for f in data['observations'][0]['members']}
        self.assertEqual([3], fields['inverse']['array_bounds'])
        self.assertEqual(['enumerator NEG'], fields['inverse']['array_references'])

    def test_enum_array_mismatches_in_direct_typedef_and_recursive_views(self):
        declarations = [
            'struct Data {} case { int values[COUNT]; };',
            'typedef int Row[COUNT]; struct Data {} case { Row values; };',
            'typedef struct Node Node; typedef Node *Children[COUNT]; '
            'struct Node { int value; Children child; }; struct Data {} case { Node node; };',
        ]
        for i, declaration in enumerate(declarations):
            with self.subTest(declaration=declaration):
                self.source('enum-array-views.pph', 'enum { BASE=SIZE, COUNT=BASE };\n'+declaration+'\n')
                self.source('left.ppc', '#include "enum-array-views.pph"\nint main(void){return 0;}\n')
                self.source('right.ppc', '#include "enum-array-views.pph"\n')
                project = self.source('enum-array-views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
                    dict(file='left.ppc', arguments=['-DSIZE=3']), dict(file='right.ppc', arguments=['-DSIZE=4'])])))
                self.analyze(extra=['--project', project])
                group = self.report()['generalizations'][0]
                self.assertEqual('blocked', group['status'])
                self.assertIn('differs between views: enumerator COUNT', str(group['reasons']))
                if i == 2:
                    self.assertIn('differs between views: struct Node', str(group['reasons']))
                before = {p.name: p.read_bytes() for p in self.output.iterdir()}
                self.analyze(extra=['--project', project, '--prepare'], expected=2)
                self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_enum_array_extension_constant_must_precede_closure(self):
        self.source('enum-array-early.pph', 'struct Data {} case { int value; };\n')
        main = self.source('early.ppc', '#include "enum-array-early.pph"\nint main(void){return 0;}\n')
        extra = self.source('late.ppc', '#include "enum-array-early.pph"\nenum { COUNT=3 };\nstruct Data + { int values[COUNT]; };\n')
        run(options.compiler, main, extra, '-o', self.root/'enum-array-late-original')
        self.analyze(main, extra)
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('closure definition', str(group['reasons']))
        self.assertIn('enumerator COUNT', str(group['reasons']))
        self.analyze(main, extra, extra=['--prepare'], expected=2)

    def test_enum_array_macro_context_preserves_binding_or_fails(self):
        source = self.source('enum-array-late-macro.ppc', '''enum { COUNT=3 };
struct Data {} case { int values[COUNT]; };
#define COUNT 9
int main(void){struct Data.values x; x.values[2]=7; return sizeof(x.values)!=12 || COUNT!=9 || x.values[2]!=7;}
''')
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        source = self.source('enum-array-early-macro.ppc', '''enum { COUNT=3 };
#define COUNT 9
struct Data {} case { int value; };
#undef COUNT
struct Data + { int values[COUNT]; };
int main(void){return 0;}
''')
        run(options.compiler, source, '-o', self.root/'macro-context-original')
        result = self.analyze(source, extra=['--prepare'], expected=2)
        self.assertIn('prepared preprocessing differs', result.stderr)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_enum_array_rejects_bad_values_and_unsupported_expressions(self):
        for declaration, bound in [
            ('enum { COUNT=0 };', 'COUNT'),
            ('enum { COUNT=-1 };', 'COUNT'),
            ('enum { COUNT=3 };', 'UNKNOWN'),
            ('enum { COUNT=3 };', '(double)COUNT'),
            ('enum { COUNT=3 };', 'sizeof(COUNT)'),
            ('enum { MIN=-2147483648 };', '-MIN'),
            ('enum { ROWS=2, COLUMNS=2147483647 };', 'ROWS][COLUMNS'),
            ('enum { COUNT=sizeof(int) };', 'COUNT'),
            ('int COUNT;', 'COUNT'),
        ]:
            with self.subTest(bound=bound, declaration=declaration):
                source = self.source('enum-array-bad.ppc', declaration+'\nstruct Data {} case { int values['+bound+']; };\n')
                self.analyze(source)
                self.assertEqual('blocked', self.report()['generalizations'][0]['status'])
                self.analyze(source, extra=['--prepare'], expected=2)

    def test_enum_array_byte_size_overflow_preserves_previous_result(self):
        good = self.source('enum-array-good.ppc', 'enum { COUNT=3 };\nstruct Data {} case { long values[COUNT]; };\n')
        self.analyze(good, extra=['--prepare'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        for declaration in ['struct Data {} case { long values[COUNT]; };',
                            'typedef long Row[COUNT]; struct Data {} case { Row values; };']:
            with self.subTest(declaration=declaration):
                source = self.source('enum-array-overflow.ppc', 'enum { COUNT=1073741825 };\n'+declaration+'\n')
                result = self.analyze(source, extra=['--prepare'], expected=2)
                self.assertIn('did not validate', result.stderr)
                self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_enum_array_forced_header(self):
        self.source('enum-array-forced.pph', 'enum { COUNT=3 };\ntypedef int Row[COUNT];\n'
            'typedef struct Data { char name[COUNT]; } case { Row row; } Data;\n')
        self.source('enum-array-forced.ppc', 'Data + { int values[COUNT]; };\n'
            'int main(void){Data.values x; x.values[2]=7; return x.values[2]!=7;}\n')
        project = self.source('enum-array-forced.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='enum-array-forced.ppc', arguments=['-include', 'enum-array-forced.pph'])])))
        self.analyze(extra=['--project', project, '--prepare'])
        self.assertEqual(['(COUNT) == (3)'], self.report()['preparation']['units'][0]['enum_value_checks'])
        run(self.compile_prepared())

    def test_prepare_c_enums_graph_values_and_isolation(self):
        files, header = self.prepare_enum_fixture()
        before = {path: path.read_bytes() for path in [*files, header]}
        original = self.root/'enum-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('C enums OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        nodes = {node['name']: node for node in self.report()['generalizations'][0]['type_dependencies']['nodes']}
        values = {entry['name']: entry['value'] for entry in nodes['enum TokenKind']['enum_values']}
        self.assertEqual(dict(TOKEN_END=0, TOKEN_INTEGER=10, TOKEN_INTEGER_ALIAS=10, TOKEN_NAME=11, TOKEN_ERROR=-1), values)
        self.assertEqual(10, nodes['enumerator BASE_TOKEN']['value'])
        self.assertEqual(['enumerator BASE_TOKEN'], nodes['enumerator TOKEN_INTEGER']['requires'])
        self.assertEqual(['enumerator TOKEN_INTEGER_ALIAS'], nodes['enumerator TOKEN_NAME']['requires'])
        self.assertTrue(all(len(unit['enum_value_checks']) == 9 for unit in self.report()['preparation']['units']))
        self.assertTrue(all(unit['array_bound_checks'] for unit in self.report()['preparation']['units']))
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual(run(original).stdout, run(self.compile_prepared('enum-native')).stdout)
        other = self.root/'enum-analysis'
        run(sys.executable, self.tool, '--project', self.output/'prepared-project.json', '--out', other)
        self.assertEqual(1, json.loads((other/'report.json').read_text())['summary']['already-closed'])
        (self.root/'c-enums').rename(self.root/'c-enums-hidden')
        self.assertEqual('C enums OK\n', run(self.compile_prepared('enum-isolated')).stdout)

    def test_c_enum_literals_aliases_and_signed_int_boundaries(self):
        source = self.source('enum-literals.ppc', '''enum Values {
 ZERO, ONE, NEG=-5, NEG_NEXT, ALIAS=ONE, NEXT,
 HEX=0x10u, OCT=020L, BIN=0b11ULL, PAREN=(+(7)), NEG_ALIAS=-(NEG),
 MIN=-2147483648, MIN_NEXT, MAX=2147483647, RESET=0,
};
typedef enum Values Values;
typedef Values Pair[2];
typedef enum { FRESH, SAME=FRESH, LAST } Status;
struct Data { Status status; } case { Pair values; enum Values direct; };
int main(void) {
 struct Data.values x; x.status=LAST; x.values[0]=MAX; x.values[1]=MIN;
 return x.values[0]!=2147483647 || x.values[1]!=(-2147483648) || x.status!=1;
}
''')
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        graph = self.report()['generalizations'][0]['type_dependencies']
        values = {n['name'][11:]: n['value'] for n in graph['nodes'] if n['kind'] == 'enumerator'}
        self.assertEqual(-4, values['NEG_NEXT'])
        self.assertEqual(2, values['NEXT'])
        self.assertEqual(5, values['NEG_ALIAS'])
        self.assertEqual(-2147483648, values['MIN'])
        self.assertEqual(-2147483647, values['MIN_NEXT'])
        self.assertEqual(16, values['OCT'])
        self.assertEqual(3, values['BIN'])

    def test_c_enum_dependencies_from_earlier_anonymous_enum(self):
        source = self.source('enum-chain.ppc', '''enum { BASE=7, STEP };
enum Code { FIRST=BASE, NEXT, LAST=STEP };
struct Data {} case { enum Code code; };
int main(void){struct Data.code x; x.code=NEXT; return x.code!=8 || LAST!=8;}
''')
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        nodes = {n['name']: n for n in self.report()['generalizations'][0]['type_dependencies']['nodes']}
        self.assertEqual(['enumerator BASE'], nodes['enumerator FIRST']['requires'])
        self.assertEqual(['enumerator STEP'], nodes['enumerator LAST']['requires'])
        self.assertEqual(8, nodes['enumerator LAST']['value'])

    def test_c_enum_external_value_mismatch_propagates_through_recursive_record(self):
        self.source('enum-views.pph', '''enum { BASE=FIRST_CODE };
typedef enum Kind { FIRST=BASE, NEXT } Kind;
typedef struct Node Node;
struct Node { Kind kind; Node *next; };
struct Data {} case { Node node; };
''')
        self.source('left.ppc', '#include "enum-views.pph"\nint main(void){return 0;}\n')
        self.source('right.ppc', '#include "enum-views.pph"\n')
        project = self.source('enum-views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='left.ppc', arguments=['-DFIRST_CODE=5']), dict(file='right.ppc', arguments=['-DFIRST_CODE=6'])])))
        self.analyze(extra=['--project', project])
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('differs between views: struct Node', str(group['reasons']))
        self.assertIn('differs between views: enumerator BASE', str(group['reasons']))
        entry = next(n for n in group['type_dependencies']['nodes'] if n['name'] == 'enumerator FIRST')
        self.assertEqual(5, entry['value'])
        self.assertEqual({5, 6}, {view['value'] for view in entry['views']})
        self.assertEqual(2, len(group['type_dependencies']['recursive_groups']))
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        self.analyze(extra=['--project', project, '--prepare'], expected=2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        data = json.loads(project.read_text())
        data['units'][1]['arguments'] = ['-DFIRST_CODE=5']
        project.write_text(json.dumps(data))
        self.analyze(extra=['--project', project, '--prepare'])
        run(self.compile_prepared())

    def test_c_enum_extension_dependency_must_precede_closure(self):
        self.source('enum-early.pph', 'struct Data {} case { int value; };\n')
        main = self.source('enum-main.ppc', '#include "enum-early.pph"\nint main(void){return 0;}\n')
        extra = self.source('enum-extra.ppc', '#include "enum-early.pph"\nenum Late { LATE=3 };\nstruct Data + { enum Late code; };\n')
        run(options.compiler, main, extra, '-o', self.root/'enum-late-original')
        self.analyze(main, extra)
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('closure definition', str(group['reasons']))
        self.assertIn('enum Late', str(group['reasons']))
        self.analyze(main, extra, extra=['--prepare'], expected=2)

    def test_c_enum_rejects_unsupported_values_and_declarations(self):
        definitions = ['enum Tag { A=1, B='+expr+' };' for expr in [
            '(double)2', 'sizeof(int)', 'f()', '-1U', '2147483648U',
            '-2147483649', 'UNKNOWN', "'a'", '1.5', '']]
        definitions += ['enum Tag {};', 'enum Tag { MAX=2147483647, NEXT };',
                        'enum Tag { A=1, A=2 };', 'enum Tag { A=1 } object;']
        for definition in definitions:
            with self.subTest(definition=definition):
                source = self.source('enum-unsupported.ppc', definition+'\nstruct Data {} case { enum Tag code; };\n')
                self.analyze(source)
                self.assertEqual('blocked', self.report()['generalizations'][0]['status'])
                self.analyze(source, extra=['--prepare'], expected=2)

    def test_c_enum_names_in_array_bounds_and_typedefs(self):
        for declaration in ['struct Data {} case { int values[COUNT]; };',
                            'typedef int Row[COUNT]; struct Data {} case { Row values; };']:
            with self.subTest(declaration=declaration):
                source = self.source('enum-array-bound.ppc', 'enum { COUNT=3 };\n'+declaration+
                    '\nint main(void){struct Data.values x; x.values[COUNT-1]=7; return x.values[2]!=7;}\n')
                self.analyze(source, extra=['--prepare'])
                group = self.report()['generalizations'][0]
                self.assertEqual('candidate', group['status'])
                self.assertIn('enumerator COUNT', str(group['type_dependencies']))
                run(self.compile_prepared())

    def test_c_enum_value_probe_uses_original_binding_before_late_macro(self):
        source = self.source('enum-macro.ppc', '''enum Color { RED=1, GREEN };
#define RED 99
struct Data {} case { enum Color color; };
int main(void){struct Data.color x; x.color=GREEN; return x.color!=2 || RED!=99;}
''')
        self.analyze(source, extra=['--prepare'])
        self.assertIn('(RED) == (1)', self.report()['preparation']['units'][0]['enum_value_checks'])
        run(self.compile_prepared())

    def test_large_c_enum_implicit_chain(self):
        count = 1100
        source = self.source('large-enum.ppc', 'enum Code { '+', '.join('CODE'+str(i) for i in range(count))+' };\n'
            'struct Data {} case { enum Code code; };\nint main(void){struct Data.code x; x.code=CODE1099; return x.code!=1099;}\n')
        self.analyze(source, extra=['--prepare'])
        nodes = self.report()['generalizations'][0]['type_dependencies']['nodes']
        self.assertEqual(count, sum(n['kind'] == 'enumerator' for n in nodes))
        self.assertEqual(count, len(self.report()['preparation']['units'][0]['enum_value_checks']))
        self.assertLess((self.output/'report.json').stat().st_size, 4_000_000)
        run(self.compile_prepared())

    def test_prepare_recursive_graph_and_isolation(self):
        files, header = self.prepare_recursive_fixture()
        before = {path: path.read_bytes() for path in [*files, header]}
        original = self.root/'recursive-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('recursive types OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        graph = self.report()['generalizations'][0]['type_dependencies']
        nodes = {node['name']: node for node in graph['nodes']}
        self.assertEqual(['typedef Children'], nodes['struct Node']['value_requires'])
        self.assertEqual(['typedef Node'], nodes['typedef NodePtr']['pointer_requires'])
        self.assertEqual([], nodes['typedef NodePtr']['value_requires'])
        self.assertEqual(2, len(graph['recursive_groups']))
        tree = next(group for group in graph['recursive_groups'] if 'struct Node' in group['members'])
        self.assertEqual(['struct Node', 'typedef Children', 'typedef Node', 'typedef NodePtr'], tree['members'])
        self.assertEqual(tree['sha256'], nodes['struct Node']['recursive_group'])
        self.assertTrue(all(len({view['sha256'] for view in node['views']}) == 1 for node in nodes.values()))
        self.assertTrue(all(unit['array_bound_checks'] for unit in self.report()['preparation']['units']))
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual(run(original).stdout, run(self.compile_prepared('recursive-native')).stdout)
        other = self.root/'recursive-analysis'
        run(sys.executable, self.tool, '--project', self.output/'prepared-project.json', '--out', other)
        self.assertEqual(1, json.loads((other/'report.json').read_text())['summary']['already-closed'])
        (self.root/'recursive').rename(self.root/'recursive-hidden')
        self.assertEqual('recursive types OK\n', run(self.compile_prepared('recursive-isolated')).stdout)

    def test_recursive_pointer_record_union_and_finite_value_cycles(self):
        sources = [
            '''struct Node { int value; struct Node *next; };
struct Data {} case { struct Node item; struct Node *pointer; };
int main(void){ struct Data.item x; x.item.value=7; x.item.next=&x.item; return x.item.next->value!=7; }
''',
            '''typedef union Item Item;
union Item { long value; Item *next; };
struct Data { Item *common; } case { Item item; };
int main(void){ struct Data.item x; x.common=&x.item; x.item.value=9; return x.common->value!=9; }
''',
            '''typedef struct A A; typedef struct B B;
struct B { A *parent; int value; };
struct A { B child; };
struct Data {} case { A item; };
int main(void){ struct Data.item x; x.item.child.parent=&x.item; x.item.child.value=13; return x.item.child.parent->child.value!=13; }
''',
        ]
        for i, text in enumerate(sources):
            with self.subTest(i=i):
                source = self.source('recursive-form.ppc', text)
                self.analyze(source, extra=['--prepare'])
                self.assertTrue(self.report()['generalizations'][0]['type_dependencies']['recursive_groups'])
                run(self.compile_prepared('recursive-form-'+str(i)))

    def test_by_value_recursion_is_rejected_even_with_pointer_edges(self):
        for prefix in [
            'struct A { struct A child; };',
            'struct A { struct A child; struct A *next; };',
            'struct A { struct A child[2]; };',
            'struct A { struct B child; }; struct B { struct A parent; };',
            'struct A { struct B child; }; struct B { struct C child; }; struct C { struct B child; struct A *back; };',
            'typedef struct A A; typedef A Children[2]; struct A { Children child; A *back; };',
        ]:
            with self.subTest(prefix=prefix):
                source = self.source('value-cycle.ppc', prefix+'\nstruct Data {} case { struct A item; };\n')
                self.analyze(source)
                group = self.report()['generalizations'][0]
                self.assertEqual('blocked', group['status'])
                self.assertIn('cyclic by-value C type dependency', str(group['reasons']))
                before = {p.name: p.read_bytes() for p in self.output.iterdir()}
                self.analyze(source, extra=['--prepare'], expected=2)
                self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_recursive_target_mismatch_propagates_from_external_dependency(self):
        self.source('cycle-views.pph', '''typedef NUMBER Scalar;
typedef struct Left Left; typedef struct Right Right;
struct Left { Right *peer; };
struct Right { Left *peer; Scalar value; };
struct Data {} case { Left item; };
''')
        self.source('left.ppc', '#include "cycle-views.pph"\nint main(void){return 0;}\n')
        self.source('right.ppc', '#include "cycle-views.pph"\n')
        project = self.source('cycle-views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='left.ppc', arguments=['-DNUMBER=int']), dict(file='right.ppc', arguments=['-DNUMBER=long'])])))
        self.analyze(extra=['--project', project])
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('differs between views: struct Left', str(group['reasons']))
        self.assertIn('differs between views: typedef Scalar', str(group['reasons']))
        self.assertEqual(2, len(group['type_dependencies']['recursive_groups']))
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        self.analyze(extra=['--project', project, '--prepare'], expected=2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        data = json.loads(project.read_text())
        data['units'][1]['arguments'] = ['-DNUMBER=int']
        project.write_text(json.dumps(data))
        self.analyze(extra=['--project', project, '--prepare'])
        run(self.compile_prepared())

    def test_recursive_fingerprints_ignore_declaration_order_and_root(self):
        aliases = 'typedef struct Left Left; typedef struct Right Right;\n'
        left = 'struct Left { Right *peer; int value; };\n'
        right = 'struct Right { Left *peer; int value; };\n'
        one = 'struct One {} case { Left item; };\n'
        two = 'struct Two {} case { Right item; };\n'
        first = self.source('order-first.ppc', aliases+left+right+one+two+'int main(void){return 0;}\n')
        second = self.source('order-second.ppc', aliases+right+left+two+one)
        self.analyze(first, second, extra=['--prepare'])
        graphs = [g['type_dependencies'] for g in self.report()['generalizations']]
        self.assertEqual(graphs[0]['recursive_groups'][0]['sha256'], graphs[1]['recursive_groups'][0]['sha256'])
        for graph in graphs:
            self.assertTrue(all(len(node['views']) == 2 and len({v['sha256'] for v in node['views']}) == 1 for node in graph['nodes']))
        run(self.compile_prepared())

    def test_large_recursive_pointer_ring(self):
        count = 1100
        forward = ['struct N'+str(i)+';' for i in range(count)]
        records = ['struct N'+str(i)+' { struct N'+str((i+1)%count)+' *next; };' for i in range(count)]
        source = self.source('pointer-ring.ppc', '\n'.join(forward+records)+
            '\nstruct Data {} case { struct N0 item; };\nint main(void){return 0;}\n')
        self.analyze(source, extra=['--prepare'])
        graph = self.report()['generalizations'][0]['type_dependencies']
        self.assertEqual(count, len(graph['nodes']))
        self.assertEqual(1, len(graph['recursive_groups']))
        self.assertEqual(count, len(graph['recursive_groups'][0]['members']))
        self.assertLess((self.output/'report.json').stat().st_size, 3_000_000)
        run(self.compile_prepared())

    def test_recursive_targets_must_be_complete_before_closure(self):
        source = self.source('late-recursive.ppc', '''struct B;
struct A { struct B *peer; };
struct Data {} case { struct A item; };
struct B { struct A *peer; };
int main(void){return 0;}
''')
        run(options.compiler, source, '-o', self.root/'late-original')
        self.analyze(source)
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('not complete/visible at this site: struct B', str(group['reasons']))
        self.analyze(source, extra=['--prepare'], expected=2)

    def test_prepare_fixed_arrays_typedefs_records_and_isolation(self):
        files, header = self.prepare_array_fixture()
        before = {path: path.read_bytes() for path in [*files, header]}
        original = self.root/'array-original'
        run(options.compiler, *files, '-o', original)
        self.assertEqual('fixed arrays OK\n', run(original).stdout)
        self.analyze(*files, extra=['--prepare'])
        report = self.report()
        group = report['generalizations'][0]
        self.assertEqual('candidate', group['status'])
        nodes = {n['name']: n for n in group['type_dependencies']['nodes']}
        self.assertEqual([dict(bounds=[3])], nodes['typedef Row']['arrays'])
        self.assertEqual([dict(bounds=[2])], nodes['typedef Matrix']['arrays'])
        self.assertEqual([8], nodes['struct Block']['arrays'][0]['bounds'])
        definition = next(o for o in group['observations'] if not o['extension'])
        self.assertEqual([2, 3], definition['members'][0]['array_bounds'])
        for unit in report['preparation']['units']:
            self.assertTrue(unit['array_bound_checks'])
            # The main unit also checks array specializations borrowed from extra.
            self.assertIn('Data.points', str(unit['array_bound_checks']))
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual(run(original).stdout, run(self.compile_prepared('array-native')).stdout)
        (self.root/'arrays').rename(self.root/'arrays-hidden')
        self.assertEqual('fixed arrays OK\n', run(self.compile_prepared('array-isolated')).stdout)

    def test_fixed_array_literals_named_zero_and_enum_common(self):
        source = self.source('array-forms.ppc', '''typedef int Row[3];
typedef struct Holder { Row rows[2]; int *pointers[2]; } Holder;
typedef struct Point { int value; } Point;
struct Choice { char name[0x4UL]; } enum { one };
struct Data {} case {
  default char origin[4];
  int numbers[(0b10U)][03];
  Point points[2], others[2];
  Holder holder;
};
int main(void) {
  struct Choice.one choice;
  struct Data.origin zero;
  struct Data.numbers numbers;
  choice.name[3] = 7;
  zero.origin[3] = 8;
  numbers.numbers[1][2] = 9;
  return choice.name[3] != 7 || zero.origin[3] != 8 || numbers.numbers[1][2] != 9;
}
''')
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        group = next(g for g in self.report()['generalizations'] if g['name'] == 'Data')
        members = {field['name']: field for field in group['observations'][0]['members']}
        self.assertEqual([2, 3], members['numbers']['array_bounds'])
        self.assertEqual([2], members['others']['array_bounds'])

    def test_array_dependency_macro_bounds_and_conflicting_views(self):
        self.source('array-context.pph', '''typedef int Row[WIDTH];
typedef struct Payload { Row rows[2]; } Payload;
typedef struct Data {} case { Payload payload; } Data;
''')
        self.source('first.ppc', '#include "array-context.pph"\nint main(void){return 0;}\n')
        self.source('second.ppc', '#include "array-context.pph"\n')
        project = self.source('array-context.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='first.ppc', arguments=['-DWIDTH=3']), dict(file='second.ppc', arguments=['-DWIDTH=4'])])))
        self.analyze(extra=['--project', project])
        self.assertEqual('blocked', self.report()['generalizations'][0]['status'])
        self.assertIn('differs between views: typedef Row', str(self.report()['generalizations'][0]['reasons']))
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        self.analyze(extra=['--project', project, '--prepare'], expected=2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        data = json.loads(project.read_text())
        data['units'][1]['arguments'] = ['-DWIDTH=3']
        project.write_text(json.dumps(data))
        self.analyze(extra=['--project', project, '--prepare'])
        run(self.compile_prepared())

    def test_array_bounds_reject_unsupported_and_incomplete_shapes(self):
        for bound in ['', '*', '0', '-1', '(int*)3', 'COUNT', '(COUNT)', 'sizeof(int)', '1.0',
                      '09', '2147483648', '2][2147483647', 'const 3', 'static 3']:
            with self.subTest(bound=bound):
                source = self.source('array-bound.ppc', 'int COUNT;\nstruct Data {} case { int values['+bound+']; };\n')
                self.analyze(source)
                self.assertEqual('blocked', self.report()['generalizations'][0]['status'])
                self.assertIn('array', str(self.report()['generalizations'][0]['reasons']))
                self.analyze(source, extra=['--prepare'], expected=2)
        source = self.source('incomplete-alias.ppc', 'typedef int Row[];\nstruct Data {} case { Row row; };\n')
        self.analyze(source)
        self.assertEqual('blocked', self.report()['generalizations'][0]['status'])
        source = self.source('macro-bound.ppc', '#define COUNT 3\nstruct Data {} case { int values[COUNT]; };\n')
        self.analyze(source)
        self.assertIn('source origin is macro-expanded', str(self.report()['generalizations'][0]['reasons']))

    def test_array_byte_size_overflow_preserves_previous_result(self):
        good = self.source('keep.ppc', 'struct Keep {} enum { one };\n')
        self.analyze(good)
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        for text in [
            'struct Data {} case { long values[1073741825]; };\n',
            'typedef long Row[1073741825];\nstruct Data {} case { Row row; };\n',
            'struct Payload { long values[1073741825]; };\nstruct Data {} case { struct Payload item; };\n',
        ]:
            with self.subTest(text=text):
                source = self.source('overflow.ppc', text)
                result = self.analyze(source, extra=['--prepare'], expected=2)
                self.assertIn('prepared array bounds did not validate', result.stderr)
                self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_fixed_array_example_manifest_and_cmake_make(self):
        example = options.source_dir/'examples/source-close/fixed-arrays'
        self.analyze(extra=['--project', example/'project.json', '--prepare'])
        build = self.root/'array-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('fixed arrays OK\n', run(build/'source-close-array-example').stdout)
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        self.assertEqual('fixed arrays OK\n', run((self.output/program).resolve()).stdout)

    def test_prepare_named_record_typedef_graph_and_common_fields(self):
        files, header = self.prepare_named_fixture()
        before = {path: path.read_bytes() for path in [*files, header]}
        original = self.root/'named-original'
        run(options.compiler, *files, '-o', original)
        self.analyze(*files, extra=['--prepare'])
        group = self.report()['generalizations'][0]
        self.assertEqual('candidate', group['status'])
        graph = group['type_dependencies']
        self.assertEqual(['typedef CNumber', 'typedef Coordinate', 'typedef Label', 'typedef Pair', 'typedef PairPtr'], graph['roots'])
        nodes = {node['name']: node for node in graph['nodes']}
        self.assertEqual(['struct Pair'], nodes['typedef Pair']['requires'])
        self.assertEqual(['typedef Coordinate'], nodes['struct Pair']['requires'])
        self.assertIn('typedef Real', nodes)
        self.assertTrue(all(len(node['views']) == 2 for node in nodes.values()))
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        self.assertEqual(run(original).stdout, run(self.compile_prepared('named-native')).stdout)
        # C definitions remain at their original sites; only Figure is moved.
        copied = next(row['prepared_file'] for row in self.report()['preparation']['files'] if row['original'] == str(header))
        self.assertIn('typedef struct Point { Real x, y; } Point;', (self.output/copied).read_text())
        (self.root/'named').rename(self.root/'named-hidden')
        self.assertEqual('named types OK\n', run(self.compile_prepared('named-isolated')).stdout)

    def test_named_dependency_mismatch_is_transitive(self):
        self.source('views.pph', '''#ifdef WIDE
typedef long Scalar;
#else
typedef int Scalar;
#endif
typedef struct Payload { Scalar value; } Payload;
typedef struct Value {} case { Payload data; } Value;
''')
        self.source('left.ppc', '#include "views.pph"\n')
        self.source('right.ppc', '#include "views.pph"\n')
        project = self.source('views.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='left.ppc', arguments=[]), dict(file='right.ppc', arguments=['-DWIDE'])])))
        self.analyze(extra=['--project', project])
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('differs between views: typedef Scalar', str(group['reasons']))
        node = next(n for n in group['type_dependencies']['nodes'] if n['name'] == 'typedef Scalar')
        self.assertEqual(2, len({view['sha256'] for view in node['views']}))
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        self.analyze(extra=['--project', project, '--prepare'], expected=2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_extension_dependency_must_be_visible_before_each_definition(self):
        self.source('early.pph', 'typedef struct Value {} case { int number; } Value;\n')
        main = self.source('early.ppc', '#include "early.pph"\nint main(void){return 0;}\n')
        extra = self.source('late.ppc', '#include "early.pph"\nstruct Late { int data; };\nValue + { struct Late extra; };\n')
        run(options.compiler, main, extra, '-o', self.root/'original-late')
        self.analyze(main, extra)
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIn('closure definition', str(group['reasons']))
        self.assertIn('struct Late', str(group['reasons']))
        self.analyze(main, extra, extra=['--prepare'], expected=2)

    def test_named_type_forward_alias_and_qualified_pointers(self):
        source = self.source('aliases.ppc', '''typedef struct Point Point;
struct Point { int x; };
typedef const Point *Pointer;
struct Value { Pointer common; } case { const struct Point *pointer; };
int main(void){ struct Point p = {3}; struct Value.pointer v; v.pointer = &p; return v.pointer->x != 3; }
''')
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        self.assertIn('struct Point', str(self.report()['generalizations'][0]['type_dependencies']))

    def test_named_type_graph_rejects_unsupported_bindings(self):
        for prefix, payload, reason in [
            ('struct Missing;', 'struct Missing *', 'not complete/visible'),
            ('struct Loop { struct Loop next; };', 'struct Loop', 'cyclic by-value C type dependency'),
            ('struct Array { int x[]; };', 'struct Array', 'array bound needs a positive integer literal'),
            ('struct Bits { unsigned x:3; };', 'struct Bits', 'declarator needs semantic analysis'),
            ('struct Callback { int (*f)(void); };', 'struct Callback', 'unsupported case declarator'),
            ('struct Payload { int x; } __attribute__((packed));', 'struct Payload', 'attributes'),
            ('_Alignas(32) struct Payload { int x; };', 'struct Payload', 'prefix/attributes'),
            ('enum Tag { first = sizeof(int), second };', 'enum Tag', 'unsupported enum initializer'),
            ('void f(void) { typedef int Local; }', 'Local', 'not complete/visible'),
            ('typedef struct Other {} enum { one } Other;', 'Other', 'dependencies on PPC types'),
        ]:
            with self.subTest(prefix=prefix):
                source = self.source('unsupported-named.ppc', prefix+'\nstruct Value {} case { '+payload+' data; };\n')
                self.analyze(source)
                group = next(g for g in self.report()['generalizations'] if g['name'] == 'Value')
                self.assertEqual('blocked', group['status'])
                self.assertIn(reason, str(group['reasons']))
                self.analyze(source, extra=['--prepare'], expected=2)

    def test_named_zero_payload_and_enum_common_fields(self):
        source = self.source('named-zero.ppc', '''typedef struct Payload { int value; } Payload;
struct Choice { Payload header; } enum { one };
struct Data {} case { default Payload origin; Payload item; };
int main(void) {
  struct Choice.one choice;
  struct Data.origin zero;
  choice.header.value = 7;
  zero.origin.value = 9;
  return choice.header.value != 7 || zero.origin.value != 9 || get_subtype_index(struct Data.origin) != 0;
}
''')
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        self.assertTrue(all(g['type_dependencies']['roots'] == ['typedef Payload'] for g in self.report()['generalizations']))

    def test_long_acyclic_typedef_chain(self):
        count = 1100
        aliases = ['typedef int T0;']+['typedef T'+str(i-1)+' T'+str(i)+';' for i in range(1, count)]
        source = self.source('long-aliases.ppc', '\n'.join(aliases)+
            '\nstruct Value {} case { T'+str(count-1)+' number; };\nint main(void){return 0;}\n')
        self.analyze(source, extra=['--prepare'])
        self.assertEqual(count, len(self.report()['generalizations'][0]['type_dependencies']['nodes']))
        run(self.compile_prepared())

    def test_prepare_multifile_case_enum_and_preserve_originals(self):
        files, header = self.prepare_fixture()
        before = {path: path.read_bytes() for path in [*files, header]}
        original = self.root/'original'
        run(options.compiler, *files, '-o', original)
        self.analyze(*files, extra=['--prepare'])
        report = self.report()
        self.assertEqual('prepared', report['stage'])
        self.assertEqual(['Choice', 'Value'], report['preparation']['closed_types'])
        self.assertEqual(6, len(report['preparation']['moves']))
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        for move in report['preparation']['moves']:
            text = (self.output/move['prepared_file']).read_text()
            self.assertIn('ppc-const:', text[move['prepared_start']:move['prepared_end']])
            self.assertTrue((self.output/move['header']).exists())
        exe = self.compile_prepared()
        self.assertEqual(run(original).stdout, run(exe).stdout)
        # A prepared header now supports the compiler's existing ICE behavior.
        copied_header = next(row['prepared_file'] for row in report['preparation']['files'] if row['original'] == str(header))
        probe = self.source('probe.c', '#include "'+str(self.output/copied_header)+'"\n'
                            'enum { N = get_spec_size(Value), R = get_subtype_index(Value.real) };\n'
                            'int probe(void) { return N + R; }\n')
        run(options.compiler, '-S', probe, '-o', self.root/'probe.s')

    def test_prepared_copy_builds_without_original_tree(self):
        files, _ = self.prepare_fixture()
        self.analyze(*files, extra=['--prepare'])
        (self.root/'project').rename(self.root/'original-hidden')
        self.assertEqual('prepared fixture OK\n', run(self.compile_prepared()).stdout)

    def test_prepare_preserves_file_line_counter_and_inline_neighbors(self):
        header = self.source('headers.pph', '#ifndef FILE_LINES\n#define FILE_LINES\n'
                             'static const char *header_file = __FILE__;\n'
                             'static int header_line = __LINE__;\n#endif\n')
        source = self.source('locations.ppc', '''#include "headers.pph"
int strcmp(const char *, const char *);
int before = __LINE__; typedef struct Kind {} enum { one } Kind; int after = __LINE__;
int count0 = __COUNTER__;
Kind + { two };
int count1 = __COUNTER__;
#define HERE() __LINE__
int line = HERE();
int main(void) {
  return before != 3 || after != 3 || line != 8 || count0 != 0 || count1 != 1 ||
    header_line != 4 || strcmp(header_file, HEADER_FILE) || strcmp(__FILE__, SOURCE_FILE);
}
''')
        flags = ['-DHEADER_FILE='+json.dumps(str(header)), '-DSOURCE_FILE='+json.dumps(str(source))]
        self.analyze(source, extra=['--prepare', *flags])
        run(self.compile_prepared())

    def test_prepare_duplicate_basenames_and_per_unit_flags(self):
        self.source('a/types.pph', 'typedef struct A {} enum { one } A;\n')
        self.source('b/types.pph', 'typedef struct B {} enum { two } B;\n')
        self.source('a/same.ppc', '#include "types.pph"\nstatic int helper(void){return VALUE;}\nint first(void){return helper();}\n')
        self.source('b/same.ppc', '#include "types.pph"\nstatic int helper(void){return VALUE;}\nint second(void){return helper();}\n')
        self.source('main.c', 'int first(void); int second(void); int main(void){return first()!=3 || second()!=7;}\n')
        project = self.source('project.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='same.ppc', directory='a', arguments=['-DVALUE=3']),
            dict(file='same.ppc', directory='b', arguments=['-DVALUE=7']), dict(file='main.c')])))
        self.analyze(extra=['--project', project, '--prepare'])
        prep = self.report()['preparation']
        self.assertEqual(3, len({u['file'] for u in prep['units']}))
        self.assertEqual(5, len({f['prepared_file'] for f in prep['files']}))
        run(self.compile_prepared())

    def test_prepare_forced_include(self):
        self.source('forced.pph', 'typedef enum { FIRST_CODE=5, NEXT_CODE } Code;\ntypedef struct Forced { Code code; int data[3]; } enum { first } Forced;\n')
        self.source('forced.ppc', 'Forced + { second }; int main(void){Forced.first f; f.code=NEXT_CODE; f.data[2]=3; return get_spec_size(Forced)!=3 || f.data[2]!=3 || f.code!=6;}\n')
        project = self.source('forced.json', json.dumps(dict(schema='ppchibicc.source-project.v1', units=[
            dict(file='forced.ppc', arguments=['-include', 'forced.pph'])])))
        self.analyze(extra=['--project', project, '--prepare'])
        run(self.compile_prepared())
        self.assertTrue(self.report()['preparation']['units'][0]['array_bound_checks'])
        self.assertEqual(2, len(self.report()['preparation']['units'][0]['enum_value_checks']))

    def test_prepare_crlf_multiline_and_nested_comments(self):
        source = self.source('comments.ppc', '')
        source.write_bytes(b'typedef struct Item {} enum { /* already commented */ first, \\\r\nsecond } Item;\r\n'
                           b'int main(void){return get_spec_size(Item)!=3;}\r\n')
        before = source.read_bytes()
        self.analyze(source, extra=['--prepare'])
        run(self.compile_prepared())
        self.assertEqual(before, source.read_bytes())
        text = (self.output/self.mapping()['units'][0]['planned_file']).read_text()
        self.assertIn('[ppc-const: continuation]', text)
        self.assertIn('/* already commented */', text)

    def test_prepare_cmake_and_make_builds_and_regenerates(self):
        files, _ = self.prepare_fixture()
        self.analyze(*files, extra=['--prepare'])
        build = self.root/'cmake build'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('prepared fixture OK\n', run(build/'program').stdout)
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        self.assertEqual('prepared fixture OK\n', run((self.output/program).resolve()).stdout)
        self.analyze(*files, extra=['--prepare'])
        run(options.cmake, '--build', build)
        run('make', '-C', self.output)
        run((self.output/program).resolve())
        self.assertTrue(all(not p.is_dir() for p in self.output.iterdir()))

    def test_prepare_cpp_payload_paths_are_literal_in_make_and_cmake(self):
        self.output = self.root/"prepared space'"
        source = self.source("source $(literal)/literal.ppc", 'struct Kind {} enum { one };\n'
            'int strcmp(const char*,const char*); int main(void){return strcmp(MESSAGE,"literal $() quote\'");}\n')
        self.analyze(source, extra=['--prepare', '-DMESSAGE="literal $() quote\'"'])
        run('make', '-C', self.output)
        program = run('make', '-s', '-C', self.output, 'ppc-prepared-print-program').stdout.strip()
        run((self.output/program).resolve())
        build = self.root/'literal-build'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        run(build/'program')
        self.assertFalse((self.root/'literal').exists())
        intact = {p.name: p.read_bytes() for p in self.output.iterdir()}
        self.output = self.root/"prepared $(literal)"
        result = self.analyze(source, extra=['--prepare'], expected=2)
        self.assertIn('paths must not contain $', result.stderr)
        self.assertFalse(self.output.exists())
        self.assertEqual(intact, {p.name: p.read_bytes() for p in (self.root/"prepared space'").iterdir()})

    def test_prepare_rejects_macro_mismatch_and_unsupported_shapes(self):
        good = self.source('good.ppc', 'struct Good {} enum { one };\n')
        self.analyze(good)
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        for text in [
                'struct Array {} case { int a[]; };\n',
                'struct Opaque; int f<struct Opaque *x>(void);\n',
                '#if 0\nstruct Macro {} enum { one };\n#endif\n#define DECL struct Macro {} enum { one };\nDECL\n',
                'struct Good {} enum {\n#define OTHER 1\none };\n',
                '#define HEADER "none.h"\n#if 0\n#include HEADER\n#endif\nstruct Good {} enum { one };\n',
                'struct Good {} enum { one };\nint main(void){return nonexistent;}\n',
                'struct Good {} enum { one };\nchar *file = __BASE_FILE__;\n']:
            source = self.source('unsupported.ppc', text)
            supplied = [source, good] if 'Opaque' in text else [source]
            # The opaque tag is associated with an actual selected definition.
            if 'Opaque' in text:
                good.write_text('struct Opaque {} enum { one };\n')
            self.analyze(*supplied, extra=['--prepare'], expected=2)
            self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_prepare_project_can_be_analyzed_again(self):
        files, _ = self.prepare_fixture()
        self.analyze(*files, extra=['--prepare'])
        other = self.root/'reanalyzed'
        run(sys.executable, self.tool, '--project', self.output/'prepared-project.json', '--out', other)
        report = json.loads((other/'report.json').read_text())
        self.assertEqual(2, report['summary']['already-closed'])

    def llvm_environment(self):
        env = dict(os.environ)
        paths = {}
        for key, command in [('AS', 'llvm-as'), ('OPT', 'opt'), ('LINK', 'llvm-link'), ('LLC', 'llc')]:
            path = env.get('PPCHIBICC_LLVM_'+key) or shutil.which(command)
            if not path or not Path(path).is_file():
                self.skipTest('matching LLVM tools are not installed')
            paths[key] = path
        majors = [re.search(r'LLVM version (\d+)\.', run(path, '--version').stdout) for path in paths.values()]
        if any(m is None for m in majors) or len({m[1] for m in majors}) != 1 or int(majors[0][1]) < 19:
            self.skipTest('matching LLVM 19+ tools are required')
        env.update({'PPCHIBICC_LLVM_'+key: path for key, path in paths.items()})
        return env

    def test_prepare_named_types_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_named_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('named-'+mode, flags, env)
                self.assertEqual('named types OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['measure'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_fixed_arrays_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_array_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('arrays-'+mode, flags, env)
                self.assertEqual('fixed arrays OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['total'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_recursive_types_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_recursive_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('recursive-'+mode, flags, env)
                self.assertEqual('recursive types OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['measure'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_c_enums_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_enum_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('c-enums-'+mode, flags, env)
                self.assertEqual('C enums OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['code'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_enum_array_bounds_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_enum_array_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('enum-arrays-'+mode, flags, env)
                self.assertEqual('enum array bounds OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['total'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_integer_expressions_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_expression_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('expressions-'+mode, flags, env)
                self.assertEqual('integer expressions OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['total'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_conditional_expressions_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_conditional_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('conditionals-'+mode, flags, env)
                self.assertEqual('conditional expressions OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['total'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_integer_casts_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_cast_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('casts-'+mode, flags, env)
                self.assertEqual('integer casts OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['total'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])

    def test_prepare_nullptr_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_pointer_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('pointer-'+mode, flags, env)
                self.assertEqual('nullptr source closure OK\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['value'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])
        build = self.root/'pointer-closed-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPC_PREPARED_CLOSED=ON', env=env)
        run(options.cmake, '--build', build, env=env)
        self.assertEqual('nullptr source closure OK\n', run(build/'program').stdout)

    def test_prepare_sized_union_with_llvm_and_static_tables(self):
        env = self.llvm_environment()
        files, _ = self.prepare_union_fixture()
        self.analyze(*files, extra=['--prepare'])
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            with self.subTest(mode=mode):
                exe = self.compile_prepared('union-'+mode, flags, env)
                self.assertEqual('union const source closure OK: size=24 align=8\n', run(exe).stdout)
                if mode == 'closed':
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['value'], report['selected_families'])
                    self.assertTrue(report['optimization_applied'])
        build = self.root/'union-closed-cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPC_PREPARED_CLOSED=ON', env=env)
        run(options.cmake, '--build', build, env=env)
        self.assertEqual('union const source closure OK: size=24 align=8\n', run(build/'program').stdout)

    def test_prepare_static_tables_with_existing_llvm_pass(self):
        env = self.llvm_environment()
        files, _ = self.prepare_fixture()
        self.analyze(*files, extra=['--prepare'])
        exe = self.compile_prepared('llvm-static', ['--closed-program', '-O2'], env)
        self.assertEqual('prepared fixture OK\n', run(exe).stdout)
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual(['choose', 'read_value'], report['selected_families'])
        self.assertTrue(report['optimization_applied'])
        build = self.root/'closed cmake'
        run(options.cmake, '-S', self.output, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPC_PREPARED_CLOSED=ON', env=env)
        run(options.cmake, '--build', build, env=env)
        run(build/'program')

    def test_one_file_scalar_case_and_enum(self):
        source = self.source('main.ppc', '''
typedef struct Value { int field; } case { int integer; } Value;
Value + { double real; void empty, another; };
struct Color {} enum { red, green };
struct Color + { blue };
''')
        before = source.read_bytes()
        self.analyze(source)
        self.assertEqual(before, source.read_bytes())
        report = self.report()
        self.assertEqual({'candidate': 2, 'already-closed': 0, 'blocked': 0}, report['summary'])
        value, color = report['generalizations']
        self.assertEqual(['void', 'integer', 'real', 'empty', 'another'],
                         [item['name'] for item in value['proposed_indices']])
        self.assertEqual([0, 1, 2, 3], [item['index'] for item in color['proposed_indices']])
        for group in report['generalizations']:
            for observation in group['observations']:
                origin = observation['origin']
                self.assertEqual(str(source), origin['file'])
                self.assertTrue(before.decode()[origin['start']:origin['end']].rstrip().endswith(';'))
        mapping = self.mapping()
        self.assertEqual('analysis', mapping['stage'])
        self.assertFalse(mapping['source_root_rewritten'])
        self.assertEqual(hashlib.sha256(before).hexdigest(), mapping['units'][0]['sha256'])
        pp = self.output/mapping['units'][0]['preprocessed_file']
        self.assertEqual(hashlib.sha256(pp.read_bytes()).hexdigest(), mapping['units'][0]['preprocessed_sha256'])
        self.assertFalse((self.output/mapping['units'][0]['planned_file']).exists())

    def test_headers_extensions_and_forward_aliases(self):
        header = self.source('types.pph', 'typedef struct Choice {} enum { first } Choice;\n')
        first = self.source('first.ppc', '#include "types.pph"\n')
        second = self.source('second.c', '#include "types.pph"\nChoice + { second };\n')
        self.analyze(first, second)
        group = self.report()['generalizations'][0]
        self.assertEqual('candidate', group['status'])
        self.assertEqual(['void', 'first', 'second'], [x['name'] for x in group['proposed_indices']])
        self.assertEqual(str(header), group['observations'][0]['origin']['file'])
        second.write_text('typedef struct Choice Choice;\ntypedef Choice Other;\nOther + { second };\n')
        self.analyze(first, second)
        self.assertEqual('candidate', self.report()['generalizations'][0]['status'])
        self.assertEqual(['Choice', 'Other'], self.report()['generalizations'][0]['aliases'])

    def test_utf8_comments_and_crlf_keep_original_character_offsets(self):
        source = self.source('unicode.ppc', '')
        text = '// Комментарий\r\nstruct Text {} enum { one, \\\r\ntwo };\r\n'
        source.write_bytes(text.encode('utf-8'))
        self.analyze(source)
        origin = self.report()['generalizations'][0]['observations'][0]['origin']
        self.assertEqual((2, 3), (origin['line'], origin['end_line']))
        self.assertEqual('struct Text {} enum { one, \\\r\ntwo };', text[origin['start']:origin['end']])
        self.assertEqual(text.encode('utf-8'), source.read_bytes())

    def test_json_relative_directories_and_per_unit_arguments(self):
        self.source('one/same.ppc', 'struct One {} enum { ROOT };\n')
        self.source('two/same.ppc', 'struct Two {} enum { ROOT };\n')
        project = self.source('config/project.json', json.dumps(dict(
            schema='ppchibicc.source-project.v1', target='example', output='../json-output',
            units=[dict(file='same.ppc', directory='../one', arguments=['-DROOT=first']),
                   dict(file='same.ppc', directory='../two', arguments=['-DROOT=second'])])))
        result = run(sys.executable, self.tool, '--project', project, '--compiler', options.compiler, cwd='/tmp')
        self.assertIn('2 units', result.stdout)
        output = self.root/'json-output'
        mapping = json.loads((output/'source-map.json').read_text())
        self.assertEqual(2, len({unit['planned_file'] for unit in mapping['units']}))
        report = json.loads((output/'report.json').read_text())
        self.assertEqual(['first', 'second'], [g['proposed_indices'][1]['name'] for g in report['generalizations']])
        # The names come from macros; their physical declarations are not
        # automatically safe editing locations.
        self.assertEqual(2, report['summary']['blocked'])

    def test_one_file_with_different_defines_has_distinct_units(self):
        self.source('variant.ppc', '''
#ifdef FIRST
struct First {} enum { one };
#else
struct Second {} enum { two };
#endif
''')
        project = self.source('project.json', json.dumps(dict(schema='ppchibicc.source-project.v1',
            units=[dict(file='variant.ppc', arguments=['-DFIRST']), dict(file='variant.ppc', arguments=[])])))
        self.analyze(extra=['--project', project])
        self.assertEqual(2, len({unit['id'] for unit in self.mapping()['units']}))
        self.assertEqual({'First', 'Second'}, {g['name'] for g in self.report()['generalizations']})

    def test_exact_duplicate_inputs_coalesce(self):
        source = self.source('same.ppc', 'struct Same {} enum { one };\n')
        self.analyze(source, source)
        self.assertEqual(1, len(self.mapping()['units']))

    def test_conditionals_comments_and_strings(self):
        source = self.source('conditional.ppc', '''
// struct Fake {} enum { bad };
const char *message = "struct AlsoFake {} case {void bad;};";
#if ENABLED
struct Active {} enum { yes };
#else
struct Inactive {} enum { no };
#endif
''')
        self.analyze(source, extra=['-DENABLED=1'])
        self.assertEqual(['Active'], [g['name'] for g in self.report()['generalizations']])
        self.assertEqual('candidate', self.report()['generalizations'][0]['status'])

    def test_macro_generated_definition_is_observed_but_not_rewrite_ready(self):
        source = self.source('macro.ppc', '#define DECL struct Macro {} enum { one };\nDECL\n')
        self.analyze(source)
        group = self.report()['generalizations'][0]
        self.assertEqual('Macro', group['name'])
        self.assertEqual('blocked', group['status'])
        self.assertIsNone(group['observations'][0]['origin'])

    def test_spliced_line_comment_and_physical_locations(self):
        source = self.source('spliced.ppc', '// hidden \\\nstruct Hidden {} enum { one };\n'
                             'struct Visible {} enum { two, \\\nthree };\n')
        self.analyze(source)
        group = self.report()['generalizations'][0]
        self.assertEqual('Visible', group['name'])
        self.assertEqual('candidate', group['status'])
        origin = group['observations'][0]['origin']
        self.assertEqual(3, origin['line'])
        self.assertEqual(4, origin['end_line'])
        self.assertIn('\\\n', source.read_text()[origin['start']:origin['end']])

    def test_macro_expansion_cannot_borrow_origin_from_spliced_comment(self):
        source = self.source('wrong-origin.ppc', '// hidden \\\nstruct Macro {} enum { one };\n'
                             '#define DECL struct Macro {} enum { one };\nDECL\n')
        self.analyze(source)
        group = self.report()['generalizations'][0]
        self.assertEqual('blocked', group['status'])
        self.assertIsNone(group['observations'][0]['origin'])

    def test_ambiguous_conditional_origins_block_relocation(self):
        source = self.source('ambiguous.ppc', '#if PICK\nstruct Same {} enum { one };\n'
                             '#else\nstruct Same {} enum { one };\n#endif\n')
        self.analyze(source, extra=['-DPICK=1'])
        self.assertEqual('blocked', self.report()['generalizations'][0]['status'])

    def test_default_and_already_closed(self):
        source = self.source('closed.ppc', 'struct Closed {} case { default void origin; int value; } const;\n')
        self.analyze(source)
        group = self.report()['generalizations'][0]
        self.assertEqual('already-closed', group['status'])
        self.assertEqual('origin', group['proposed_indices'][0]['name'])
        other = self.source('other.ppc', 'struct Closed {} case { int value; } const;\n')
        self.analyze(source, other, expected=1)
        self.assertIn('zero specialization descriptions disagree', str(self.report()['diagnostics']))

    def test_missing_definition_and_const_extension_are_diagnostics(self):
        source = self.source('missing.ppc', 'Unknown + { int value; };\n')
        self.analyze(source, expected=1)
        self.assertEqual('unresolved-extension', self.report()['diagnostics'][0]['code'])
        source.write_text('struct Closed {} enum { one } const;\nstruct Closed + { two };\n')
        self.analyze(source, expected=1)
        self.assertEqual('blocked', self.report()['generalizations'][0]['status'])

    def test_conflicting_forms_and_duplicate_specializations(self):
        first = self.source('first.ppc', 'struct Same {} enum { one };\n')
        second = self.source('second.ppc', 'struct Same {} case { void one; };\n')
        self.analyze(first, second, expected=1)
        self.assertIn('forms disagree', str(self.report()['diagnostics']))
        second.write_text('struct Other {} enum { two };\nstruct Other + { two };\n')
        self.analyze(second, expected=1)
        self.assertIn('repeats within one', str(self.report()['diagnostics']))

    def test_complex_and_out_of_scope_types_remain_visible(self):
        source = self.source('complex.ppc', '''
struct Payload { int x; };
struct Named {} case { struct Payload value; };
struct Array {} case { int values[3]; };
struct Sized {} union sizeof(16) { int value; };
struct OpenUnion {} union { int value; };
void function(void) { struct Local {} enum { one }; }
''')
        self.analyze(source)
        groups = self.report()['generalizations']
        self.assertEqual({'Named', 'Array', 'Sized', 'OpenUnion', 'Local'}, {g['name'] for g in groups})
        self.assertTrue(all(g['status'] == 'candidate' for g in groups if g['name'] in {'Named', 'Array', 'Sized'}))
        self.assertTrue(all(g['status'] == 'blocked' for g in groups if g['name'] not in {'Named', 'Array', 'Sized'}))
        self.assertIsNone(next(g for g in groups if g['name'] == 'OpenUnion')['proposed_indices'])

    def test_attributed_definition_is_never_silently_omitted(self):
        source = self.source('attribute.ppc', 'struct __attribute__((packed)) Packed {} case { int x; };\n')
        self.analyze(source)
        self.assertEqual(1, len(self.report()['generalizations']))
        self.assertEqual('blocked', self.report()['generalizations'][0]['status'])

    def test_same_header_reached_twice_does_not_duplicate_specializations(self):
        self.source('types.pph', '#ifndef TYPES\n#define TYPES\nstruct Same {} enum { one };\n#endif\n')
        first = self.source('first.ppc', '#include "types.pph"\n#include "types.pph"\n')
        second = self.source('second.ppc', '#include "types.pph"\n')
        self.analyze(first, second)
        self.assertEqual('candidate', self.report()['generalizations'][0]['status'])
        self.assertEqual(2, len(self.report()['generalizations'][0]['observations']))

    def test_spaces_quotes_dollars_and_colons_are_literal_paths(self):
        folder = self.root/"space quote' $(literal)"
        folder.mkdir()
        self.source(str(folder/'types.pph'), 'struct Literal {} enum { one };\n')
        source = self.source(str(folder/'main:source.ppc'), '#include "types.pph"\n')
        self.analyze(source)
        self.assertEqual('candidate', self.report()['generalizations'][0]['status'])
        self.assertEqual(str(source), self.mapping()['units'][0]['file'])

    def test_project_validation_and_non_compile_arguments(self):
        source = self.source('valid.ppc', 'struct Valid {} enum { one };\n')
        for project in [[], {}, dict(schema='wrong', units=[]),
                        dict(schema='ppchibicc.source-project.v1', units=[], unknown=True),
                        dict(schema='ppchibicc.source-project.v1', units=[dict(file='valid.ppc', arguments='-Iinclude')]),
                        dict(schema='ppchibicc.source-project.v1', units=[dict(file='valid.ppc', arguments=['-o', 'bad'])]),
                        dict(schema='ppchibicc.source-project.v1', units=[dict(file='valid.ppc', arguments=['-I'])])]:
            path = self.source('invalid.json', json.dumps(project))
            self.analyze(extra=['--project', path], expected=2)
        header = self.source('header.pph', source.read_text())
        self.analyze(header, expected=2)
        self.analyze(extra=['--project', path, '-DYES'], expected=2)
        self.assertFalse(self.output.exists())

    def test_reruns_are_deterministic_and_preserve_inputs(self):
        source = self.source('repeat.ppc', 'struct Repeat {} enum { one };\n')
        self.analyze(source)
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        self.analyze(source)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        source.write_text('struct Repeat {} enum { one, two };\n')
        self.analyze(source)
        self.assertEqual(3, len(self.report()['generalizations'][0]['proposed_indices']))

    def test_failure_preserves_existing_output_and_unknown_files(self):
        source = self.source('preserve.ppc', 'struct Preserved {} enum { one };\n')
        self.analyze(source)
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        source.write_text('#error preprocessing failed\n')
        self.analyze(source, expected=2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        source.write_text('struct Preserved {} enum { one };\n')
        (self.output/'notes.txt').write_text('user notes')
        self.analyze(source, expected=2)
        self.assertEqual('user notes', (self.output/'notes.txt').read_text())
        (self.output/'notes.txt').unlink()
        (self.output/'report.json').write_text('edited report')
        self.analyze(source, expected=2)
        self.assertEqual('edited report', (self.output/'report.json').read_text())

    def test_output_may_not_contain_sources_or_headers(self):
        self.source('original/types.pph', 'struct Type {} enum { one };\n')
        source = self.source('main.ppc', '#include "original/types.pph"\n')
        self.output = self.root/'original'
        self.analyze(source, expected=2)
        self.assertEqual(['types.pph'], [p.name for p in self.output.iterdir()])

    def test_example_is_valid_for_the_main_compiler(self):
        example = options.source_dir/'examples/source-close'
        executable = self.root/'program'
        run(options.compiler, example/'main.ppc', example/'extra.ppc', '-o', executable)
        run(executable)
        self.analyze(extra=['--project', example/'project.json'])
        self.assertEqual(2, self.report()['summary']['candidate'])
        self.analyze(extra=['--project', example/'project.json', '--prepare'])
        run(self.compile_prepared('example-prepared'))

    def test_installed_tool_and_compiler_can_be_relocated(self):
        if options.build_dir is None:
            self.skipTest('installation is checked by the CMake target')
        prefix, moved = self.root/'installed', self.root/'relocated installation'
        run(options.cmake, '--install', options.build_dir, '--prefix', prefix)
        self.assertTrue((prefix/'bin/ppc-const').is_file())
        self.assertFalse((prefix/'bin/ppc-close-src').exists())
        prefix.rename(moved)
        source = self.source('installed.ppc', 'struct Installed {} enum { one };\n')
        self.analyze(source, tool=moved/'bin/ppc-const-old', compiler=False,
                     extra=['--compiler', moved/'bin/ppchibicc', '--prepare'])
        self.assertEqual('candidate', self.report()['generalizations'][0]['status'])
        self.assertEqual('prepared', self.report()['stage'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-dir', required=True, type=Path)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--cmake', required=True, type=Path)
    parser.add_argument('--build-dir', type=Path)
    options = parser.parse_args()
    options.source_dir = options.source_dir.resolve()
    options.compiler = options.compiler.resolve()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
