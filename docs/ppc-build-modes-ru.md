# Динамические и статические таблицы 4П: командная строка и CMake

Поддержаны два способа построения таблиц обработчиков. Выбор backend и уровень
оптимизации задаются отдельно от способа построения таблиц.

| Режим | Когда и где формируются таблицы | Backend | Как включить |
| --- | --- | --- | --- |
| Обычная сборка | Выделение памяти, регистрация и заполнение при запуске, освобождение при завершении | x86-64 или LLVM | Без `--closed-program` |
| Закрытая сборка | Подходящие таблицы и служебные данные формируются при окончательной сборке в статической памяти | LLVM | `--closed-program` |

Закрытая сборка использует полный набор модулей с регистрациями 4П. Обычные
машинные библиотеки C подключаются с явно заявленным внешним интерфейсом. Типы с
`const` учитываются автоматически; исходно открытые типы выбираются через
`--closed-type=Имя`. Для статической таблицы должны быть закрыты **все
полиморфные аргументы** и однозначно определены обработчики всех комбинаций.
Допустим настоящий общий обработчик по умолчанию.

Вместо списка можно использовать `--closed-type=-all` или CMake `TYPES -all`:
выбираются все обобщения из метаданных переданных модулей. Обычное значение
`all` сохраняет смысл структурной метки типа, если она так названа.

В одной закрытой программе могут сочетаться статические и динамические семьи:
невыбранные открытые типы и неподходящие для преобразования семьи сохраняют
runtime-поддержку. Явный запрос через `--closed-type` или `--closed-family`
требует успешного преобразования и при отсутствии доказательства даёт ошибку.
Некоторые конструкторы признаков глобальных объектов пока сохраняются.

`const` в исходном объявлении — свойство языка, запрещающее расширения типа.
Для него индексы уже известны при компиляции даже в обычном режиме. Опция
`--closed-type` фиксирует реестр для конечной программы, сохраняя исходные
правила расширений и константных выражений. Её аргумент — структурная метка,
без `struct`; имя typedef-алиаса может отличаться.

Открытый `union` поддерживается с явным `sizeof`. Утилита определения размера
открытых `union` без `sizeof` отложена и в эти команды не входит. Закрытый
`union` с `const` без явного резерва сохраняет существующую поддержку.

## Подготовка

Команды выполняются из корня репозитория. Сначала соберите ppchibicc:

```sh
cmake -S . -B build -DPPCHIBICC_LLVM_VERSION=23
cmake --build build --target ppchibicc_stage1
```

Для обычной LLVM-сборки нужны `opt` и `llc`, для закрытой — также `llvm-as`,
`llvm-link` и Python 3.8+. Все LLVM-инструменты должны быть одной major-версии.
Ниже предполагаются имена без суффикса в `PATH`. При необходимости задайте
`PPCHIBICC_LLVM_AS`, `PPCHIBICC_LLVM_OPT`, `PPCHIBICC_LLVM_LINK`,
`PPCHIBICC_LLVM_LLC` и `PPCHIBICC_PYTHON`, как описано в
[инструкции закрытой сборки](llvm-closed-compiler-ru.md).
Параметр `PPCHIBICC_LLVM_VERSION` выбирает инструменты для сборки/тестов
самого компилятора; он не заменяет `PATH` и окружение отдельно запущенной программы.

## Командная строка: один пример в трёх вариантах

### Обычная сборка с прямой генерацией x86-64

```sh
bin/ppchibicc --backend=x86-64 --ppc-dispatch=runtime \
  test/ppc-open-union/main.c test/ppc-open-union/first.c \
  test/ppc-open-union/second.c -o build/union-native
build/union-native
```

Это backend по умолчанию, поэтому `--backend=x86-64` можно опустить.

### Обычная сборка через LLVM с динамическими таблицами

```sh
bin/ppchibicc --backend=llvm --ppc-dispatch=runtime -O2 \
  test/ppc-open-union/main.c test/ppc-open-union/first.c \
  test/ppc-open-union/second.c -o build/union-runtime
build/union-runtime
```

`--backend=llvm` выбирает генератор кода. `-O2` оптимизирует каждую единицу
трансляции и сам по себе не включает закрытую сборку.

### Закрытая LLVM-сборка со статическими таблицами

```sh
bin/ppchibicc --closed-program --ppc-dispatch=runtime -O2 \
  --closed-type=-all \
  test/ppc-open-union/main.c test/ppc-open-union/first.c \
  test/ppc-open-union/second.c -o build/union-static
build/union-static
```

LLVM выбирается автоматически. Общий параметр выбирает `Value`, `ValueMode`,
`ValueView` и `ValueLink`. Также допустим прежний список
`--closed-type=Value --closed-type=ValueMode`: типы `ValueView` и `ValueLink`
уже имеют `const` и учитываются автоматически. Для этой программы преобразуются все пять семей; требуемые
данные и таблицы формируются до запуска. Во всех трёх случаях ожидается:

