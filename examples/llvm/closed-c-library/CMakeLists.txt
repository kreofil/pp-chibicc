cmake_minimum_required(VERSION 3.16)
project(ppchibicc_closed_c_library LANGUAGES C)
get_filename_component(PPCHIBICC_ROOT "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
include("${PPCHIBICC_ROOT}/cmake/PpchibiccClosedProgram.cmake")

set(HOST_LIBRARY_KIND STATIC CACHE STRING "Ordinary C library: STATIC, SHARED or OBJECT")
set_property(CACHE HOST_LIBRARY_KIND PROPERTY STRINGS STATIC SHARED OBJECT)
if(NOT HOST_LIBRARY_KIND MATCHES "^(STATIC|SHARED|OBJECT)$")
  message(FATAL_ERROR "HOST_LIBRARY_KIND must be STATIC, SHARED or OBJECT")
endif()
# No closed-program helper here: native.c is ordinary C and produces machine code.
add_library(host ${HOST_LIBRARY_KIND} native.c)
target_compile_options(host PRIVATE --backend=llvm -fPIC)
if(HOST_LIBRARY_KIND STREQUAL "SHARED")
  target_link_options(host PRIVATE --backend=llvm)
endif()

add_executable(program main.c)
target_link_libraries(program PRIVATE host)
ppchibicc_enable_closed_program(program
  TYPES -all OPTIMIZATION 2
  C_FUNCTIONS host_pair host_apply
  C_DATA host_bias)

enable_testing()
add_test(NAME closed-c-library COMMAND program)
set_tests_properties(closed-c-library PROPERTIES PASS_REGULAR_EXPRESSION "closed C library OK")
