cmake_minimum_required(VERSION 3.20)
project(zincar_translate LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# The Clang frontend is pinned to the tested LibTooling release.
# Override with -DZTR_CLANG_VERSION=... only deliberately.
set(ZTR_CLANG_VERSION "18.1.3" CACHE STRING "Pinned Clang/LLVM version")
find_package(Clang ${ZTR_CLANG_VERSION} EXACT REQUIRED CONFIG)

# Ubuntu's ClangConfig does not export header directories; query llvm-config.
find_program(ZTR_LLVM_CONFIG NAMES llvm-config-18 llvm-config)
if (ZTR_LLVM_CONFIG)
    execute_process(COMMAND ${ZTR_LLVM_CONFIG} --includedir
        OUTPUT_VARIABLE ZTR_LLVM_INCLUDE_DIR OUTPUT_STRIP_TRAILING_WHITESPACE)
endif()
if (NOT ZTR_LLVM_INCLUDE_DIR)
    get_filename_component(ZTR_LLVM_INCLUDE_DIR
        "${CLANG_INSTALL_PREFIX}/include" ABSOLUTE)
endif()
if (NOT EXISTS "${ZTR_LLVM_INCLUDE_DIR}/clang/AST/ASTContext.h")
    message(FATAL_ERROR
        "Clang headers not found in ${ZTR_LLVM_INCLUDE_DIR}; install libclang-18-dev and llvm-18-dev")
endif()

find_program(ZTR_CLANG_EXE NAMES clang-18 clang)
if (NOT ZTR_CLANG_EXE)
    message(FATAL_ERROR "clang executable is required to locate the resource directory")
endif()
execute_process(COMMAND ${ZTR_CLANG_EXE} -print-resource-dir
    OUTPUT_VARIABLE ZTR_RESOURCE_DIR OUTPUT_STRIP_TRAILING_WHITESPACE)
if (NOT ZTR_RESOURCE_DIR)
    message(FATAL_ERROR "failed to query clang resource directory")
endif()
message(STATUS "Pinned Clang ${ZTR_CLANG_VERSION}; resource dir: ${ZTR_RESOURCE_DIR}")

add_executable(zincar-cdump
    src/cdump.cpp
)
target_include_directories(zincar-cdump PRIVATE include "${ZTR_LLVM_INCLUDE_DIR}")
target_link_libraries(zincar-cdump PRIVATE clang-cpp LLVM)
target_compile_definitions(zincar-cdump PRIVATE
    ZTR_VERSION="0.1.0"
    ZTR_CLANG_VERSION="${ZTR_CLANG_VERSION}"
    ZTR_RESOURCE_DIR="${ZTR_RESOURCE_DIR}"
    ZTR_CLANG_EXE="${ZTR_CLANG_EXE}"
)
if (CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(zincar-cdump PRIVATE -Wall -Wextra -Wno-unused-parameter)
endif()

add_executable(zincartr
    src/main.cpp
    src/options.cpp
    src/translator.cpp
    src/expr.cpp
    src/prelude.cpp
)
target_include_directories(zincartr PRIVATE include "${ZTR_LLVM_INCLUDE_DIR}")
target_link_libraries(zincartr PRIVATE clang-cpp LLVM)
target_compile_definitions(zincartr PRIVATE
    ZTR_VERSION="0.1.0"
    ZTR_CLANG_VERSION="${ZTR_CLANG_VERSION}"
    ZTR_RESOURCE_DIR="${ZTR_RESOURCE_DIR}"
    ZTR_CLANG_EXE="${ZTR_CLANG_EXE}"
)
if (CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(zincartr PRIVATE -Wall -Wextra -Wno-unused-parameter)
endif()