```text
open union registry OK
```

## Какие ключи за что отвечают

| Ключ | Назначение | Соответствие в CMake |
| --- | --- | --- |
| `--backend=x86-64` / `--backend=llvm` | Выбор генератора кода | `target_compile_options` и, для обычной LLVM-сборки, `target_link_options` |
| `--closed-program` | Полная LLVM-сборка с преобразованием подходящих реестров и таблиц | `ppchibicc_enable_closed_program(target ...)` |
| `--closed-type=Value` | Потребовать замыкание исходно открытого типа; опция повторяется для каждого типа | `TYPES Value ValueMode` |
| `--closed-type=-all` | Выбрать все обобщения, описанные в программе; правила проверки сохраняются | `TYPES -all` |
| `--closed-family=value_code` | Потребовать статическую таблицу указанной семьи функций | `FAMILIES value_code` |
| `--closed-report=PATH` | Путь JSON-отчёта; по умолчанию `OUTPUT.closed.json` | `REPORT PATH` |
| `--closed-archive=PATH` | Включить все промежуточные модули библиотеки 4П перед формированием таблиц | `ppchibicc_enable_closed_program` для `STATIC`-библиотеки, в том числе `IMPORTED` |
| `--closed-c-function=NAME` / `--closed-c-data=NAME` | Заявить внешние функции/данные обычной библиотеки C без регистраций 4П | `C_FUNCTIONS ...` / `C_DATA ...` |
| `-O0`, `-O2` и другие уровни LLVM | Оптимизация IR; в закрытой сборке применяется к объединённой программе | `OPTIMIZATION 2` в модуле закрытой сборки |
| `--ppc-dispatch=auto\|runtime\|table\|switch` | Представление вызовов и локальная оптимизация закрытых семей | `target_compile_options` |

`--ppc-dispatch=table` и `--ppc-dispatch=switch` не включают построение
статических таблиц всей программы: регистрация при запуске сохраняется.
Обратное также верно: `--ppc-dispatch=runtime` не отключает преобразование,
запрошенное через `--closed-program`. Поэтому в командах сравнения выше
оно задано одинаково для всех вариантов.

В LLVM по умолчанию `auto` выбирает локальный `switch` для подходящих
закрытых семей, в x86-64 — runtime-путь. Локальная оптимизация описана
[отдельно](ppc-closed-dispatch-ru.md). Опция `-O2` не заменяет `--closed-program`,
а `--closed-family` не замыкает открытые типы вместо `--closed-type`.

## CMake: готовое переключение режимов

В [examples/llvm/table-modes/CMakeLists.txt](../examples/llvm/table-modes/CMakeLists.txt)
добавлен проект, собирающий уже существующие примеры. Его переменные
`PPC_STATIC_TABLES`, `PPC_EXAMPLE`, `PPC_BACKEND`, `PPC_OPTIMIZATION` и
`PPC_CLOSED_TYPES` — опции
**этого CMakeLists**, а не встроенные переменные компилятора или корневого проекта.

Обычная LLVM-сборка:

```sh
cmake -S examples/llvm/table-modes -B build/union-runtime-cmake \
  -DCMAKE_C_COMPILER="$PWD/bin/ppchibicc" \
  -DPPC_EXAMPLE=union -DPPC_STATIC_TABLES=OFF -DPPC_BACKEND=llvm
cmake --build build/union-runtime-cmake
ctest --test-dir build/union-runtime-cmake --output-on-failure
```

Статические таблицы:

```sh
cmake -S examples/llvm/table-modes -B build/union-static-cmake \
  -DCMAKE_C_COMPILER="$PWD/bin/ppchibicc" \
  -DPPC_EXAMPLE=union -DPPC_STATIC_TABLES=ON -DPPC_BACKEND=llvm
cmake --build build/union-static-cmake
ctest --test-dir build/union-static-cmake --output-on-failure
```

В обоих каталогах исполняемый файл называется `program`. По умолчанию
используется `PPC_OPTIMIZATION=2`; для проверки без оптимизации задайте `0`.
Для обычной x86-64-сборки используйте отдельный каталог с
`-DPPC_STATIC_TABLES=OFF -DPPC_BACKEND=x86-64`; native backend игнорирует `-O`.
Закрытый режим требует `PPC_BACKEND=llvm`.

По умолчанию этот пример использует `PPC_CLOSED_TYPES=-all`, то есть
`TYPES -all`. При необходимости задайте явный список через точку с запятой,
например `-DPPC_CLOSED_TYPES="Value;ValueMode"`. Эта настройка относится
только к закрытой сборке; список для остальных примеров приведён ниже.

