cmake_minimum_required(VERSION 3.16)
project(ppc_const_original LANGUAGES C)

set(sources src/main.ppc src/extra.ppc common/scale.c)
set_source_files_properties(${sources} PROPERTIES LANGUAGE C)
add_executable(ppc-const-example ${sources})
target_include_directories(ppc-const-example PRIVATE include)
enable_testing()
add_test(NAME ppc-const-example COMMAND ppc-const-example)
