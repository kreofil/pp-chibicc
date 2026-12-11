#!/usr/bin/env python3
"""Public closed-program compilation, CMake rebuilds and installed helper lookup."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pty
import shutil
import subprocess
import sys
import termios
import time
import unittest


def run(*args, env=None, failure=False):
    result = subprocess.run([str(a) for a in args], env=env or ENV, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if bool(result.returncode) != failure:
        raise AssertionError(f'{args}: exit {result.returncode}\n{result.stdout}{result.stderr}')
    return result


class ClosedCompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = options.source_dir.resolve()
        cls.out = options.result_dir.resolve()
        cls.out.mkdir(parents=True, exist_ok=True)
        cls.example = cls.root/'examples/llvm/closed-registry'
        cls.sources = [cls.example/(name+'.c') for name in ('main', 'special', 'default')]
        cls.objects = []
        for source in cls.sources:
            obj = cls.out/(source.stem+'.o')
            run(options.compiler, '--closed-program', '-c', source, '-o', obj)
            cls.objects.append(obj)

    def compile(self, stem, inputs=None, extra=(), env=None, compiler=None):
        exe = self.out/(stem+'.exe')
        result = run(compiler or options.compiler, '--closed-program', *(inputs or self.objects),
                     *extra, '-o', exe, env=env)
        self.assertEqual('', result.stdout)
        self.assertEqual('closed registry OK\n', run(exe).stdout)
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual(['registry_combine'], report['selected_families'])
        self.assertEqual(11, len(report['audit']['removed_runtime']))
        return exe

    def source(self, name, text):
        path = self.out/(name+'.c')
        path.write_text(text)
        return path

    def test_source_and_object_pipelines(self):
        for mode in ('runtime', 'table', 'switch'):
            self.compile('source-'+mode, self.sources, ['--ppc-dispatch='+mode, '-O2'])
        for level in ('0', '3', 's', 'z'):
            self.compile('object-O'+level, extra=['-O'+level, '--closed-family=registry_combine'])

    def test_compile_only_without_external_tools(self):
        env = dict(ENV, PATH='')
        for name in ('AS', 'OPT', 'LLC', 'LINK'):
            env['PPCHIBICC_LLVM_'+name] = '/missing/llvm-tool'
        env.update(PPCHIBICC_PYTHON='/missing/python', PPCHIBICC_STATIC_DISPATCH='/missing/helper')
        obj = self.out/'no-tools.o'
        run(options.compiler, '--closed-program', '-c', self.sources[0], '-o', obj, env=env)
        self.assertTrue(obj.read_text().startswith('; ppchibicc closed-program object v1\n'))
        self.compile('no-tools-linked', [obj, *self.objects[1:]])
        result = run(options.compiler, *self.objects, '-o', self.out/'wrong.exe', failure=True)
        self.assertIn('requires --closed-program', result.stderr)

    def test_raw_ir_mixed_with_source_and_objects(self):
        ir = self.out/'raw.ll'
        run(options.compiler, '-S', '-emit-llvm', self.sources[1], '-o', ir)
        self.compile('mixed-inputs', [self.sources[0], ir, self.objects[2]])

    def test_combined_ir_and_machine_assembly(self):
        ir = self.out/'frozen.ll'
        run(options.compiler, '--closed-program', '-S', '-emit-llvm', *self.objects, '-o', ir)
        self.assertIn('private unnamed_addr constant [6 x ptr]', ir.read_text())
        report = json.loads(Path(str(ir)+'.closed.json').read_text())
        self.assertEqual(hashlib.sha256(ir.read_bytes()).hexdigest(), report['output_sha256'])
        run(options.llvm_as, ir, '-o', self.out/'frozen.bc')
        result = run(options.compiler, '--closed-program', '-S', '-emit-llvm', *self.objects, '-o', '-')
        self.assertTrue(result.stdout.startswith('; ModuleID'))
        asm = self.out/'frozen.s'
        run(options.compiler, '--closed-program', '-O2', '-S', *self.objects, '-o', asm)
        self.assertIn('main:', asm.read_text())

    def test_volatile(self):
        for name in ('volatile', 'ppc-volatile'):
            source = self.root/'test'/(name+'.c')
            expected = (self.root/'test/llvm/valid'/(name+'.expected')).read_text()
            for level in ('0', '2'):
                exe = self.out/(name+'-O'+level+'.exe')
                run(options.compiler, '--closed-program', '-O'+level, source, '-o', exe)
                self.assertEqual(expected, run(exe).stdout)
                report = json.loads(Path(str(exe)+'.closed.json').read_text())
                self.assertEqual(name == 'ppc-volatile', report['optimization_applied'])
        ir = self.out/'volatile-frozen.ll'
        run(options.compiler, '--closed-program', '-O2', '-S', '-emit-llvm',
            self.root/'test/ppc-volatile.c', '-o', ir)
        self.assertIn('load volatile ', ir.read_text())
        self.assertIn('store volatile ', ir.read_text())

    def test_program_without_eligible_tables(self):
        pure = self.source('pure', 'int main(void) { return 0; }\n')
        exe = self.out/'pure.exe'
        run(options.compiler, '--closed-program', pure, '-o', exe)
        run(exe)
        self.assertFalse(json.loads(Path(str(exe)+'.closed.json').read_text())['optimization_applied'])
        opened = self.source('opened', '''
typedef struct Open {} enum { a } Open;
int choose<Open *x>(void) = 0;
int choose<Open *x>(void) { return 17; }
int main(void) { Open.a x; return choose<&x>() != 17; }
''')
        run(options.compiler, '--closed-program', opened, '-o', exe)
        run(exe)
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertFalse(report['optimization_applied'])
        self.assertEqual('excluded', report['unselected_families'][0]['status'])

    def test_extensions_and_paths(self):
        directory = self.out/"space quote' $(literal)"
        directory.mkdir(exist_ok=True)
        shutil.copyfile(self.example/'api.h', directory/'api.pph')
        inputs = []
        for source in self.sources:
            path = directory/(source.stem+'.ppc')
            path.write_text(source.read_text().replace('"api.h"', '"api.pph"'))
            inputs.append(path)
        exe, report = directory/'program.exe', directory/'audit report.json'
        run(options.compiler, '--closed-program', *inputs, '--closed-report='+str(report), '-o', exe)
        self.assertEqual('closed registry OK\n', run(exe).stdout)
        self.assertTrue(report.exists())

    def test_dependencies_and_invalid_options(self):
        dep, obj = self.out/'main.d', self.out/'deps.o'
        run(options.compiler, '--closed-program', '-c', '-MMD', '-MP', '-MT', 'test-target',
            '-MF', dep, self.sources[0], '-o', obj)
        self.assertIn('api.h', dep.read_text())
        for flag in ('-E', '-M'):
            run(options.compiler, '--closed-program', flag, self.sources[0], env=dict(ENV, PATH=''))
        for flags in (['--backend=x86-64'], ['-shared'], ['-MD'], ['-lunknown'], ['-Wl,-e,other'],
                      ['--closed-family=absent'], ['--closed-family='], ['--closed-report=']):
            run(options.compiler, '--closed-program', *self.objects, *flags,
                '-o', self.out/'invalid.exe', failure=True)
        run(options.compiler, '--closed-family=registry_combine', *self.objects, failure=True)

    def test_external_modules_still_require_ir_or_a_c_interface(self):
        source = self.source('native', 'int main(void) { return 0; }\n')
        obj = self.out/'native.o'
        run(options.host_cc, '-c', source, '-o', obj)
        result = run(options.compiler, '--closed-program', obj, '-o', self.out/'native.exe', failure=True)
        self.assertIn('closed program has no user modules', result.stderr)
        source = self.source('external', 'int unknown_application(void); int main(void) { return unknown_application(); }\n')
        run(options.compiler, '--closed-program', source, '-o', self.out/'external.exe', failure=True)
        source = self.source('math', '#include <math.h>\nint main(int argc, char **argv) { return sqrt((double)argc) != 1.0; }\n')
        run(options.compiler, '--closed-program', source, '-lm', '-o', self.out/'math.exe')
        run(self.out/'math.exe')

    def native_fixture(self, name):
        folder = self.out/(name+" C library ' space")
        folder.mkdir(exist_ok=True)
        example = self.root/'examples/llvm/closed-c-library'
        obj = folder/'native.o'
        run(options.host_cc, '-fPIC', '-c', example/'native.c', '-o', obj)
        interface = ['--closed-c-function=host_pair', '--closed-c-function=host_apply',
                     '--closed-c-data=host_bias']
        return folder, example/'main.c', obj, interface

    def check_native_program(self, exe):
        self.assertEqual('closed C library OK\n', run(exe).stdout)
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual(['evaluate'], report['selected_families'])
        self.assertTrue(report['state_optimization_applied'])
        self.assertEqual(dict(functions=['host_apply', 'host_pair'], data=['host_bias']), report['external_c'])
        self.assertEqual(report['external_c'], report['audit']['external_c_symbols'])
        self.assertEqual('plain-c-without-ppc-registrations', report['native_input_contract'])
        return report

    def test_plain_c_objects_with_closed_dispatch(self):
        folder, source, native, interface = self.native_fixture('objects')
        self.assertTrue(native.read_bytes().startswith(b'\x7fELF'))
        obj = folder/'application.o'
        run(options.compiler, '--closed-program', '-c', source, '-o', obj)
        for level in ('0', '2'):
            exe = folder/('program-O'+level)
            run(options.compiler, '--closed-program', '--closed-type=-all', '-O'+level,
                source if level == '0' else obj, native, *interface, interface[0], '-o', exe)
            report = self.check_native_program(exe)
            self.assertEqual([dict(path=str(native.resolve()),
                                  sha256=hashlib.sha256(native.read_bytes()).hexdigest())], report['native_inputs'])
            self.assertEqual([str(native)], report['native_link_args'])

    def test_plain_c_archives_and_shared_libraries(self):
        folder, source, obj, interface = self.native_fixture('libraries')
        archive, shared = folder/'libhost_native.a', folder/'libhost_native.so'
        run('ar', 'rcs', archive, obj)
        run(options.host_cc, '-shared', obj, '-o', shared)
        versioned = folder/'libhost_native.so.1.2'
        shutil.copyfile(shared, versioned)
        cases = [([archive], [archive]),
                 ([shared, '-Wl,-rpath,'+str(folder)], [shared]),
                 ([versioned], [versioned]),
                 (['-L'+str(folder), '-Wl,--start-group', '-l:libhost_native.a', '-Wl,--end-group'], []),
                 (['-L', folder, '-lhost_native', '-Wl,--as-needed,-rpath,'+str(folder)], [])]
        for i, (inputs, recorded) in enumerate(cases):
            for level in ('0', '2'):
                exe = folder/('library-'+str(i)+'-O'+level)
                run(options.compiler, '--closed-program', '--closed-type=-all', '-O'+level,
                    source, *inputs, *interface, '-o', exe)
                report = self.check_native_program(exe)
                self.assertEqual([str(path.resolve()) for path in recorded],
                                 [row['path'] for row in report['native_inputs']])
                self.assertTrue(report['native_link_args'])

    def test_c_interface_validation_and_failed_link_preserve_outputs(self):
        folder, source, native, interface = self.native_fixture('interface')
        exe, report = folder/'program', folder/'program.closed.json'
        cases = [([], '--closed-c-data=host_bias'),
                 (interface[:2], '--closed-c-data=host_bias'),
                 (interface[1:], 'host_pair'),
                 (interface+['--closed-c-data=host_pair'], 'declarations conflict'),
                 (['--closed-c-function=host_bias', *interface[:2]], 'declared as data'),
                 (['--closed-c-data=host_pair', interface[1], interface[2]], 'declared as a function'),
                 (interface+['--closed-c-function=__ppc_hidden'], 'reserved'),
                 (interface+['--closed-c-function=not-a-C-name'], 'invalid'),
                 (['--closed-c-function='], 'empty'),
                 (['--closed-c-data='], 'empty')]
        for flags, needle in cases:
            exe.write_text('old executable')
            report.write_text('old report')
            result = run(options.compiler, '--closed-program', source, native, *flags, '-o', exe, failure=True)
            self.assertIn(needle, result.stderr)
            self.assertEqual('old executable', exe.read_text())
            self.assertEqual('old report', report.read_text())
        # A declared interface is not a definition: the native linker must find it.
        result = run(options.compiler, '--closed-program', source, *interface, '-o', exe, failure=True)
        self.assertIn('host_pair', result.stderr)
        self.assertEqual('old executable', exe.read_text())
        self.assertEqual('old report', report.read_text())
        for mode in ([], ['--closed-program', '-c'], ['--closed-program', '-E']):
            result = run(options.compiler, *mode, source, interface[0], '-o', exe, failure=True)
            self.assertIn('--closed-c-function', result.stderr)
        result = run(options.compiler, '--closed-program', source, native, *interface,
                     '-o', native, failure=True)
        self.assertIn('overwrite an input', result.stderr)
        self.assertTrue(native.read_bytes().startswith(b'\x7fELF'))
        for flags in (['-S', native], ['-S', '-L', folder], ['-Wl,-T,custom.ld'], ['-Wl,-rpath']):
            run(options.compiler, '--closed-program', source, *interface, *flags, '-o', exe, failure=True)
        error = run(options.compiler, '--closed-program', source, '-L', failure=True)
        self.assertIn('ppchibicc [', error.stderr)

    def test_cmake_native_c_libraries(self):
        example = self.root/'examples/llvm/closed-c-library'
        for kind in ('STATIC', 'SHARED', 'OBJECT'):
            build = self.out/('C library cmake '+kind)
            run(options.cmake, '-S', example, '-B', build,
                '-DCMAKE_C_COMPILER='+str(options.compiler), '-DHOST_LIBRARY_KIND='+kind)
            run(options.cmake, '--build', build)
            self.check_native_program(build/'program')
            run(Path(options.cmake).with_name('ctest'), '--test-dir', build, '--output-on-failure')

    def test_native_c_main_calls_a_closed_ppc_module(self):
        folder, source, native, interface = self.native_fixture('native-main')
        library = self.source('ppc-library-entry', source.read_text().replace(
            'int main(void)', 'int run_request(void)'))
        # Preserve the C API header next to the generated library source.
        shutil.copyfile(source.with_name('native.h'), library.with_name('native.h'))
        main = self.source('native-entry', 'int run_request(void); int main(void) { return run_request(); }\n')
        obj = folder/'main.o'
        run(options.host_cc, '-c', main, '-o', obj)
        exe = folder/'program'
        error = run(options.compiler, '--closed-program', library, obj, native,
                    *interface, '-o', exe, failure=True)
        self.assertIn('program entry definition is missing', error.stderr)
        for level in ('0', '2'):
            run(options.compiler, '--closed-program', '--closed-type=-all', '-O'+level,
                library, obj, native, *interface, '--closed-c-function=main', '-o', exe)
            self.assertEqual('closed C library OK\n', run(exe).stdout)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(['evaluate'], report['selected_families'])
            self.assertTrue(report['state_optimization_applied'])
            self.assertIn('main', report['external_c']['functions'])
        error = run(options.compiler, '--closed-program', library, native, *interface,
                    '--closed-c-function=main', '-o', exe, failure=True)
        self.assertIn('main', error.stderr)
        self.assertEqual('closed C library OK\n', run(exe).stdout)

    def test_reallocarray_runtime(self):
        exe = self.out/'reallocarray.exe'
        run(options.compiler, '--closed-program', '-O2',
            self.root/'test/llvm/valid/reallocarray.c', '-o', exe)
        self.assertEqual('reallocarray OK\n', run(exe).stdout)
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertFalse(report['optimization_applied'])
        self.assertIn('reallocarray', report['audit']['external_runtime_symbols'])

    def test_posix_terminal_runtime_with_static_tables(self):
        for level in ('0', '2'):
            exe = self.out/('posix-terminal-O'+level+'.exe')
            run(options.compiler, '--closed-program', '--closed-type=-all', '-O'+level,
                self.root/'test/ppc-posix-runtime/terminal.c', '-o', exe)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(['terminal_check'], report['selected_families'])
            self.assertTrue({'tcgetattr', 'tcsetattr', 'select', 'system'} <=
                            set(report['audit']['external_runtime_symbols']))
            master, slave = pty.openpty()
            process = None
            try:
                original = termios.tcgetattr(slave)
                process = subprocess.Popen([str(exe)], env=ENV, stdin=slave,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                os.write(master, b'q')
                stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(0, process.returncode, stdout+stderr)
                self.assertEqual('POSIX terminal runtime OK\n', stdout)
                self.assertEqual('', stderr)
                self.assertEqual(original, termios.tcgetattr(slave))
            finally:
                if process is not None and process.poll() is None:
                    process.kill()
                    process.communicate()
                os.close(master)
                os.close(slave)

    def test_dynamic_stack_storage(self):
        for name, expected in (('vla-storage', 'VLA storage OK\n'),
                               ('ppc-multimethod-vla', 'multimethod VLA OK\n'),
                               ('vla-params', 'VLA parameters OK\n'),
                               ('ppc-vla-params', 'PPC VLA parameters OK\n')):
            for mode in ('runtime', 'table', 'switch'):
                for level in ('0', '2'):
                    exe = self.out/(name+'-'+mode+'-O'+level+'.exe')
                    run(options.compiler, '--closed-program', '-O'+level,
                        '--ppc-dispatch='+mode, self.root/'test'/(name+'.c'), '-o', exe)
                    self.assertEqual(expected, run(exe).stdout)
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    if name == 'ppc-vla-params':
                        self.assertIn('vla_matrix', report['selected_families'])
                        self.assertIn('vla_pair', report['selected_families'])
                        self.assertIn('vla_bound_call', report['selected_families'])
                        self.assertTrue(any(f['name'] == 'vla_open' and f['status'] == 'excluded'
                                            for f in report['unselected_families']))
                    else:
                        self.assertEqual(['vla_sum'] if name == 'ppc-multimethod-vla' else [],
                                         report['selected_families'])

    def test_static_type_service_data(self):
        sources = [self.root/'test/ppc-static-state'/(unit+'.c') for unit in ('main', 'opaque', 'objects')]
        for level in ('0', '2'):
            exe = self.out/('static-state-O'+level+'.exe')
            run(options.compiler, '--closed-program', '-O'+level, *sources, '-o', exe)
            self.assertEqual('static state OK\n', run(exe).stdout)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertTrue(report['state_optimization_applied'])
            self.assertIn('StateChoice', report['audit']['static_types'])
            self.assertIn('choices', report['audit']['static_objects'])
            self.assertTrue(any(r.get('object') == 'volatile_choice' for r in report['audit']['retained_state']))

    def test_required_handlers_are_checked_at_final_build(self):
        folder = self.root/'test/ppc-closed-completeness'
        objects = []
        for unit in ('main', 'handlers'):
            obj = self.out/('required-'+unit+'.o')
            run(options.compiler, '--closed-program', '-c', folder/(unit+'.c'), '-o', obj)
            objects.append(obj)
        exe = self.out/'required.exe'
        report = Path(str(exe)+'.closed.json')
        exe.write_text('previous executable')
        report.write_text('previous report')
        error = run(options.compiler, '--closed-program', objects[0], '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'required_pair': 6 of 6", error.stderr)
        self.assertIn('(RequiredLeft.origin, RequiredRight.void)', error.stderr)
        self.assertEqual('previous executable', exe.read_text())
        self.assertEqual('previous report', report.read_text())
        for order in (objects, objects[::-1]):
            run(options.compiler, '--closed-program', '-O2', *order, '-o', exe)
            run(exe)
            audit = json.loads(report.read_text())['audit']
            self.assertIn(dict(name='required_pair', cell_count=6, coverage='concrete'), audit['completeness_checks'])

    def test_missing_zero_and_unreached_combinations(self):
        folder = self.root/'test/ppc-closed-completeness'
        original = (folder/'handlers.c').read_text()
        complete = self.source('required-complete', '#include "types.h"\n'
            'int required_complete<RequiredRight *right>(void) { return 0; }\n')
        for name, line, label in (
                ('zero', 'int required_pair<RequiredLeft.origin *left, RequiredRight.void *right>(void) { return 0; }\n',
                 '(RequiredLeft.origin, RequiredRight.void)'),
                ('unreached', 'int required_pair<RequiredLeft.origin *left, RequiredRight.one *right>(void) { return 1; }\n',
                 '(RequiredLeft.origin, RequiredRight.one)')):
            self.assertIn(line, original)
            missing = self.source('required-missing-'+name, original.replace(line, ''))
            for extra in ((), ('--closed-family=required_complete',)):
                error = run(options.compiler, '--closed-program', '-I'+str(folder),
                            folder/'main.c', missing, complete, *extra,
                            '-o', self.out/('required-missing-'+name+'.exe'), failure=True)
                self.assertIn("missing required PPC handlers for 'required_pair': 1 of 6", error.stderr)
                self.assertIn(label, error.stderr)
        single = self.source('required-single', '''
typedef struct RequiredSingle {} enum { one } const RequiredSingle;
int required_single<RequiredSingle *x>(void) = 0;
int required_single<RequiredSingle.one *x>(void) { return 1; }
int main(void) { return 0; }
''')
        error = run(options.compiler, '--closed-program', '-S', '-emit-llvm', single,
                    '-o', self.out/'required-single.ll', failure=True)
        self.assertIn('(RequiredSingle.void)', error.stderr)

    def test_late_default_and_opaque_required_family(self):
        folder = self.root/'test/ppc-closed-completeness'
        default = self.source('required-default', '#include "types.h"\n'
            'int required_pair<RequiredLeft *left, RequiredRight *right>(void) { return 12; }\n')
        exe = self.out/'required-default.exe'
        for order in ((folder/'main.c', default), (default, folder/'main.c')):
            run(options.compiler, '--closed-program', '-I'+str(folder), *order, '-o', exe)
            run(exe)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertIn(dict(name='required_pair', cell_count=6, coverage='default'), report['audit']['completeness_checks'])
        opaque = self.source('required-opaque', '''
struct RequiredLeft; struct RequiredRight;
int required_pair<struct RequiredLeft *left, struct RequiredRight *right>(void) = 0;
''')
        error = run(options.compiler, '--closed-program', folder/'main.c', opaque, '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'required_pair': 6 of 6", error.stderr)
        error = run(options.compiler, '--closed-program', '--closed-family=required_pair',
                    folder/'main.c', opaque, '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'required_pair': 6 of 6", error.stderr)

    def test_closed_registry_with_forward_declarations(self):
        folder = self.root/'test/ppc-closed-completeness'
        sources = [folder/(unit+'.c') for unit in ('opaque-main', 'handlers', 'opaque')]
        for mode in ('runtime', 'table', 'switch'):
            ir = self.out/('opaque-registry-'+mode+'.ll')
            run(options.compiler, '--closed-program', '--closed-family=required_pair',
                '--ppc-dispatch='+mode, '-S', '-emit-llvm', *sources, '-o', ir)
            self.assertNotIn('@llvm.global_ctors', ir.read_text())
            report = json.loads(Path(str(ir)+'.closed.json').read_text())
            self.assertEqual(['required_pair'], report['selected_families'])
            self.assertTrue(report['audit']['opaque_resolutions'])
            exe = self.out/('opaque-registry-'+mode+'.exe')
            run(options.compiler, '--closed-program', '--ppc-dispatch='+mode, '-O2', *sources, '-o', exe)
            self.assertEqual('opaque registry OK\n', run(exe).stdout)

    def test_source_open_type_closure(self):
        folder = self.root/'test/ppc-open-static'
        sources = [folder/(unit+'.c') for unit in ('main', 'first', 'second')]
        objects = []
        for source in sources:
            obj = self.out/('open-'+source.stem+'.o')
            run(options.compiler, '--closed-program', '-c', source, '-o', obj)
            objects.append(obj)
        for level, inputs in (('0', sources), ('2', objects)):
            exe = self.out/('source-open-O'+level+'.exe')
            run(options.compiler, '--closed-program', '--closed-type=OpenColor', '--closed-type=OpenShape',
                '-O'+level, *inputs, '-o', exe)
            self.assertEqual('open static registry OK\n', run(exe).stdout)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(['color', 'shape'], report['selected_families'])
            self.assertEqual(['OpenColor', 'OpenShape'], report['closed_types'])

    def test_source_open_type_errors_preserve_output(self):
        folder = self.root/'test/ppc-open-static'
        original = (folder/'second.c').read_text()
        missing = self.source('open-missing', original.replace('int color<OpenColor.green *x>(void) { return 30; }', ''))
        exe = self.out/'open-missing.exe'
        report = Path(str(exe)+'.closed.json')
        exe.write_text('old executable')
        report.write_text('old report')
        error = run(options.compiler, '--closed-program', '--closed-type=OpenColor', '-I'+str(folder),
                    folder/'main.c', folder/'first.c', missing, '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'color'", error.stderr)
        self.assertIn('OpenColor.green', error.stderr)
        self.assertEqual('old executable', exe.read_text())
        self.assertEqual('old report', report.read_text())
        for extra in ((), ('--closed-program', '-c'), ('--closed-program', '-E'), ('--closed-program', '-M')):
            run(options.compiler, *extra, '--closed-type=OpenColor', folder/'main.c', '-o', exe, failure=True)

    def test_source_open_cmake_targets(self):
        build = self.out/'open cmake build'
        run(options.cmake, '-S', self.root/'test/ppc-open-static', '-B', build,
            '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPCHIBICC_CLOSED_MODULE='+str(self.root/'cmake/PpchibiccClosedProgram.cmake'))
        run(options.cmake, '--build', build)
        self.assertEqual('open static registry OK\n', run(build/'open-static').stdout)
        report = json.loads((build/'open-static.closed.json').read_text())
        self.assertEqual(['OpenColor', 'OpenShape'], report['closed_types'])
        run(Path(options.cmake).with_name('ctest'), '--test-dir', build, '--output-on-failure')

    def test_source_open_multimethod_source_objects_and_cmake(self):
        folder = self.root/'test/ppc-open-multimethod'
        sources = [folder/(unit+'.c') for unit in ('main', 'first', 'second')]
        objects = []
        for source in sources:
            obj = self.out/('multi-'+source.stem+'.o')
            run(options.compiler, '--closed-program', '-c', source, '-o', obj)
            objects.append(obj)
        for level, inputs in (('0', sources), ('2', objects)):
            exe = self.out/('open-multimethod-O'+level+'.exe')
            run(options.compiler, '--closed-program', '--closed-type=MultiColor', '--closed-type=MultiShape',
                '-O'+level, *inputs, '-o', exe)
            self.assertEqual('open multimethod registry OK\n', run(exe).stdout)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(['cross', 'mixed', 'repeated', 'triple'], report['selected_families'])
        build = self.out/'multimethod cmake build'
        run(options.cmake, '-S', folder, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPCHIBICC_CLOSED_MODULE='+str(self.root/'cmake/PpchibiccClosedProgram.cmake'))
        run(options.cmake, '--build', build)
        self.assertEqual('open multimethod registry OK\n', run(build/'open-multimethod').stdout)
        run(Path(options.cmake).with_name('ctest'), '--test-dir', build, '--output-on-failure')

    def test_source_open_multimethod_errors_preserve_output(self):
        folder = self.root/'test/ppc-open-multimethod'
        exe = self.out/'open-multimethod-errors.exe'
        report = Path(str(exe)+'.closed.json')
        exe.write_text('old executable')
        report.write_text('old report')
        sources = [folder/(unit+'.c') for unit in ('main', 'first', 'second')]
        error = run(options.compiler, '--closed-program', '--closed-type=MultiColor', *sources, '-o', exe, failure=True)
        self.assertIn('requires all polymorphic arguments to be closed', error.stderr)
        self.assertIn('--closed-type=MultiShape', error.stderr)
        # Leave only the concrete red/red implementation: all other 15 cells,
        # including the unused void/void combination, still require coverage.
        main = self.source('multi-missing-default', (folder/'main.c').read_text().replace(
            'int repeated<MultiColor *left, MultiColor *right>(void) {\n'
            '  return 1000+get_spec_var_index(left)*10+get_spec_var_index(right);\n}', ''))
        error = run(options.compiler, '--closed-program', '--closed-type=MultiColor', '--closed-type=MultiShape',
            '-I'+str(folder), main, *sources[1:], '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'repeated': 15 of 16", error.stderr)
        self.assertIn('MultiColor.void', error.stderr)
        self.assertEqual('old executable', exe.read_text())
        self.assertEqual('old report', report.read_text())

    def test_source_open_nullptr_sources_objects_and_cmake(self):
        folder = self.root/'test/ppc-open-nullptr'
        sources = [folder/(unit+'.c') for unit in ('main', 'first', 'second')]
        objects = []
        for source in sources:
            obj = self.out/('nullptr-'+source.stem+'.o')
            run(options.compiler, '--closed-program', '-c', source, '-o', obj)
            objects.append(obj)
        for level, inputs in (('0', sources), ('2', objects)):
            exe = self.out/('open-nullptr-O'+level+'.exe')
            run(options.compiler, '--closed-program', '--closed-type=Reference', '--closed-type=RefMode',
                '-O'+level, *inputs, '-o', exe)
            self.assertEqual('open nullptr registry OK\n', run(exe).stdout)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(['deref', 'pair_refs', 'ref_checked', 'ref_mode'], report['selected_families'])
            self.assertEqual(['RefMode', 'Reference'], report['closed_types'])
        build = self.out/'nullptr cmake build'
        run(options.cmake, '-S', folder, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPCHIBICC_CLOSED_MODULE='+str(self.root/'cmake/PpchibiccClosedProgram.cmake'))
        run(options.cmake, '--build', build)
        self.assertEqual('open nullptr registry OK\n', run(build/'open-nullptr').stdout)
        run(Path(options.cmake).with_name('ctest'), '--test-dir', build, '--output-on-failure')

    def test_source_open_nullptr_missing_handler_preserves_output(self):
        folder = self.root/'test/ppc-open-nullptr'
        missing = self.source('nullptr-missing', (folder/'second.c').read_text().replace(
            'int deref<Reference.real *value>(void) { return value->label+(int)(*value->real*10); }', ''))
        exe = self.out/'nullptr-missing.exe'
        report = Path(str(exe)+'.closed.json')
        exe.write_text('old executable')
        report.write_text('old report')
        error = run(options.compiler, '--closed-program', '--closed-type=Reference', '--closed-type=RefMode',
            '-I'+str(folder), folder/'main.c', folder/'first.c', missing, '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'deref': 1 of 6", error.stderr)
        self.assertIn('Reference.real', error.stderr)
        self.assertEqual('old executable', exe.read_text())
        self.assertEqual('old report', report.read_text())

    def test_source_open_union_sources_objects_and_cmake(self):
        folder = self.root/'test/ppc-open-union'
        sources = [folder/(unit+'.c') for unit in ('main', 'first', 'second')]
        objects = []
        for source in sources:
            obj = self.out/('union-'+source.stem+'.o')
            run(options.compiler, '--closed-program', '-c', source, '-o', obj)
            objects.append(obj)
        for level, inputs in (('0', sources), ('2', objects)):
            exe = self.out/('open-union-O'+level+'.exe')
            run(options.compiler, '--closed-program', '--closed-type=Value', '--closed-type=ValueMode',
                '-O'+level, *inputs, '-o', exe)
            self.assertEqual('open union registry OK\n', run(exe).stdout)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(['value_code', 'value_link', 'value_mode', 'value_pair', 'value_view'], report['selected_families'])
        build = self.out/'union cmake build'
        run(options.cmake, '-S', folder, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler),
            '-DPPCHIBICC_CLOSED_MODULE='+str(self.root/'cmake/PpchibiccClosedProgram.cmake'))
        run(options.cmake, '--build', build)
        self.assertEqual('open union registry OK\n', run(build/'open-union').stdout)
        run(Path(options.cmake).with_name('ctest'), '--test-dir', build, '--output-on-failure')

    def test_source_open_union_errors_preserve_output(self):
        exe = self.out/'union-errors.exe'
        report = Path(str(exe)+'.closed.json')
        exe.write_text('old executable')
        report.write_text('old report')
        first = self.source('reserve-first', 'typedef struct Reserve { _Alignas(32) char common; } union sizeof(8,8) '
            '{ int number; } Reserve;\nint main(void){return 0;}\n')
        second = self.source('reserve-second', 'typedef struct Reserve { _Alignas(32) char common; } union sizeof(16,8) '
            '{ int number; } Reserve;\n')
        error = run(options.compiler, '--closed-program', '--closed-type=Reserve', first, second, '-o', exe, failure=True)
        self.assertIn('incompatible union storage descriptions', error.stderr)
        folder = self.root/'test/ppc-open-union'
        missing = self.source('union-missing-handler', (folder/'second.c').read_text().replace(
            'int value_code<Value.real *value>(void) { return value->label+(int)(value->real*10); }', ''))
        error = run(options.compiler, '--closed-program', '--closed-type=Value', '--closed-type=ValueMode',
            '-I'+str(folder), folder/'main.c', folder/'first.c', missing, '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'value_code': 1 of 6", error.stderr)
        self.assertIn('Value.real', error.stderr)
        for name, definition, needle in (
            ('TooBig', 'struct TooBig {} union sizeof(8,8) { long values[2]; };', 'exceeds fixed storage size'),
            ('TooAligned', 'struct TooAligned {} union sizeof(8,4) { double value; };', 'exceeds fixed storage alignment'),
            ('NoStorage', 'struct NoStorage {} union { int value; };', 'extensible PPC union generalization requires sizeof storage')):
            source = self.source('union-invalid-'+name, definition+'\nint main(void){return 0;}\n')
            error = run(options.compiler, '--closed-program', '--closed-type='+name, source, '-o', exe, failure=True)
            self.assertIn(needle, error.stderr)
        self.assertEqual('old executable', exe.read_text())
        self.assertEqual('old report', report.read_text())

    def test_all_types_from_sources_objects_and_cmake(self):
        folder = self.root/'test/ppc-open-union'
        sources = [folder/(unit+'.c') for unit in ('main', 'first', 'second')]
        objects = []
        for source in sources:
            obj = self.out/('all-'+source.stem+'.o')
            run(options.compiler, '--closed-program', '-c', source, '-o', obj)
            objects.append(obj)
        for level, inputs in (('0', sources), ('2', objects)):
            exe = self.out/('all-types-O'+level+'.exe')
            run(options.compiler, '--closed-program', '--closed-type=-all', '-O'+level, *inputs, '-o', exe)
            self.assertEqual('open union registry OK\n', run(exe).stdout)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(['Value', 'ValueLink', 'ValueMode', 'ValueView'], report['closed_types'])
            self.assertEqual(['-all'], report['closed_type_selectors'])
        build = self.out/'all types cmake build'
        run(options.cmake, '-S', self.root/'examples/llvm/table-modes', '-B', build,
            '-DCMAKE_C_COMPILER='+str(options.compiler), '-DPPC_EXAMPLE=union', '-DPPC_STATIC_TABLES=ON',
            '-DPPC_CLOSED_TYPES=-all')
        run(options.cmake, '--build', build)
        self.assertEqual('open union registry OK\n', run(build/'program').stdout)
        report = json.loads((build/'program.closed.json').read_text())
        self.assertEqual(['-all'], report['closed_type_selectors'])
        self.assertEqual(4, len(report['closed_types']))
        run(options.cmake, '-S', self.root/'examples/llvm/table-modes', '-B', build,
            '-DPPC_CLOSED_TYPES=Value;ValueMode')
        run(options.cmake, '--build', build)
        self.assertEqual('open union registry OK\n', run(build/'program').stdout)
        report = json.loads((build/'program.closed.json').read_text())
        self.assertEqual(['Value', 'ValueMode'], report['closed_types'])

    def test_all_types_keeps_literal_all_and_accepts_plain_c(self):
        source = self.source('literal-all', '''
typedef struct all {} enum { one } all;
typedef struct Other {} case { void one; } Other;
int pick_all<all *value>(void) { return 1; }
int pick_other<Other *value>(void) { return 2; }
int main(void) { all.one a; Other.one b; return pick_all<&a>() != 1 || pick_other<&b>() != 2; }
''')
        for value, expected in (('all', ['all']), ('-all', ['Other', 'all'])):
            exe = self.out/('literal-'+value+'.exe')
            run(options.compiler, '--closed-program', '--closed-type='+value, source, '-o', exe)
            run(exe)
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual(expected, report['closed_types'])
        plain = self.source('all-plain', 'int main(void){return 0;}\n')
        exe = self.out/'all-plain.exe'
        run(options.compiler, '--closed-program', '--closed-type=-all', plain, '-o', exe)
        run(exe)
        self.assertEqual([], json.loads(Path(str(exe)+'.closed.json').read_text())['closed_types'])

    def test_all_types_errors_preserve_outputs(self):
        folder = self.root/'test/ppc-open-union'
        missing = self.source('all-missing-handler', (folder/'second.c').read_text().replace(
            'int value_code<Value.real *value>(void) { return value->label+(int)(value->real*10); }', ''))
        exe = self.out/'all-failed.exe'
        report = Path(str(exe)+'.closed.json')
        exe.write_text('old executable')
        report.write_text('old report')
        error = run(options.compiler, '--closed-program', '--closed-type=-all', '-I'+str(folder),
            folder/'main.c', folder/'first.c', missing, '-o', exe, failure=True)
        self.assertIn("missing required PPC handlers for 'value_code': 1 of 6", error.stderr)
        error = run(options.compiler, '--closed-program', '--closed-type=-all', '--closed-type=Unknown',
            folder/'main.c', folder/'first.c', folder/'second.c', '-o', exe, failure=True)
        self.assertIn('cannot close type Unknown', error.stderr)
        self.assertEqual('old executable', exe.read_text())
        self.assertEqual('old report', report.read_text())

    def test_bool_keywords(self):
        for name, expected in (('bool-keywords', 'bool keywords OK\n'),
                               ('ppc-bool', 'PPC bool OK\n')):
            for mode in ('runtime', 'table', 'switch'):
                for level in ('0', '2'):
                    exe = self.out/(name+'-'+mode+'-O'+level+'.exe')
                    run(options.compiler, '--closed-program', '-O'+level,
                        '--ppc-dispatch='+mode, self.root/'test'/(name+'.c'), '-o', exe)
                    self.assertEqual(expected, run(exe).stdout)
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['bool_pair', 'bool_pick', 'bool_result', 'bool_variadic']
                                     if name == 'ppc-bool' else [], report['selected_families'])

    def test_bitfields(self):
        for name, expected in (('bitfield-values', 'bitfield values OK\n'),
                               ('ppc-bitfield', 'PPC bitfield OK\n')):
            for mode in ('runtime', 'table', 'switch'):
                for level in ('0', '2'):
                    exe = self.out/(name+'-'+mode+'-O'+level+'.exe')
                    run(options.compiler, '--closed-program', '-O'+level,
                        '--ppc-dispatch='+mode, self.root/'test'/(name+'.c'), '-o', exe)
                    self.assertEqual(expected, run(exe).stdout)
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['bit_pair', 'bit_pick', 'bit_scalar', 'bit_variadic']
                                     if name == 'ppc-bitfield' else [], report['selected_families'])

    def test_record_varargs(self):
        for name, expected in (('stdarg-records', 'record varargs OK\n'),
                               ('ppc-vararg-records', 'PPC record varargs OK\n')):
            for mode in ('runtime', 'table', 'switch'):
                for level in ('0', '2'):
                    exe = self.out/(name+'-'+mode+'-O'+level+'.exe')
                    run(options.compiler, '--closed-program', '-O'+level,
                        '--ppc-dispatch='+mode, self.root/'test'/(name+'.c'), '-o', exe)
                    self.assertEqual(expected, run(exe).stdout)
                    report = json.loads(Path(str(exe)+'.closed.json').read_text())
                    self.assertEqual(['record_pair', 'record_total']
                                     if name == 'ppc-vararg-records' else [], report['selected_families'])

    def test_failed_tools_preserve_outputs(self):
        exe = self.out/'preserve.exe'
        report = Path(str(exe)+'.closed.json')
        for variable in ('PPCHIBICC_PYTHON', 'PPCHIBICC_STATIC_DISPATCH', 'PPCHIBICC_LLVM_OPT', 'PPCHIBICC_LLVM_LLC'):
            exe.write_text('old executable')
            report.write_text('old report')
            run(options.compiler, '--closed-program', *self.objects, '-o', exe,
                env=dict(ENV, **{variable: '/missing/tool'}), failure=True)
            self.assertEqual('old executable', exe.read_text())
            self.assertEqual('old report', report.read_text())
        bad = self.source('bad-link', 'int main(void) { return 0; }\n')
        # All preceding tools have absolute paths; ld cannot be found here.
        run(options.compiler, '--closed-program', bad, '-o', exe, env=dict(ENV, PATH=''), failure=True)
        self.assertEqual('old executable', exe.read_text())
        self.assertEqual('old report', report.read_text())
        self.assertFalse(list(self.out.glob('*.ppchibicc-*')))
        run(options.compiler, '--closed-program', *self.objects, '-o', self.objects[0], failure=True)
        run(options.compiler, '--closed-program', *self.objects, '-o', exe,
            '--closed-report='+str(exe), failure=True)

    def ir_archive(self, name, objects=None):
        path = self.out/(name+'.a')
        if path.exists():
            path.unlink()
        run('ar', 'qc', path, *(self.objects[1:] if objects is None else objects))
        return path

    @staticmethod
    def ar_member(name, data):
        header = (name.encode().ljust(16, b' ')+b'0'.ljust(12, b' ')+b'0'.ljust(6, b' ')+
                  b'0'.ljust(6, b' ')+b'100644'.ljust(8, b' ')+str(len(data)).encode().ljust(10, b' ')+b'`\n')
        assert len(header) == 60
        return header+data+(b'\n' if len(data) % 2 else b'')

    def test_ir_archives_include_registration_only_members(self):
        archive = self.ir_archive("IR registrations ' space")
        for level in ('0', '2'):
            exe = self.compile('archive-O'+level, [self.objects[0], archive],
                               ['--closed-archive='+str(archive), '--closed-type=-all', '-O'+level])
            report = json.loads(Path(str(exe)+'.closed.json').read_text())
            self.assertEqual([dict(path=str(archive.resolve()), selection='all-members', member_count=2,
                                  sha256=hashlib.sha256(archive.read_bytes()).hexdigest())], report['closed_archives'])
            members = [row for row in report['inputs'] if 'member' in row]
            self.assertEqual(['special.o', 'default.o'], [row['member'] for row in members])
            self.assertEqual([0, 1], [row['member_index'] for row in members])
            self.assertEqual([], report['native_inputs'])
        # Repeating the archive, including a symlink alias on the link line,
        # must not register its translation units a second time.
        alias = self.out/'IR-archive-alias.a'
        if alias.is_symlink():
            alias.unlink()
        alias.symlink_to(archive.resolve())
        self.compile('archive-repeated', [self.sources[0], alias],
                     ['--closed-archive='+str(archive), '--closed-archive='+str(alias)])
        raw = self.out/'archive-raw-handler.ll'
        run(options.compiler, '-S', '-emit-llvm', self.sources[1], '-o', raw)
        mixed_ir = self.ir_archive('raw-ll-and-closed-objects', [raw, self.objects[2]])
        self.compile('archive-raw-ll', [self.objects[0]], ['--closed-archive='+str(mixed_ir)])
        complete = self.ir_archive('complete-program', self.objects)
        exe = self.out/'archive-only.exe'
        run(options.compiler, '--closed-program', '--closed-archive='+str(complete), '-O2', '-o', exe)
        self.assertEqual('closed registry OK\n', run(exe).stdout)
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual(3, len(report['inputs']))
        self.assertTrue(all('member' in row for row in report['inputs']))
        ir = self.out/'archived-program.ll'
        run(options.compiler, '--closed-program', '--closed-archive='+str(complete),
            '-S', '-emit-llvm', '-o', ir)
        run(options.llvm_as, ir, '-o', self.out/'archived-program.bc')

    def test_ir_archive_long_and_duplicate_member_names(self):
        first, second = self.out/'members-one', self.out/'members-two'
        for folder in (first, second):
            folder.mkdir(exist_ok=True)
        one, two = first/'handler.o', second/'handler.o'
        shutil.copyfile(self.objects[1], one)
        shutil.copyfile(self.objects[2], two)
        archive = self.ir_archive('duplicate-member-names', [one, two])
        exe = self.compile('archive-duplicate-names', [self.objects[0]], ['--closed-archive='+str(archive)])
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual(['handler.o', 'handler.o'], [row['member'] for row in report['inputs'][1:]])
        one = first/'special registration with a very long name.o'
        two = second/'default registration with a very long name.o'
        shutil.copyfile(self.objects[1], one)
        shutil.copyfile(self.objects[2], two)
        archive = self.ir_archive('long-member-names', [one, two])
        self.assertIn(b'//', archive.read_bytes())
        exe = self.compile('archive-long-names', [self.objects[0]], ['--closed-archive='+str(archive)])
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual([one.name, two.name], [row['member'] for row in report['inputs'][1:]])

    def test_bsd_ir_archive_names_are_not_extraction_paths(self):
        archive = self.out/'bsd-handlers.a'
        special = b'../archive-should-not-be-extracted.o'
        default = b'default registration with a long BSD name.o\0\0'
        raw = b'!<arch>\n'+self.ar_member('__.SYMDEF/', b'\0'*8)
        for name, obj in [(special, self.objects[1]), (default, self.objects[2])]:
            raw += self.ar_member('#1/'+str(len(name)), name+obj.read_bytes())
        archive.write_bytes(raw)
        escaped = self.out.parent/'archive-should-not-be-extracted.o'
        self.assertFalse(escaped.exists())
        exe = self.compile('archive-bsd', [self.objects[0]], ['--closed-archive='+str(archive)])
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual(special.decode(), report['inputs'][1]['member'])
        self.assertFalse(escaped.exists())

    def test_ir_archives_preserve_open_type_and_multimethod_closure(self):
        examples = [('ppc-open-static', 'open static registry OK\n'),
                    ('ppc-open-multimethod', 'open multimethod registry OK\n'),
                    ('ppc-open-nullptr', 'open nullptr registry OK\n'),
                    ('ppc-open-union', 'open union registry OK\n')]
        for name, expected in examples:
            folder = self.root/'test'/name
            objects = []
            for unit in ('first', 'second'):
                obj = self.out/(name+'-'+unit+'.o')
                run(options.compiler, '--closed-program', '-c', folder/(unit+'.c'), '-o', obj)
                objects.append(obj)
            archive = self.ir_archive('archive-'+name, objects)
            for level in ('0', '2'):
                exe = self.out/(name+'-archive-O'+level)
                run(options.compiler, '--closed-program', '--closed-type=-all', '-O'+level,
                    '--closed-archive='+str(archive), folder/'main.c', '-o', exe)
                self.assertEqual(expected, run(exe).stdout)
                report = json.loads(Path(str(exe)+'.closed.json').read_text())
                self.assertTrue(report['state_optimization_applied'])
                self.assertEqual(2, report['closed_archives'][0]['member_count'])

    def test_invalid_ir_archives_preserve_outputs(self):
        valid = self.ir_archive('valid-for-errors')
        _, _, native, _ = self.native_fixture('mixed-archive')
        mixed = self.ir_archive('mixed-IR-native', [self.objects[1], native])
        duplicate = self.ir_archive('duplicate-unit', self.objects)
        missing = self.ir_archive('missing-default', [self.objects[1]])
        bad = self.out/'bad-archive-metadata.o'
        bad.write_text(self.objects[1].read_text().replace('ppchibicc.dispatch.v2', 'ppchibicc.dispatch.v1'))
        outdated = self.ir_archive('outdated-archive', [bad])
        fixtures = [(mixed, 'non-IR member'), (duplicate, 'present in more than one input'),
                    (missing, 'missing required PPC handlers'), (outdated, 'v2 runtime metadata')]
        for name, raw, needle in [
                ('not-ar', b'not an archive', 'not a regular IR archive'),
                ('thin', b'!<thin>\n', 'thin IR archives'),
                ('empty', b'!<arch>\n', 'contains no modules'),
                ('truncated', valid.read_bytes()[:-3], 'truncated archive member'),
                ('gnu-name', b'!<arch>\n'+self.ar_member('/123', b'x'), 'invalid GNU archive name'),
                ('bsd-name', b'!<arch>\n'+self.ar_member('#1/99', b'x'), 'invalid BSD archive name'),
                ('padding', b'!<arch>\n'+self.ar_member('x.o/', b'x')[:-1]+b'X', 'invalid padding')]:
            path = self.out/(name+'.a')
            path.write_bytes(raw)
            fixtures.append((path, needle))
        exe, report = self.out/'archive-errors.exe', self.out/'archive-errors.exe.closed.json'
        for archive, needle in fixtures:
            exe.write_text('old executable')
            report.write_text('old report')
            error = run(options.compiler, '--closed-program', self.objects[0],
                        '--closed-archive='+str(archive), '-o', exe, failure=True)
            self.assertIn(needle, error.stderr)
            self.assertEqual('old executable', exe.read_text())
            self.assertEqual('old report', report.read_text())
        error = run(options.compiler, '--closed-program', self.objects[0], valid, '-o', exe, failure=True)
        self.assertIn('--closed-archive=', error.stderr)
        for flags in ([], ['--closed-program', '-c'], ['--closed-program', '-E'], ['--closed-program', '-M']):
            error = run(options.compiler, *flags, self.sources[0], '--closed-archive='+str(valid),
                        '-o', exe, failure=True)
            self.assertIn('--closed-archive', error.stderr)
        error = run(options.compiler, '--closed-program', '--closed-archive=', failure=True)
        self.assertIn('empty --closed-archive', error.stderr)
        before = valid.read_bytes()
        run(options.compiler, '--closed-program', self.objects[0], '--closed-archive='+str(valid),
            '-o', valid, failure=True)
        self.assertEqual(before, valid.read_bytes())

    def test_cmake_ir_archive_and_prebuilt_import(self):
        sources = self.out/'archive-cmake-sources'
        shutil.copytree(self.example, sources, dirs_exist_ok=True)
        build = self.out/'IR archive cmake build'
        run(options.cmake, '-S', self.root/'examples/llvm/closed-archive', '-B', build,
            '-DCMAKE_C_COMPILER='+str(options.compiler), '-DCLOSED_REGISTRY_SOURCE_DIR='+str(sources))
        run(options.cmake, '--build', build)
        exe, archive = build/'closed-registry', build/'libregistry_handlers.a'
        self.assertEqual('closed registry OK\n', run(exe).stdout)
        report = json.loads(Path(str(exe)+'.closed.json').read_text())
        self.assertEqual(str(archive.resolve()), report['closed_archives'][0]['path'])
        stamp = exe.stat().st_mtime_ns
        run(options.cmake, '--build', build)
        self.assertEqual(stamp, exe.stat().st_mtime_ns)
        time.sleep(1.05)
        with (sources/'api.h').open('a') as stream:
            stream.write('\n/* Rebuild the IR archive and its application. */\n')
        run(options.cmake, '--build', build)
        self.assertGreater(exe.stat().st_mtime_ns, stamp)
        imported = self.out/'IR archive imported build'
        run(options.cmake, '-S', self.root/'examples/llvm/closed-archive', '-B', imported,
            '-DCMAKE_C_COMPILER='+str(options.compiler), '-DPPC_ARCHIVE_PATH='+str(archive.resolve()))
        run(options.cmake, '--build', imported)
        self.assertEqual('closed registry OK\n', run(imported/'closed-registry').stdout)
        run(Path(options.cmake).with_name('ctest'), '--test-dir', imported, '--output-on-failure')
        run(options.cmake, '--build', build, '--target', 'clean')
        self.assertFalse(archive.exists())
        self.assertFalse(Path(str(exe)+'.closed.json').exists())

    def test_cmake_transitive_ir_archives_with_a_native_c_library(self):
        sources, build = self.out/'transitive archive sources', self.out/'transitive archive build'
        sources.mkdir(exist_ok=True)
        shutil.copyfile(self.example/'api.h', sources/'api.h')
        shutil.copyfile(self.example/'main.c', sources/'main.c')
        shutil.copyfile(self.example/'default.c', sources/'default.c')
        (sources/'special.c').write_text('int c_increment(int);\n'+
            (self.example/'special.c').read_text().replace('500 + x', 'c_increment(499 + x)'))
        (sources/'native.c').write_text('int c_increment(int x) { return x + 1; }\n')
        (sources/'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.16)
project(transitive_archives C)
include("'''+str(self.root/'cmake/PpchibiccClosedProgram.cmake')+'''")
add_library(defaults STATIC default.c)
ppchibicc_enable_closed_program(defaults)
add_library(special STATIC special.c)
ppchibicc_enable_closed_program(special)
add_library(native STATIC native.c)
target_link_libraries(special PUBLIC defaults native)
add_executable(program main.c)
target_link_libraries(program PRIVATE special)
ppchibicc_enable_closed_program(program TYPES -all C_FUNCTIONS c_increment)
''')
        run(options.cmake, '-S', sources, '-B', build, '-DCMAKE_C_COMPILER='+str(options.compiler))
        run(options.cmake, '--build', build)
        self.assertEqual('closed registry OK\n', run(build/'program').stdout)
        report = json.loads((build/'program.closed.json').read_text())
        self.assertEqual(['registry_combine'], report['selected_families'])
        self.assertEqual(2, len(report['closed_archives']))
        self.assertEqual(['libnative.a'], [Path(row['path']).name for row in report['native_inputs']])
        self.assertEqual(['c_increment'], report['audit']['external_c_symbols']['functions'])

    def test_cmake_incremental_build_and_clean(self):
        sources = self.out/'cmake sources'
        shutil.copytree(self.example, sources, dirs_exist_ok=True)
        build = self.out/'cmake build'
        run(options.cmake, '-S', self.root/'examples/llvm/closed-build', '-B', build,
            '-DCMAKE_C_COMPILER='+str(options.compiler), '-DCLOSED_REGISTRY_SOURCE_DIR='+str(sources))
        run(options.cmake, '--build', build)
        exe = build/'closed-registry'
        report = Path(str(exe)+'.closed.json')
        self.assertEqual('closed registry OK\n', run(exe).stdout)
        stamp = exe.stat().st_mtime_ns
        run(options.cmake, '--build', build)
        self.assertEqual(stamp, exe.stat().st_mtime_ns)
        time.sleep(1.05)
        with (sources/'api.h').open('a') as stream:
            stream.write('\n/* Rebuild every user of this header. */\n')
        run(options.cmake, '--build', build)
        self.assertGreater(exe.stat().st_mtime_ns, stamp)
        run(Path(options.cmake).with_name('ctest'), '--test-dir', build, '--output-on-failure')
        run(options.cmake, '--build', build, '--target', 'clean')
        self.assertFalse(exe.exists())
        self.assertFalse(report.exists())

    def test_installed_compiler_relocation_and_helper_override(self):
        if not options.install_build:
            self.skipTest('installation checked by the CMake test targets')
        prefix, moved = self.out/'installed', self.out/'relocated install'
        for path in (prefix, moved):
            if path.exists():
                shutil.rmtree(path)
        run(options.cmake, '--install', options.install_build, '--prefix', prefix)
        prefix.rename(moved)
        compiler = moved/'bin/ppchibicc'
        self.compile('installed', compiler=compiler)
        self.assertTrue((moved/'share/ppchibicc/PpchibiccClosedProgram.cmake').exists())
        (moved/'share/ppchibicc').rename(moved/'share/hidden')
        run(compiler, '--closed-program', *self.objects, '-o', self.out/'hidden.exe', failure=True)
        self.compile('override', compiler=compiler,
                     env=dict(ENV, PPCHIBICC_STATIC_DISPATCH=str(self.root/'cmake/ppc-static-dispatch.py')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source-dir', 'compiler', 'result-dir', 'cmake'):
        parser.add_argument('--'+name, type=Path, required=True)
    for name in ('host-cc', 'llvm-as', 'llvm-opt', 'llvm-llc', 'llvm-link'):
        parser.add_argument('--'+name, required=True)
    parser.add_argument('--install-build', type=Path)
    options = parser.parse_args()
    options.compiler = options.compiler.resolve()
    options.cmake = options.cmake.resolve()
    ENV = dict(os.environ, PPCHIBICC_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE='1', LC_ALL='C')
    ENV.pop('PPCHIBICC_STATIC_DISPATCH', None)
    for name in ('as', 'opt', 'llc', 'link'):
        ENV['PPCHIBICC_LLVM_'+name.upper()] = getattr(options, 'llvm_'+name)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
