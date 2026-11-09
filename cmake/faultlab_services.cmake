# Service discovery: a FaultLab service is exactly two things.
#
#   contracts/services/<name>-v<N>.json   independent, versioned expectations
#   examples/<name>/service.c             faultlab_service_handle() (plus any other .c files there)
#
# The highest contract version for <name> is built as faultlab_service_<name>, with
# hyphens replaced by underscores. Older versions remain in the native oracle so
# saved evidence keeps its meaning. A contract without an examples/<name>
# directory is registered for evaluation only. host/service.py applies the same
# rules on the host; scripts/run-service.ps1 refuses a missing build output.

set(FAULTLAB_MAX_SERVICE_VECTORS 20)
# Errors a contract may expect. ESRCH, ETIMEDOUT and EINTR are excluded on purpose: they
# are the harness's own IPC outcomes, so an application must never be able to fake them.
set(FAULTLAB_SERVICE_ERRNO "EPERM|EIO|EAGAIN|EACCES|EBUSY|EINVAL|EDOM|ERANGE|ECANCELED|ENOTSUP|ENODATA|EPROTO|EBADMSG|EOVERFLOW|ENOSYS|EOPNOTSUPP")
set(FAULTLAB_GENERATED_DIR "${PROJECT_BINARY_DIR}/generated")

function(faultlab_service_error file message)
    file(RELATIVE_PATH relative "${PROJECT_SOURCE_DIR}" "${file}")
    message(FATAL_ERROR "FaultLab service contract ${relative}: ${message}")
endfunction()

function(faultlab_require_u64 file json label)
    string(JSON type ERROR_VARIABLE error TYPE "${json}" ${ARGN})
    if(error OR NOT type STREQUAL "STRING")
        faultlab_service_error("${file}" "${label} must be a decimal string")
    endif()
    string(JSON value GET "${json}" ${ARGN})
    string(LENGTH "${value}" length)
    if(NOT value MATCHES "^(0|[1-9][0-9]*)$" OR length GREATER 20 OR
       (length EQUAL 20 AND value STRGREATER "18446744073709551615"))
        faultlab_service_error("${file}" "${label} must be a canonical unsigned 64-bit decimal, not '${value}'")
    endif()
endfunction()

file(GLOB faultlab_contract_files CONFIGURE_DEPENDS "${PROJECT_SOURCE_DIR}/contracts/services/*.json")
list(SORT faultlab_contract_files)
if(NOT faultlab_contract_files)
    message(FATAL_ERROR "No service contracts found in contracts/services/")
endif()

