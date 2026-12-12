[readme in russian](README-ru.md)

# ppchibicc: A procedural-parametric extension of the C language built upon the chibicc compiler
ppchibicc is an attempt to implement a compiler for the PPC programming language on top of the [chibicc](https://github.com/rui314/chibicc) compiler using "vibe coding." The PPC language extends C by adding constructs that support the procedural-parametric programming (PPP) paradigm. A description of this paradigm and its capabilities can be found on the [https://www.softcraft.ru/](https://www.softcraft.ru/) website, in the section dedicated to the [procedural-parametric programming paradigm](https://www.softcraft.ru/ppp/).

The choice of chibicc stems from the goal of creating a lightweight compiler for educational and experimental purposes. ppchibicc is developed independently, with direct x86-64 code generation and an LLVM IR backend. The separate ppclang project is outside this work.

Along with the compiler, the repository contains examples demonstrating the capabilities of the procedural-parametric programming paradigm.

The documentation describes the syntax and semantics of the C language extensions implemented so far. The documentation and examples showcasing PPC's capabilities will be expanded as new constructs are implemented.

The current version of the compiler is being developed for the Linux operating system.

[LLVM self-hosting](docs/llvm-selfhost-ru.md) is available in a separate CMake
build with `-DPPCHIBICC_STAGE2_BACKEND=llvm`. The `test-llvm-selfhost` target
compares stage2/stage3 IR and objects and tests the LLVM-built compiler.
See the [LLVM compiler guide](docs/llvm-compiler-ru.md),
[tester instructions](docs/testing-ru.md) and
[stabilization and migration notes](docs/llvm-stabilization-ru.md) (in Russian).
[Volatile accesses](docs/llvm-volatile-ru.md) are supported by the LLVM backend,
including optimized code, arrays, records and polymorphic handlers.

## Building the compiler

The independent [PPC source closure utility](docs/ppc-const-ru.md)
accepts source lists or a JSON project and reports closure candidates for
enum/case/nullptr and unions with explicit sizeof storage.
With `--prepare` it generates and validates a separate project with closed type
headers, commented original declarations, source maps and CMake/Make builds.
Original files and translation-unit boundaries are preserved.
The [nullptr example](examples/source-close/nullptr) collects pointer
specializations from separate units into a const generalization and preserves
arrays, assignments and polymorphic calls in the copied project.
The [union-storage example](examples/source-close/union-storage) emits a const
union without sizeof, letting the compiler choose its size/alignment from the
collected alternatives. Rebuild all modules using the compact layout.
Ordinary C records and typedef dependencies are checked across units before
closing types; see the [named-type example](examples/source-close/named-types).
[Fixed arrays](examples/source-close/fixed-arrays) support literal and
[enumerator bounds](examples/source-close/enum-arrays) and
[integer expressions](examples/source-close/expression-arrays), with C arithmetic
and compiler-checked extents during preparation. The
[conditional-bound example](examples/source-close/conditional-arrays) uses ?:
in enum initializers, typedefs and specialization fields.
[Built-in integer casts](examples/source-close/integer-casts) preserve C integer
promotions, boolean normalization and target widths during source preparation.
[Recursive C records](examples/source-close/recursive-types) support pointer
links with finite object layouts and cross-unit dependency checks.
[C enumerations](examples/source-close/c-enums) include checked enumerator values
and dependencies on earlier enumerations.

The project uses an out-of-source CMake build. Compiler sources stay in `src`,
intermediate results are written to `build`, and the successful user-facing
compiler is copied to `bin/ppchibicc`.

```sh
git clone https://github.com/kreofil/pp-chibicc.git
cd pp-chibicc
mkdir build
cd build
cmake ..
make -j
```

After a successful build, invoke the compiler as:

```sh
../bin/ppchibicc main.c -o main
```

The compiler automatically finds the project headers in the adjacent
`include` directory. To invoke it permanently by name, add the project `bin`
directory to `PATH`:

```sh
export PATH="/path/to/pp-chibicc/bin:$PATH"
```

You can then compile a program directly:

```sh
ppchibicc main.c -o main
```

Another CMake project can select it with:

```cmake
set(CMAKE_C_COMPILER ppchibicc)
```

The compiler recognizes `.c` and `.ppc` sources. Include `.h` and `.pph`
headers through `#include`. A `.ppc` source needs no `-x c` option:

```sh
ppchibicc main.ppc -o main
ppchibicc -x c main.custom -o main
```

The second command selects C for an arbitrary extension. CMake itself still
needs the language specified for `.ppc` sources:

```cmake
set_source_files_properties(
    ${SOURCE_FILES}
    PROPERTIES
    LANGUAGE C
)
```

## Verification and cleanup

```sh
cd build
make test       # main stage1 tests
make test-all   # stage1, stage2, and examples
make clean      # remove build products but keep ../bin/ppchibicc
make distclean  # also remove build and bin/ppchibicc
```

The top-level Makefile remains as a short wrapper for the same commands, so
`make`, `make test`, and `make test-all` also work from the repository root.
