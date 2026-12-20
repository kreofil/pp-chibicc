#!/usr/bin/env python3
"""Prepare and build one-time const editions of existing relative-path projects."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


def run(*args, expected=0, env=None, cwd=None):
    result = subprocess.run(list(map(str, args)), text=True, cwd=cwd, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if result.returncode != expected:
        raise AssertionError(str(args)+'\n'+result.stdout+result.stderr)
    return result


def llvm_available():
    paths = [shutil.which(name) for name in ('llvm-as', 'opt', 'llc', 'llvm-link')]
    if not all(paths):
        return False
    versions = [re.search(r'LLVM version (\d+)', run(path, '--version').stdout) for path in paths]
    return all(versions) and len({v[1] for v in versions}) == 1 and int(versions[0][1]) >= 19


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ppc-const-cmake-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.example = self.root/'source project'
        shutil.copytree(options.source_dir/'examples/ppc-const', self.example)
        self.project = self.example/'original'
        self.listing = self.example/'files.txt'
        self.output = self.root/'prepared project'
        self.tool = options.source_dir/'tools/ppc-const-cmake'

    def prepare(self, *extra, expected=0, tool=None, env=None):
        return run(sys.executable, tool or self.tool, '--project', self.project,
                   '--files-from', self.listing, '--out', self.output,
                   *extra, expected=expected, env=env)

    def build(self, project=None, compiler=None, executable=None):
        build = self.root/'build'
        run(options.cmake, '-S', project or self.output, '-B', build,
            '-DCMAKE_C_COMPILER='+str(compiler or options.compiler))
        run(options.cmake, '--build', build)
        run(Path(options.cmake).with_name('ctest'), '--test-dir', build, '--output-on-failure')
        self.assertIn('size=24 align=8', run(executable or build/'ppc-const-example').stdout)
        return build

    def test_original_cmake_sources_data_and_header_links(self):
        data = self.project/'data/input.txt'
        data.parent.mkdir()
        data.write_text('unchanged data\n')
        module = self.project/'cmake/options.cmake'
        module.parent.mkdir()
        module.write_text('set(PROJECT_OPTION 7)\n')
        with (self.project/'CMakeLists.txt').open('a') as stream:
            stream.write('include(cmake/options.cmake)\nfile(READ "${CMAKE_CURRENT_SOURCE_DIR}/data/input.txt" input)\n')
        before = {p: p.read_bytes() for p in self.example.rglob('*') if p.is_file()}
        result = self.prepare(env=dict(os.environ, PATH=''))
        self.assertIn('Prepared CMake project:', result.stdout)
        self.assertEqual((self.project/'CMakeLists.txt').read_bytes(), (self.output/'CMakeLists.txt').read_bytes())
        for name in ('src/main.ppc', 'src/extra.ppc', 'include/figures.pph'):
            self.assertFalse((self.output/name).is_symlink())
        for name in ('common/scale.c', 'include/helper.h'):
            self.assertTrue((self.output/name).is_symlink())
            self.assertEqual((self.project/name).resolve(), (self.output/name).resolve())
        for name in ('CMakeLists.txt', 'cmake/options.cmake', 'data/input.txt'):
            self.assertFalse((self.output/name).is_symlink())
            self.assertEqual((self.project/name).read_bytes(), (self.output/name).read_bytes())
        self.build()
        for path, content in before.items():
            self.assertEqual(content, path.read_bytes())

    def test_closed_executable_and_object_library(self):
        if not llvm_available():
            self.skipTest('matching LLVM 19+ tools are optional')
        cmake = self.project/'CMakeLists.txt'
        text = cmake.read_text().replace('add_executable(ppc-const-example ${sources})',
            'add_library(impl OBJECT src/extra.ppc common/scale.c)\n'
            'add_executable(ppc-const-example src/main.ppc $<TARGET_OBJECTS:impl>)')
        text += '\nset_target_properties(ppc-const-example PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/../bin")\n'
        cmake.write_text(text)
        cmake.chmod(0o444)
        before = cmake.read_bytes()
        self.prepare('--target', 'impl', '--target', 'ppc-const-example', '--optimization', '2')
        self.assertEqual(before, cmake.read_bytes())
        self.assertEqual(0o444, cmake.stat().st_mode & 0o777)
        executable = self.root/'bin/ppc-const-example'
        build = self.build(executable=executable)
        report_path = build/'ppc-const-example.closed.json'
        report = json.loads(report_path.read_text())
        self.assertFalse(Path(str(executable)+'.closed.json').exists())
        self.assertTrue(report['optimization_applied'])
        self.assertTrue(report['selected_families'])
        obj = next((build/'CMakeFiles/impl.dir').rglob('extra.ppc.o'))
        self.assertTrue(obj.read_text().startswith('; ppchibicc closed-program object v1'))
        self.assertNotIn('add_custom_command', (self.output/'CMakeLists.txt').read_text())
        run(options.cmake, '--build', build, '--target', 'clean')
        self.assertFalse(report_path.exists())

    def test_copy_rest_is_independent_of_the_original(self):
        self.prepare('--copy-rest')
        self.assertFalse(any(p.is_symlink() for p in self.output.rglob('*')))
        self.example.rename(self.root/'old project moved away')
        self.build()

    def test_opaque_consumer_sources_stay_unchanged(self):
        if not llvm_available():
            self.skipTest('matching LLVM 19+ tools are optional')
        opaque = self.project/'src/opaque.ppc'
        opaque.write_text('struct Figure;\nint value<struct Figure*f>(void)=0;\n'
                          'int opaque_value(struct Figure*f){return value<f>();}\n')
        main = self.project/'src/main.ppc'
        main.write_text(main.read_text().replace('int main(void)',
            'int opaque_value(struct Figure*);\nint main(void)').replace(
                'value<&figures[0]>()', 'opaque_value(&figures[0])'))
        with (self.project/'CMakeLists.txt').open('a') as stream:
            stream.write('target_sources(ppc-const-example PRIVATE src/opaque.ppc)\n'
                         'set_source_files_properties(src/opaque.ppc PROPERTIES LANGUAGE C)\n')
        before = opaque.read_bytes()
        self.prepare('--target', 'ppc-const-example')
        self.assertEqual(before, (self.output/'src/opaque.ppc').read_bytes())
        build = self.build()
        report = json.loads((build/'ppc-const-example.closed.json').read_text())
        self.assertEqual(['value'], report['selected_families'])
        self.assertTrue(report['audit']['opaque_resolutions'])

    def test_parent_paths_common_root_and_nested_output(self):
        app = self.project/'app'
        app.mkdir()
        original = self.project/'CMakeLists.txt'
        (app/'CMakeLists.txt').write_text(original.read_text()
            .replace('src/main.ppc src/extra.ppc common/scale.c', '../src/main.ppc ../src/extra.ppc ../common/scale.c')
            .replace('PRIVATE include', 'PRIVATE ../include'))
        original.unlink()
        cached = self.project/'old-build'
        cached.mkdir()
        (cached/'CMakeCache.txt').write_text('old cache\n')
        (cached/'old.o').write_bytes(b'old object')
        (self.project/'.git').mkdir()
        (self.project/'.git/config').write_text('not part of the snapshot\n')
        self.output = self.project/'prepared'
        run(sys.executable, self.tool, '--project', app, '--root', self.project,
            '--files-from', self.listing, '--out', self.output)
        self.assertFalse((self.output/'old-build').exists())
        self.assertFalse((self.output/'.git').exists())
        self.assertFalse((self.output/'prepared').exists())
        self.assertFalse(any(p.name.startswith('.ppc-const-cmake-') for p in self.output.rglob('*')))
        self.build(self.output/'app')

    def test_existing_output_and_invalid_inputs_are_protected(self):
        self.output.mkdir()
        note = self.output/'note.txt'
        note.write_text('retain')
        self.prepare(expected=1)
        self.assertEqual('retain', note.read_text())
        note.unlink()
        self.output.rmdir()
        result = self.prepare('--target', 'bad target', expected=1)
        self.assertIn('target name', result.stderr)
        self.assertFalse(self.output.exists())
        (self.project/'directory link').symlink_to(self.project/'include', target_is_directory=True)
        result = self.prepare(expected=1)
        self.assertIn('directory symlinks', result.stderr)
        self.assertFalse(self.output.exists())
        self.prepare('--exclude', 'directory link')
        self.assertFalse((self.output/'directory link').exists())

    def test_installed_utility_and_relocated_helpers(self):
        if not options.build_dir:
            self.skipTest('installation is checked through CMake')
        prefix = self.root/'installed'
        moved = self.root/'relocated install'
        run(options.cmake, '--install', options.build_dir, '--prefix', prefix)
        prefix.rename(moved)
        targets = ['--target', 'ppc-const-example'] if llvm_available() else []
        self.prepare('--copy-rest', *targets, tool=moved/'bin/ppc-const-cmake')
        if targets:
            self.assertIn(str(moved/'share/ppchibicc/PpchibiccClosedProgram.cmake'),
                          (self.output/'CMakeLists.txt').read_text())
        self.example.rename(self.root/'original moved')
        self.build(compiler=moved/'bin/ppchibicc')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source-dir', 'compiler', 'cmake'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--build-dir', type=Path)
    options = parser.parse_args()
    for name in ('source_dir', 'compiler', 'cmake'):
        setattr(options, name, getattr(options, name).resolve())
    unittest.main(argv=[sys.argv[0]], verbosity=2)