set(faultlab_tables "")
set(faultlab_entries "")
set(faultlab_slugs "")
set(faultlab_index 0)
foreach(contract_file IN LISTS faultlab_contract_files)
    get_filename_component(stem "${contract_file}" NAME_WLE)
    file(READ "${contract_file}" json)
    string(JSON id ERROR_VARIABLE error GET "${json}" id)
    if(error OR NOT id STREQUAL stem)
        faultlab_service_error("${contract_file}" "\"id\" must equal the file name, \"${stem}\"")
    endif()
    if(NOT id MATCHES "^([a-z][a-z0-9]*(-[a-z0-9]+)*)-v([1-9][0-9]*)$")
        faultlab_service_error("${contract_file}" "id must look like name-v1: lowercase letters, digits and single hyphens")
    endif()
    set(base "${CMAKE_MATCH_1}")
    set(version "${CMAKE_MATCH_3}")
    string(JSON type ERROR_VARIABLE error TYPE "${json}" vectors)
    if(error OR NOT type STREQUAL "ARRAY")
        faultlab_service_error("${contract_file}" "\"vectors\" must be an array")
    endif()
    string(JSON count LENGTH "${json}" vectors)
    if(count LESS 1 OR count GREATER FAULTLAB_MAX_SERVICE_VECTORS)
        faultlab_service_error("${contract_file}" "needs 1 to ${FAULTLAB_MAX_SERVICE_VECTORS} vectors")
    endif()
    math(EXPR last "${count} - 1")
    set(rows "")
    set(requests "")
    foreach(i RANGE ${last})
        faultlab_require_u64("${contract_file}" "${json}" "vectors[${i}].request" vectors ${i} request)
        string(JSON request GET "${json}" vectors ${i} request)
        string(JSON reply_type ERROR_VARIABLE no_reply TYPE "${json}" vectors ${i} reply)
        string(JSON error_type ERROR_VARIABLE no_error TYPE "${json}" vectors ${i} error)
        if(no_reply AND NOT no_error)
            # Rejection vector: the application must answer with this QNX errno.
            string(JSON error GET "${json}" vectors ${i} error)
            if(NOT error_type STREQUAL "STRING" OR NOT error MATCHES "^(${FAULTLAB_SERVICE_ERRNO})$")
                faultlab_service_error("${contract_file}" "vectors[${i}].error must be one of ${FAULTLAB_SERVICE_ERRNO}")
            endif()
            set(row "{UINT64_C(${request}), UINT64_C(0), ${error}}")
        elseif(NOT no_reply AND no_error)
            faultlab_require_u64("${contract_file}" "${json}" "vectors[${i}].reply" vectors ${i} reply)
            string(JSON reply GET "${json}" vectors ${i} reply)
            set(row "{UINT64_C(${request}), UINT64_C(${reply}), 0}")
        else()
            faultlab_service_error("${contract_file}" "vectors[${i}] needs exactly one of \"reply\" or \"error\"")
        endif()
        if(request IN_LIST requests)
            faultlab_service_error("${contract_file}" "request ${request} appears more than once")
        endif()
        list(APPEND requests "${request}")
        string(APPEND rows "    ${row},\n")
    endforeach()
    string(APPEND faultlab_tables
        "static const struct fl_service_vector fl_vectors_${faultlab_index}[] = {\n${rows}};\n")
    string(APPEND faultlab_entries "    {\"${id}\", ${count}U, fl_vectors_${faultlab_index}},\n")
    math(EXPR faultlab_index "${faultlab_index} + 1")

    string(MAKE_C_IDENTIFIER "${base}" slug)
    if(NOT DEFINED faultlab_latest_${slug} OR version GREATER faultlab_latest_${slug})
        set(faultlab_latest_${slug} "${version}")
        set(faultlab_latest_id_${slug} "${id}")
        set(faultlab_base_${slug} "${base}")
    endif()
    list(APPEND faultlab_slugs "${slug}")
endforeach()
list(REMOVE_DUPLICATES faultlab_slugs)

# Write through a temporary file so unchanged contracts never force a rebuild.
set(faultlab_header "${FAULTLAB_GENERATED_DIR}/faultlab_service_contracts.h")
file(WRITE "${faultlab_header}.tmp"
"/* Generated by cmake/faultlab_services.cmake from contracts/services/<id>.json.
 * Do not edit. Change or add a versioned JSON contract instead. */
#ifndef FAULTLAB_SERVICE_CONTRACTS_H
#define FAULTLAB_SERVICE_CONTRACTS_H
${faultlab_tables}static const struct fl_service_contract fl_service_contracts[] = {
${faultlab_entries}};
#endif
")
configure_file("${faultlab_header}.tmp" "${faultlab_header}" COPYONLY)
target_include_directories(faultlab_ipc_check PRIVATE "${FAULTLAB_GENERATED_DIR}")

foreach(slug IN LISTS faultlab_slugs)
    set(base "${faultlab_base_${slug}}")
    set(id "${faultlab_latest_id_${slug}}")
    set(directory "${PROJECT_SOURCE_DIR}/examples/${base}")
    if(NOT EXISTS "${directory}/service.c")
        message(STATUS "FaultLab service ${id}: contract only, no examples/${base}/service.c")
        continue()
    endif()
    file(GLOB sources CONFIGURE_DEPENDS "${directory}/*.c")
    list(SORT sources)
    add_executable(faultlab_service_${slug} src/ipc_server.c ${sources})
    target_include_directories(faultlab_service_${slug} PRIVATE src)
    target_compile_definitions(faultlab_service_${slug} PRIVATE _QNX_SOURCE=1)
    target_compile_options(faultlab_service_${slug} PRIVATE -Wall -Wextra -Wpedantic -Werror)
    message(STATUS "FaultLab service ${id}: faultlab_service_${slug} from examples/${base}")
endforeach()
