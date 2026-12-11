#!/usr/bin/env python3
"""CLI/project/provenance regressions for the independent source analyzer."""
import argparse
import hashlib
import json
from pathlib import Path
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
        self.temporary = tempfile.TemporaryDirectory(prefix='ppc-source-close-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.tool = options.source_dir/'tools/ppc-close-src'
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
        self.assertTrue(all(g['status'] == 'blocked' for g in groups))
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

    def test_installed_tool_and_compiler_can_be_relocated(self):
        if options.build_dir is None:
            self.skipTest('installation is checked by the CMake target')
        prefix, moved = self.root/'installed', self.root/'relocated installation'
        run(options.cmake, '--install', options.build_dir, '--prefix', prefix)
        prefix.rename(moved)
        source = self.source('installed.ppc', 'struct Installed {} enum { one };\n')
        self.analyze(source, tool=moved/'bin/ppc-close-src', compiler=False,
                     extra=['--compiler', moved/'bin/ppchibicc'])
        self.assertEqual('candidate', self.report()['generalizations'][0]['status'])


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