| `PPC_EXAMPLE` | Исходники | Явный список исходно открытых типов вместо `-all` |
| --- | --- | --- |
| `enum-case` | `test/ppc-open-static` | `OpenColor`, `OpenShape` |
| `multimethod` | `test/ppc-open-multimethod` | `MultiColor`, `MultiShape` |
| `nullptr` | `test/ppc-open-nullptr` | `Reference`, `RefMode` |
| `union` | `test/ppc-open-union` | `Value`, `ValueMode` |

Меняйте `PPC_EXAMPLE` и имя каталога сборки, чтобы проверить остальные программы.
Одинаковый вывод подтверждает поведение; сведения о преобразовании находятся
в JSON только закрытой сборки. Для каждого режима используйте отдельный
каталог: обычный `.o` — ELF, а `--closed-program -c` сохраняет исходный IR
со специальным заголовком, несмотря на расширение `.o`.

## CMake: подключение к своему проекту

Схема для конечного файла и объектной библиотеки:

```cmake
cmake_minimum_required(VERSION 3.16)
project(MyPpcProgram C)

include("/path/to/pp-chibicc/cmake/PpchibiccClosedProgram.cmake")
add_library(parts OBJECT first.c second.c)
add_executable(program main.c)
target_link_libraries(program PRIVATE parts)

ppchibicc_enable_closed_program(parts)
ppchibicc_enable_closed_program(program
  TYPES -all
  OPTIMIZATION 2
  REPORT "program.audit.json")
```

Перед `project()` компилятор выбирается при конфигурации:
`-DCMAKE_C_COMPILER=/path/to/ppchibicc`. Для установленного компилятора модуль
лежит в `PREFIX/share/ppchibicc/PpchibiccClosedProgram.cmake`.

OBJECT- и STATIC-библиотеки с модулями 4П тоже получают вызов функции без `TYPES`,
`FAMILIES`, `C_FUNCTIONS`, `C_DATA`, `REPORT` и `OPTIMIZATION`. Эти параметры задаются только конечному
исполняемому target. Если все нужные типы уже имеют `const`, `TYPES` можно
опустить. Для исходно открытых типов используйте `TYPES -all` либо перечислите
структурные метки вашей программы. Все типы полиморфных аргументов мультиметода должны быть закрыты.

Для `STATIC` функция собирает архив IR-объектов и автоматически передаёт
`--closed-archive` потребителям. Все его модули включаются в анализ, включая
модули только с регистрациями. Поддержаны импорт готового архива и транзитивные
зависимости. Команды `ar`, пример `IMPORTED` и описание формата приведены в
[разделе об архивах 4П](llvm-closed-compiler-ru.md#архивы-модулей-4п).

`--closed-type`, `--closed-family`, `--closed-c-function`, `--closed-c-data`,
`--closed-archive` и `--closed-report` относятся к финальному
шагу. Не помещайте их в `CMAKE_C_FLAGS`: иначе они попадут в команды `-c`.
Модуль сам расставляет ключи по стадиям. Обычная сборка своего проекта
использует стандартные target с нужными `--backend` и `-O`, без вызова
`ppchibicc_enable_closed_program`.

## Как убедиться, что построены статические таблицы

```sh
python3 -m json.tool build/union-static.closed.json
python3 -m json.tool build/union-static-cmake/program.closed.json
```

Поля `selected_families` и `closed_types` показывают выбранные семьи и типы.
`closed_type_selectors` хранит исходный выбор, например `["-all"]`, а
`closed_types` при общем параметре содержит развёрнутый список имён.
`optimization_applied` относится к преобразованию таблиц,
`state_optimization_applied` — к служебным данным. В `audit` перечислены
удалённые функции и причины сохранения runtime-поддержки. Само наличие флага
`--closed-program` ещё не доказывает, что все таблицы программы преобразованы.

При изменении режима пересобирайте участвующие модули и библиотеки. Для
открытого `union` полные определения должны содержать новые метаданные
хранилища; старые IR-объекты нужно пересоздать. Закрытый режим сейчас принимает
полный набор исходников/IR с регистрациями 4П. Обычные машинные объекты C,
`.a`, `.so`, `-L`/`-l` подключаются после анализа с явно заявленным C-интерфейсом
через `--closed-c-function`/`--closed-c-data` либо `C_FUNCTIONS`/`C_DATA` в CMake.
Они и их зависимости не должны добавлять регистрации 4П. Машинные библиотеки
с конструкциями 4П и динамические расширения замкнутых реестров не поддержаны.
Системные `tcgetattr`, `tcsetattr`, `select` и `system` уже поддержаны закрытым
runtime и автоматически связываются с libc. Подключение произвольных готовых
библиотек и границы внешнего интерфейса описаны в
[разделе о системных функциях](llvm-closed-compiler-ru.md#системные-функции-и-библиотеки).

Подробности: [закрытая сборка](llvm-closed-compiler-ru.md),
[проверка статических таблиц](ppc-static-dispatch-ru.md),
[обычная LLVM-сборка и библиотеки](llvm-compiler-ru.md).
