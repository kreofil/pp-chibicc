cmake_minimum_required(VERSION 3.16)
project(ppc_const_example LANGUAGES C)

set(PPC_CONST_DIR "" CACHE PATH "Directory produced by ppc-const")
if(NOT EXISTS "${PPC_CONST_DIR}/src/main.ppc")
  message(FATAL_ERROR "Run ppc-const first and set PPC_CONST_DIR to its output directory")
endif()

set(original "${CMAKE_CURRENT_SOURCE_DIR}/original")
set(copied_sources "${PPC_CONST_DIR}/src/main.ppc" "${PPC_CONST_DIR}/src/extra.ppc")
set_source_files_properties(${copied_sources} PROPERTIES LANGUAGE C)
add_executable(ppc-const-example ${copied_sources} "${original}/common/scale.c")
# Original quoted includes stay unchanged. helper.h is deliberately not copied.
target_include_directories(ppc-const-example PRIVATE
  "${PPC_CONST_DIR}/include" "${original}/include" "${original}/src")
option(PPC_CONST_CLOSED "Use ppchibicc's LLVM closed-handler pass" OFF)
if(PPC_CONST_CLOSED)
  target_compile_options(ppc-const-example PRIVATE --closed-program)
  target_link_options(ppc-const-example PRIVATE --closed-program -O2)
endif()
