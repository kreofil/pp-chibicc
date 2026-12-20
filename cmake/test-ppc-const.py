#!/usr/bin/env python3
"""End-to-end checks for the explicit-file source transformer."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


def run(*args, expected=0, cwd=None, env=None):
    result = subprocess.run(list(map(str, args)), cwd=cwd, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if result.returncode != expected:
        raise AssertionError(str(args)+'\n'+result.stdout+result.stderr)
    return result


class ConstTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ppc-const-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root/'copied'
        self.tool = options.source_dir/'tools/ppc-const'

    def source(self, name, text):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        return path

    def prepare(self, *files, extra=(), expected=0, env=None):
        return run(sys.executable, self.tool, *files, '--out', self.output,
                   *extra, expected=expected, env=env)

    def fixture(self):
        original = self.root/'example'
        shutil.copytree(options.source_dir/'examples/ppc-const', original)
        self.prepare(extra=['--files-from', original/'files.txt'])
        return original

    def compile_example(self, example, name, flags=(), env=None, original=False):
        source = example/'original' if original else self.output
        executable = self.root/name
        run(options.compiler, *flags, '-I'+str(example/'original/include'),
            source/'src/main.ppc', source/'src/extra.ppc', example/'original/common/scale.c',
            '-o', executable, env=env)
        return run(executable).stdout

    def test_explicit_copy_preserves_originals_and_includes(self):
        example = self.root/'example'
        shutil.copytree(options.source_dir/'examples/ppc-const', example)
        before = {p.relative_to(example): p.read_bytes() for p in example.rglob('*') if p.is_file()}
        self.prepare(extra=['--files-from', example/'files.txt'])
        self.assertEqual({'include/figures.pph', 'include/ppc-const-Figure.pph',
                          'src/main.ppc', 'src/extra.ppc'},
                         {p.relative_to(self.output).as_posix() for p in self.output.rglob('*') if p.is_file()})
        for name, data in before.items():
            self.assertEqual(data, (example/name).read_bytes())
        for name in ('include/figures.pph', 'src/main.ppc', 'src/extra.ppc'):
            old = (example/'original'/name).read_text()
            new = (self.output/name).read_text()
            for directive in re.findall(r'^#include[^\n]*', old, re.M):
                self.assertIn(directive, new)
        generated = (self.output/'include/ppc-const-Figure.pph').read_text()
        self.assertIn('} const;', generated)
        self.assertNotIn('sizeof', generated)
        self.assertIn('Triangle trian; long number; void empty;', generated)
        self.assertIn('//| FigureAlias +', (self.output/'src/extra.ppc').read_text())
        self.assertIn('size=48 align=16', self.compile_example(example, 'before', original=True))
        self.assertIn('size=24 align=8', self.compile_example(example, 'after'))

    def test_list_paths_spaces_and_no_compiler_dependency(self):
        header = self.source('a project/inc/types header.pph', '''#if !defined(TYPES_HEADER) // guard
#define TYPES_HEADER 1
typedef struct Color {} enum { red, } Color;
#endif
''')
        main = self.source('a project/src/main file.ppc', '''#include "../inc/types header.pph"
Color + { green, blue, };
int main(void) { return get_spec_size(Color)!=4; }
''')
        listing = self.source('lists/files.txt', '\ufeff# Explicit inputs\n\n../a project/inc/types header.pph\n../a project/src/main file.ppc\n')
        env = dict(os.environ, PATH='')
        self.prepare(extra=['--files-from', listing], env=env)
        self.assertTrue((self.output/'inc/types header.pph').is_file())
        self.assertTrue((self.output/'src/main file.ppc').is_file())
        executable = self.root/'spaces'
        run(options.compiler, self.output/'src/main file.ppc', '-o', executable)
        run(executable)
        self.assertTrue(header.exists() and main.exists())

    def test_opaque_fields_all_forms_and_literal_braces(self):
        source = self.source('opaque.ppc', '''int plus(int x) { return x+1; }
typedef struct Case { char label[sizeof(int)+1]; } case {
 /* keep { this } comment */ struct { int a[2]; } pair;
 int (*callback)(int);
} Case;
Case + { int matrix[2][3]; };
struct Color {} enum { red /* comment */, };
struct Color + { green, blue, };
typedef struct Pointer {} nullptr { int *number; } Pointer;
typedef Pointer Alias; Alias + { char *text; };
typedef struct Union {} union sizeof(64,32) { long number; } Union;
Union + { double real; };
struct Already {} union sizeof(64,32) { long number; } const;
typedef const struct Qualified {} case { int value; } Qualified;
typedef struct __attribute__((packed)) Packed {} case { int value; } Packed;
int main(void) {
 char *s="struct Fake {} case { void tag; };";
 Case.callback c; c.callback=plus; c.label[0]=5;
 Case.matrix m; m.matrix[1][2]=7;
 Pointer p=nullptr;
 return c.callback(2)!=3 || c.label[0]!=5 || m.matrix[1][2]!=7 || p.void!=nullptr ||
   sizeof(Union)!=16 || sizeof(struct Already)!=16 || get_spec_size(Pointer)!=3 ||
   get_spec_size(struct Color)!=4 || !s;
}
''')
        self.prepare(source)
        headers = {p.name for p in self.output.glob('*.pph')}
        self.assertEqual({'ppc-const-Case.pph', 'ppc-const-Color.pph', 'ppc-const-Pointer.pph',
                          'ppc-const-Union.pph', 'ppc-const-Already.pph',
                          'ppc-const-Qualified.pph', 'ppc-const-Packed.pph'}, headers)
        self.assertIn('struct { int a[2]; } pair;', (self.output/'ppc-const-Case.pph').read_text())
        self.assertIn('int (*callback)(int);', (self.output/'ppc-const-Case.pph').read_text())
        executable = self.root/'opaque'
        run(options.compiler, self.output/source.name, '-o', executable)
        run(executable)

    def test_globs_in_lists_and_cli_preserve_selection_order(self):
        project = self.root/'a [project]'
        header = self.source('a [project]/inc/colors.pph', '''#ifndef COLORS_H
#define COLORS_H
typedef struct Color {} enum { red } Color;
#endif
''')
        alpha = self.source('a [project]/src/alpha.ppc', '''#include "../inc/colors.pph"
Color + { green };
''')
        beta = self.source('a [project]/src/beta.ppc', '''#include "../inc/colors.pph"
Color + { blue };
''')
        main = self.source('a [project]/src/main.c', '''#include "../inc/colors.pph"
int main(void) { return get_spec_size(Color)!=4; }
''')
        extra = self.source('a [project]/src/deeper/extra.ppc', 'int extra;\n')
        literal = self.source('a [project]/inc/literal[1].h', 'typedef int Count;\n')
        listing = self.source('a [project]/lists/files.txt',
                              '../inc/*.pph\n../src/*.ppc\n../src/main.c\n../src/alpha.ppc\n')
        result = self.prepare(alpha, extra=['--files-from', listing])
        self.assertIn('4 files copied', result.stdout)
        self.assertEqual({'inc/colors.pph', 'inc/ppc-const-Color.pph',
                          'src/alpha.ppc', 'src/beta.ppc', 'src/main.c'},
                         {p.relative_to(self.output).as_posix() for p in self.output.rglob('*') if p.is_file()})
        generated = (self.output/'inc/ppc-const-Color.pph').read_text()
        self.assertLess(generated.index('red'), generated.index('green'))
        self.assertLess(generated.index('green'), generated.index('blue'))
        cli = self.root/'cli-output'
        run(sys.executable, self.tool, 'inc/*.pph', 'src/[ab]*.ppc', 'src/?lpha.ppc', 'src/main.c',
            '--out', cli, cwd=project)
        self.assertEqual(generated, (cli/'inc/ppc-const-Color.pph').read_text())
        executable = self.root/'glob-program'
        run(options.compiler, *sorted((cli/'src').glob('*.ppc')), cli/'src/main.c', '-o', executable)
        run(executable)
        recursive = self.root/'recursive-output'
        run(sys.executable, self.tool, 'inc/*.pph', 'src/**/*.ppc', 'src/main.c', 'inc/literal[1].h',
            '--out', recursive, cwd=project)
        self.assertEqual(extra.read_bytes(), (recursive/'src/deeper/extra.ppc').read_bytes())
        self.assertEqual(literal.read_bytes(), (recursive/'inc/literal[1].h').read_bytes())
        for path in (header, alpha, beta, main):
            self.assertTrue(path.is_file())

    def test_unmatched_globs_fail_and_directory_matches_are_ignored(self):
        source = self.source('selected/a.c', 'int a;\n')
        directory = self.root/'selected/dir.c'
        directory.mkdir()
        result = self.prepare(source, self.root/'selected/*.ppc', expected=1)
        self.assertIn('pattern matches no files', result.stderr)
        self.assertFalse(self.output.exists())
        self.prepare(self.root/'selected/*.c')
        self.assertEqual([source.name], [p.name for p in self.output.iterdir()])
        self.assertEqual(source.read_bytes(), (self.output/source.name).read_bytes())

    def test_ordinary_crlf_file_is_byte_identical(self):
        source = self.source('ordinary.c', '// struct Fake {} case {};\r\nchar *s="{ }";\r\nint x;\r\n')
        self.prepare(source)
        self.assertEqual(source.read_bytes(), (self.output/source.name).read_bytes())
        self.assertEqual([source.name], [p.name for p in self.output.iterdir()])

    def test_specialization_type_headers_remain_visible(self):
        family = self.source('inc/figure.h', '''#ifndef FIGURE_H
#define FIGURE_H
typedef struct Figure {} case {} Figure;
#endif
''')
        rectangle = self.source('types/rectangle.h', '''#ifndef RECTANGLE_H
#define RECTANGLE_H
typedef struct Rectangle { int x, y; } Rectangle;
#endif
''')
        aliases = self.source('types/aliases.h', '''#ifndef ALIASES_H
#define ALIASES_H
#include "rectangle.h"
typedef Rectangle Rect;
#endif
''')
        triangle = self.source('types/triangle.h', '''#ifndef TRIANGLE_H
#define TRIANGLE_H
typedef struct { int a, b, c; } Triangle;
#endif
''')
        circle = self.source('types/circle.h', '''#ifndef CIRCLE_H
#define CIRCLE_H
struct Circle { int r; };
#endif
''')
        unrelated = self.source('types/unrelated.h', '''#error unrelated header must not be included
typedef int (*UnusedCallback)(int);
''')
        extensions = []
        for name, payload in [('rectangle', 'Rect rect;'), ('triangle', 'Triangle trian;'),
                              ('circle', 'struct Circle *circ;')]:
            dependency = 'aliases' if name == 'rectangle' else name
            extensions.append(self.source('ext/'+name+'.h',
                '#ifndef EXT_'+name+'\n#define EXT_'+name+'\n#include "../inc/figure.h"\n'
                '#include "../types/'+dependency+'.h"\nstruct Figure + { '+payload+' };\n#endif\n'))
        main = self.source('main.c', '''#include "inc/figure.h"
#include "ext/rectangle.h"
#include "ext/triangle.h"
#include "ext/circle.h"
int value<Figure *f>(void);
int main(void) {
  Figure.rect r; r.rect.x=7; r.rect.y=4;
  Figure.trian t; t.trian.a=3;
  struct Circle circle; circle.r=5;
  Figure.circ c; c.circ=&circle;
  return value<&r>()!=11 || t.trian.a!=3 || c.circ->r!=5;
}
''')
        handler = self.source('handler.c', '''#include "ext/rectangle.h"
int value<Figure *f>(void) { return -1; }
int value<Figure.rect *f>(void) { return f->rect.x+f->rect.y; }
''')
        files = [main, handler, family, *extensions, rectangle, aliases, triangle, circle, unrelated]
        before = {p: p.read_bytes() for p in files}
        original = self.root/'original-program'
        run(options.compiler, main, handler, '-o', original)
        run(original)
        self.prepare(*files)
        generated = (self.output/'inc/ppc-const-Figure.pph').read_text()
        for name in ('aliases', 'triangle', 'circle'):
            self.assertIn('#include "../types/'+name+'.h"', generated)
        self.assertNotIn('unrelated.h', generated)
        self.assertNotIn('ext/', generated)
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
            if path != family and path not in extensions:
                self.assertEqual(data, (self.output/path.relative_to(self.root)).read_bytes())
        executable = self.root/'with-type-headers'
        run(options.compiler, self.output/'main.c', self.output/'handler.c', '-o', executable)
        run(executable)

    def test_recursive_decorator_payload_keeps_both_include_orders(self):
        family = self.source('inc/figure.h', '''#ifndef FIGURE_H
#define FIGURE_H
typedef struct Figure {} case { int plain; } Figure;
typedef Figure Shape;
#endif
''')
        bridge = self.source('inc/bridge.h', '#ifndef BRIDGE_H\n#define BRIDGE_H\n#include "figure.h"\n#endif\n')
        color = self.source('types/color.h', '#ifndef COLOR_H\n#define COLOR_H\ntypedef unsigned Color;\n#endif\n')
        decorator = self.source('types/decorator.h', '''#ifndef DECORATOR_H
#define DECORATOR_H
#include "../inc/bridge.h"
#include "color.h"
typedef struct Decorator {
  Color color;
  Shape *f; // pointer back to the family, not a recursive value
} Decorator;
Figure + { Decorator decor; };
#endif
''')
        main = self.source('main.c', '''#include "inc/figure.h"
#include "types/decorator.h"
int value<Figure *f>(void);
int other(void);
int main(void) {
  Figure.plain p; p.plain=7;
  Figure.decor d; d.decor.f=&p; d.decor.color=4;
  return value<&d>()!=11 || other()!=3;
}
''')
        handler = self.source('handler.c', '''#include "types/decorator.h"
int value<Figure *f>(void) { return -1; }
int value<Figure.plain *f>(void) { return f->plain; }
int value<Figure.decor *f>(void) { return value<f->decor.f>()+f->decor.color; }
int other(void) { Figure.decor d; d.decor.color=3; return d.decor.color; }
''')
        files = [main, handler, decorator, family, bridge, color]
        before = {p: p.read_bytes() for p in files}
        original = self.root/'original'
        run(options.compiler, main, handler, '-o', original)
        run(original)
        self.prepare(*files)
        generated = (self.output/'inc/ppc-const-Figure.pph').read_text()
        self.assertLess(generated.index('typedef struct Decorator'), generated.index('struct Figure {} case'))
        self.assertIn('typedef struct Decorator Decorator;', generated)
        self.assertNotIn('#include "../types/decorator.h"', generated)
        self.assertNotIn('//| typedef struct Decorator', (self.output/'types/decorator.h').read_text())
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
            copied = (self.output/path.relative_to(self.root)).read_text()
            for directive in re.findall(r'^#include[^\n]*', data.decode(), re.M):
                self.assertIn(directive, copied)
        modes = [('native', [])]
        if all(shutil.which(name) for name in ('llvm-as', 'opt', 'llc', 'llvm-link')):
            modes += [('llvm', ['--backend=llvm', '-O2']), ('closed', ['--closed-program', '-O2'])]
        for name, flags in modes:
            with self.subTest(mode=name):
                executable = self.root/name
                run(options.compiler, *flags, self.output/'main.c', self.output/'handler.c', '-o', executable)
                run(executable)
        # Forward the alias too, preserving the complete record in its own header.
        decorator.write_text(before[decorator].decode().replace('typedef struct Decorator {',
            'typedef struct Decorator Decorator;\nstruct Decorator {').replace(
            '} Decorator;', '};\ntypedef Decorator Wrapped;').replace('Decorator decor;', 'Wrapped decor;'))
        shutil.rmtree(self.output)
        self.prepare(*files)
        self.assertIn('typedef struct Decorator Wrapped;', (self.output/'inc/ppc-const-Figure.pph').read_text())
        executable = self.root/'separate-typedef'
        run(options.compiler, self.output/'main.c', self.output/'handler.c', '-o', executable)
        run(executable)

    def test_case_payload_can_be_another_recursive_const_family(self):
        family = self.source('figure.h', '''#ifndef FIGURE_H
#define FIGURE_H
typedef struct Figure {} case { default void empty; long number; } Figure;
#endif
''')
        decorator = self.source('decorator.h', '''#ifndef DECORATOR_H
#define DECORATOR_H
#include "figure.h"
typedef struct Decorator { long color; } case { Figure figure; } const Decorator;
union Link { long number; Figure *f; };
Figure + { Decorator decor; union Link link; };
#endif
''')
        main = self.source('main.c', '''#include "figure.h"
#include "decorator.h"
#include <stdlib.h>
long value<Figure *f>(void);
long other(void);
int main(void) {
  Figure.decor *d=create_spec(Figure.decor.number);
  d->decor.color=4;
  Decorator.figure *inside=&d->decor;
  Figure.number *n=&inside->figure;
  n->number=7;
  long result=value<d>();
  free(d);
  Figure.link link; link.link.number=9;
  return result!=11 || other()!=24 || sizeof(Figure.link)!=16 ||
    __alignof__(Figure.link)!=8 || (char*)&link.link-(char*)&link!=8;
}
''')
        handler = self.source('handler.c', '''#include "decorator.h"
long value<Figure *f>(void) { return -1; }
long value<Figure.number *f>(void) { return f->number; }
long value<Figure.decor *f>(void) {
  Decorator.figure *inside=&f->decor;
  return value<&inside->figure>()+f->decor.color;
}
long other(void) { return sizeof(Figure.decor); }
''')
        files = [family, decorator, main, handler]
        before = {p: p.read_bytes() for p in files}
        original = self.root/'original'
        run(options.compiler, main, handler, '-o', original)
        run(original)
        self.prepare(*files)
        generated = (self.output/'ppc-const-Figure.pph').read_text()
        self.assertIn('typedef struct Decorator Decorator;', generated)
        self.assertIn('union Link;', generated)
        self.assertNotIn('#include "decorator.h"', generated)
        self.assertIn('case { Figure figure; } const Decorator;', (self.output/'decorator.h').read_text())
        for path, data in before.items():
            self.assertEqual(data, path.read_bytes())
        modes = [('native', [])]
        if all(shutil.which(name) for name in ('llvm-as', 'opt', 'llc', 'llvm-link')):
            modes += [('llvm', ['--backend=llvm', '-O2']), ('closed', ['--closed-program', '-O2'])]
        for name, flags in modes:
            with self.subTest(mode=name):
                executable = self.root/name
                run(options.compiler, *flags, self.output/'main.c', self.output/'handler.c', '-o', executable)
                run(executable)

    def test_unlisted_headers_are_not_discovered(self):
        self.source('types.pph', 'struct Missing {} case { int first; };\n')
        source = self.source('main.ppc', '#include "types.pph"\nstruct Missing + { int second; };\n')
        result = self.prepare(source, expected=1)
        self.assertIn('explicitly list exactly one definition file', result.stderr)
        self.assertFalse(self.output.exists())

    def test_ambiguous_configuration_and_existing_output_are_protected(self):
        for text in ['#if ENABLED\nstruct Choice {} enum { one };\n#endif\n',
                     'struct Choice {} enum {\n#if ENABLED\none\n#endif\n};\n']:
            source = self.source('conditional.ppc', text)
            result = self.prepare(source, expected=1)
            self.assertIn('select one preprocessor configuration', result.stderr)
            self.assertEqual(text, source.read_text())
            self.assertFalse(self.output.exists())
        self.output.mkdir()
        note = self.output/'user.txt'
        note.write_text('retain')
        source = self.source('good.ppc', 'struct Good {} enum { one };\n')
        self.prepare(source, expected=1)
        self.assertEqual('retain', note.read_text())

    def test_cmake_reuses_an_original_c_unit(self):
        example = self.fixture()
        build = self.root/'native-build'
        run(options.cmake, '-S', example, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPC_CONST_DIR='+str(self.output))
        run(options.cmake, '--build', build)
        self.assertIn('size=24 align=8', run(build/'ppc-const-example').stdout)
        self.assertFalse((self.output/'common/scale.c').exists())
        self.assertFalse((self.output/'include/helper.h').exists())

    def test_llvm_execution_and_closed_cmake(self):
        names = ('llvm-as', 'opt', 'llc', 'llvm-link')
        paths = [shutil.which(name) for name in names]
        if not all(paths):
            self.skipTest('LLVM tools are optional')
        versions = [re.search(r'LLVM version (\d+)', run(path, '--version').stdout) for path in paths]
        if not all(versions) or len({v[1] for v in versions}) != 1 or int(versions[0][1]) < 19:
            self.skipTest('matching LLVM 19+ tools are needed')
        example = self.fixture()
        env = dict(os.environ, **{'PPCHIBICC_LLVM_'+key: value for key, value in
                                  zip(('AS', 'OPT', 'LLC', 'LINK'), paths)})
        for mode, flags in [('O0', ['--backend=llvm', '-O0']), ('O2', ['--backend=llvm', '-O2']),
                            ('closed', ['--closed-program', '-O2'])]:
            self.assertIn('size=24 align=8', self.compile_example(example, mode, flags, env))
        build = self.root/'closed-build'
        run(options.cmake, '-S', example, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPC_CONST_DIR='+str(self.output), '-DPPC_CONST_CLOSED=ON', env=env)
        run(options.cmake, '--build', build, env=env)
        self.assertIn('size=24 align=8', run(build/'ppc-const-example').stdout)

    def test_installation_and_archived_utility(self):
        if not options.build_dir:
            self.skipTest('installation is checked through CMake')
        prefix = self.root/'installed'
        run(options.cmake, '--install', options.build_dir, '--prefix', prefix)
        source = self.source('installed.ppc', 'struct Installed {} enum { one };\n')
        run(prefix/'bin/ppc-const', source, '--out', self.output)
        self.assertTrue((self.output/'ppc-const-Installed.pph').is_file())
        old_output = self.root/'old-output'
        run(prefix/'bin/ppc-const-old', source, '--out', old_output,
            '--compiler', prefix/'bin/ppchibicc', '--prepare')
        self.assertTrue((old_output/'report.json').is_file())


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
