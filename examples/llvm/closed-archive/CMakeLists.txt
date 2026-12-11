cmake_minimum_required(VERSION 3.16)
project(ppchibicc_closed_archive LANGUAGES C)
get_filename_component(PPCHIBICC_ROOT "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
include("${PPCHIBICC_ROOT}/cmake/PpchibiccClosedProgram.cmake")
set(CLOSED_REGISTRY_SOURCE_DIR "${CMAKE_CURRENT_LIST_DIR}/../closed-registry" CACHE PATH
    "Sources for the closed-registry example")
set(PPC_ARCHIVE_PATH "" CACHE FILEPATH "Optional prebuilt closed IR archive")

if(PPC_ARCHIVE_PATH)
  add_library(registry_handlers STATIC IMPORTED)
  set_target_properties(registry_handlers PROPERTIES IMPORTED_LOCATION "${PPC_ARCHIVE_PATH}")
else()
  add_library(registry_handlers STATIC
    "${CLOSED_REGISTRY_SOURCE_DIR}/special.c"
    "${CLOSED_REGISTRY_SOURCE_DIR}/default.c")
endif()
ppchibicc_enable_closed_program(registry_handlers)

add_executable(closed-registry "${CLOSED_REGISTRY_SOURCE_DIR}/main.c")
target_link_libraries(closed-registry PRIVATE registry_handlers)
ppchibicc_enable_closed_program(closed-registry TYPES -all OPTIMIZATION 2)

enable_testing()
add_test(NAME closed-archive COMMAND closed-registry)
set_tests_properties(closed-archive PROPERTIES PASS_REGULAR_EXPRESSION "closed registry OK")
