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

The project uses an out-of-source CMake build. Compiler sources stay in `src`,
intermediate results are written to `build`, and the successful user-facing
compiler is copied to `bin/ppchibicc`.

```sh
git clone --branch main https://github.com/kreofil/pp-chibicc.git
cd pp-chibicc
cmake -S . -B build
cmake --build build --parallel
```

To update an existing checkout, run these commands from the repository root:

```sh
git switch main
git pull --ff-only
cmake -S . -B build
cmake --build build --parallel
```

After a successful build, invoke the compiler from the repository root:

```sh
bin/ppchibicc main.c -o main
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

Another CMake project selects the compiler before `project()`:

```cmake
cmake_minimum_required(VERSION 3.16)
set(CMAKE_C_COMPILER ppchibicc CACHE FILEPATH "C compiler")
project(my_program LANGUAGES C)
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

## Preparing const sources and closed LLVM builds

Ordinary builds register PPC handlers at program startup.
[Closed LLVM builds](docs/llvm-closed-compiler-ru.md) use `--closed-program`
to link all explicitly supplied user IR modules after separate compilation and
freeze fully resolved dispatch tables whose polymorphic parameter types are all
closed. This option does not turn open source generalizations into const ones.

The compact [ppc-const source transformer](docs/ppc-const-ru.md) copies only
explicitly listed implementation/header files into a separate directory and
collects PPC specializations into const headers. Lists use one path per line;
both lists and command-line arguments accept glob patterns such as `*.h`,
`../*.ppc` and `src/**/*.ppc`.
Generated headers import payload types from the explicitly selected type headers
using relative includes, retaining dependencies previously local to extensions.
The original project, include directives and specialization text are preserved;
no preprocessor, type evaluator, JSON reports or generated build files are used.
Relative directories and short header names are retained. Const unions omit
sizeof so the compiler chooses their compact size/alignment.
The [small example](examples/ppc-const) supplies a CMake build combining copied
PPC units with an unmodified C source/header from the original project.
The separate [ppc-const-cmake](docs/ppc-const-cmake-ru.md) command prepares a
one-time edition of an existing relative-path CMake project. It reuses the
original build descriptions, links unselected C sources/headers (or copies
them with `--copy-rest`) and can enable closed-program mode for named targets.
It adds no automatic source transformation or rebuild watcher.

Cyclic named case payloads use forward declarations while their full
definitions stay in their original headers. Both compact commands are installed
alongside the compiler. Closed CMake reports stay in the build directory as
`<target>.closed.json`, including when the executable is placed in `bin`.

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
